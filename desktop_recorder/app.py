from datetime import datetime
from pathlib import Path
import json
import os
import re
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from recorder.editor_state import (
    duplicate_action,
    move_action,
    summarize_action,
    update_action_field,
)
from recorder.diagnostics import format_raw_event_summary, summarize_raw_events
from recorder.exporter import export_recording_json, generate_python_script
from recorder.models import ACTION_DEFINITIONS, RECORDING_VERSION, create_default_action, is_action_enabled
from recorder.ocr_integration import (
    DEFAULT_LANGTOOL_ROOT,
    build_langtool_command,
    build_langtool_env,
    build_langtool_qa_command,
    run_langtool_ocr,
    run_langtool_qa,
    save_screenshot,
    screenshot_path_for_action,
)
from recorder.playback import playback_actions
from recorder.recorder import DesktopRecorder
from recorder.replay_ui_dump_capture import run_replay_ui_dump_capture
from recorder.script_runner import run_python_script
from ui_constraints.wpf_constraints import (
    WpfConstraintCaptureSession,
    build_ui_constraint_outputs,
)


class RecorderApp:
    def __init__(self, root):
        self.root = root
        self.project_root = Path(__file__).resolve().parent
        self.recordings_dir = self.project_root / "recordings"
        self.generated_dir = self.project_root / "generated"
        self.screenshot_runs_dir = self.project_root / "screenshot_runs"
        self.ui_constraint_runs_dir = self.project_root / "ui_constraint_runs"
        self.ocr_runs_dir = self.project_root / "ocr_runs"
        self.recordings_dir.mkdir(parents=True, exist_ok=True)
        self.generated_dir.mkdir(parents=True, exist_ok=True)
        self.screenshot_runs_dir.mkdir(parents=True, exist_ok=True)
        self.ui_constraint_runs_dir.mkdir(parents=True, exist_ok=True)
        self.ocr_runs_dir.mkdir(parents=True, exist_ok=True)
        self.screenshot_capture_types = {"click", "right_click", "double_click", "scroll", "drag", "type_text", "hotkey"}

        self.status_var = tk.StringVar(value="Ready")
        self.tip_var = tk.StringVar(value="Record or load a JSON file, then edit steps or replay them.")
        self.count_var = tk.StringVar(value="0 actions (0 enabled)")
        self.last_file_var = tk.StringVar(value="No file loaded.")
        self.script_var = tk.StringVar(value="No Python script selected.")
        self.screenshot_var = tk.StringVar(value="Screenshots: no screenshot run yet.")
        self.ui_constraints_var = tk.StringVar(value="UI constraints: no report yet.")
        self.action_type_var = tk.StringVar(value=next(iter(ACTION_DEFINITIONS)))
        self.ocr_status_var = tk.StringVar(value="OCR / QA：就绪。")
        self.langtool_root_var = tk.StringVar(value=str(DEFAULT_LANGTOOL_ROOT))
        self.ocr_screenshots_var = tk.StringVar()
        self.ocr_output_var = tk.StringVar(value=str(self.ocr_runs_dir / f"ocr_{_timestamp_slug()}-es"))
        self.ocr_lang_var = tk.StringVar(value="es")
        self.qa_lang_var = tk.StringVar(value="es")
        self.ocr_fast_det_var = tk.BooleanVar(value=True)
        self.ocr_preprocess_var = tk.BooleanVar(value=False)
        self.ocr_mkldnn_var = tk.BooleanVar(value=False)
        self.ocr_threads_var = tk.StringVar(value="10")
        self.qa_ocr_dir_var = tk.StringVar()
        self.qa_screenshots_var = tk.StringVar()
        self.qa_translations_var = tk.StringVar()
        self.qa_baseline_ocr_var = tk.StringVar()
        self.qa_manual_review_var = tk.StringVar()
        self.qa_manual_pass_rules_var = tk.StringVar()
        self.qa_output_var = tk.StringVar()
        self.qa_max_crops_var = tk.StringVar(value="3000")
        self.qa_annotate_low_risk_var = tk.BooleanVar(value=False)

        self.current_recording = None
        self.current_json_path = None
        self.current_script_path = None
        self._start_delay_ms = 1500
        self._execution_start_delay_ms = 700
        self._pending_start = None
        self._countdown_after = None
        self._recording_status_after = None
        self._countdown_remaining = 0
        self._countdown_label = ""
        self._countdown_callback = None
        self._is_replaying = False
        self._is_replay_screenshot = False
        self._stop_requested = threading.Event()
        self._execution_stop_listener = None
        self._field_bindings = []
        self._background_task_running = False
        self._current_ocr_process = None

        self.recorder = DesktopRecorder(stop_callback=self._stop_from_hotkey, stop_hotkey="f8")

        self._configure_window()
        self._build_ui()
        self._refresh_button_states()

    def _configure_window(self):
        self.root.title("Desktop Recorder")
        self.root.geometry("1080x700")
        self.root.minsize(980, 620)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        container = ttk.Frame(self.root, padding=12)
        container.pack(fill="both", expand=True)

        ttk.Label(container, text="Desktop Recorder", font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(container, textvariable=self.status_var).pack(anchor="w", pady=(8, 0))
        ttk.Label(container, textvariable=self.tip_var, wraplength=1020, justify="left").pack(anchor="w", pady=(4, 0))
        ttk.Label(container, textvariable=self.count_var).pack(anchor="w", pady=(4, 0))
        ttk.Label(container, textvariable=self.last_file_var, wraplength=1020, justify="left").pack(anchor="w", pady=(4, 0))
        ttk.Label(container, textvariable=self.script_var, wraplength=1020, justify="left").pack(anchor="w", pady=(4, 10))
        ttk.Label(container, textvariable=self.screenshot_var, wraplength=1020, justify="left").pack(anchor="w", pady=(0, 10))
        ttk.Label(container, textvariable=self.ui_constraints_var, wraplength=1020, justify="left").pack(anchor="w", pady=(0, 10))

        notebook = ttk.Notebook(container)
        notebook.pack(fill="both", expand=True, pady=(10, 0))
        recorder_tab = ttk.Frame(notebook, padding=(0, 8, 0, 0))
        ocr_tab = ttk.Frame(notebook, padding=(0, 8, 0, 0))
        notebook.add(recorder_tab, text="Recorder")
        notebook.add(ocr_tab, text="OCR / QA")

        self._build_toolbar(recorder_tab)

        body = ttk.Panedwindow(recorder_tab, orient="horizontal")
        body.pack(fill="both", expand=True, pady=(10, 0))

        left = ttk.Frame(body, padding=(0, 0, 12, 0))
        right = ttk.Frame(body)
        body.add(left, weight=3)
        body.add(right, weight=2)

        self._build_action_panel(left)
        self._build_editor_panel(right)
        self._build_ocr_qa_tab(ocr_tab)

    def _build_toolbar(self, parent):
        toolbar = ttk.Frame(parent)
        toolbar.pack(fill="x")

        self.start_button = ttk.Button(toolbar, text="Start Recording", command=self.start_recording)
        self.stop_button = ttk.Button(toolbar, text="Stop / Cancel", command=self.stop_recording)
        self.load_json_button = ttk.Button(toolbar, text="Load JSON", command=self.load_json)
        self.save_button = ttk.Button(toolbar, text="Save JSON", command=self.save_json)
        self.generate_button = ttk.Button(toolbar, text="Generate Python", command=self.generate_python)
        self.replay_button = ttk.Button(toolbar, text="Replay Actions", command=self.replay_actions)
        self.replay_screenshot_button = ttk.Button(toolbar, text="Replay + Screenshot", command=self.replay_with_screenshots)
        self.replay_constraints_button = ttk.Button(toolbar, text="Replay + UI Constraints", command=self.replay_with_ui_constraints)
        self.replay_dump_screenshot_button = ttk.Button(
            toolbar,
            text="Replay + Dump + Screenshot",
            command=self.replay_with_dump_screenshot,
        )
        self.build_constraints_button = ttk.Button(toolbar, text="Build UI Constraints", command=self.build_ui_constraints)
        self.load_script_button = ttk.Button(toolbar, text="Load Python", command=self.load_python_script)
        self.run_script_button = ttk.Button(toolbar, text="Run Python", command=self.run_loaded_script)
        self.clear_button = ttk.Button(toolbar, text="Clear", command=self.clear_recording)

        buttons = [
            self.start_button,
            self.stop_button,
            self.load_json_button,
            self.save_button,
            self.generate_button,
            self.replay_button,
            self.replay_screenshot_button,
            self.replay_constraints_button,
            self.replay_dump_screenshot_button,
            self.build_constraints_button,
            self.load_script_button,
            self.run_script_button,
            self.clear_button,
        ]
        for index, button in enumerate(buttons):
            button.grid(row=index // 5, column=index % 5, padx=(0, 8), pady=4, sticky="ew")

        for column in range(5):
            toolbar.columnconfigure(column, weight=1)

    def _build_action_panel(self, parent):
        ttk.Label(parent, text="Actions", font=("Segoe UI", 11, "bold")).pack(anchor="w")

        list_frame = ttk.Frame(parent)
        list_frame.pack(fill="both", expand=True, pady=(8, 8))

        self.action_list = tk.Listbox(list_frame, activestyle="none", exportselection=False)
        self.action_list.pack(side="left", fill="both", expand=True)
        self.action_list.bind("<<ListboxSelect>>", self._on_action_select)

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.action_list.yview)
        scrollbar.pack(side="right", fill="y")
        self.action_list.config(yscrollcommand=scrollbar.set)

        add_frame = ttk.Frame(parent)
        add_frame.pack(fill="x", pady=(0, 8))
        ttk.Label(add_frame, text="New action:").pack(side="left")
        self.action_type_box = ttk.Combobox(
            add_frame,
            textvariable=self.action_type_var,
            values=list(ACTION_DEFINITIONS.keys()),
            state="readonly",
            width=18,
        )
        self.action_type_box.pack(side="left", padx=(8, 8))
        self.add_action_button = ttk.Button(add_frame, text="Add", command=self.add_action)
        self.add_action_button.pack(side="left")

        ops = ttk.Frame(parent)
        ops.pack(fill="x")
        self.copy_action_button = ttk.Button(ops, text="Copy", command=self.copy_action)
        self.delete_action_button = ttk.Button(ops, text="Delete", command=self.delete_action)
        self.move_up_button = ttk.Button(ops, text="Move Up", command=lambda: self.move_selected_action(-1))
        self.move_down_button = ttk.Button(ops, text="Move Down", command=lambda: self.move_selected_action(1))
        self.toggle_button = ttk.Button(ops, text="Enable / Disable", command=self.toggle_selected_action)

        for index, button in enumerate(
            [
                self.copy_action_button,
                self.delete_action_button,
                self.move_up_button,
                self.move_down_button,
                self.toggle_button,
            ]
        ):
            button.grid(row=0, column=index, padx=(0, 8), pady=4, sticky="ew")
            ops.columnconfigure(index, weight=1)

    def _build_editor_panel(self, parent):
        ttk.Label(parent, text="Selected Action", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.editor_summary_var = tk.StringVar(value="No action selected.")
        ttk.Label(parent, textvariable=self.editor_summary_var, wraplength=360, justify="left").pack(anchor="w", pady=(8, 8))

        self.editor_frame = ttk.Frame(parent)
        self.editor_frame.pack(fill="both", expand=True)

        self.apply_button = ttk.Button(parent, text="Apply Changes", command=self.apply_action_changes)
        self.apply_button.pack(fill="x", pady=(8, 0))

    def _build_ocr_qa_tab(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)

        page_canvas = tk.Canvas(parent, highlightthickness=0)
        page_scrollbar = ttk.Scrollbar(parent, orient="vertical", command=page_canvas.yview)
        content = ttk.Frame(page_canvas)
        content_window = page_canvas.create_window((0, 0), window=content, anchor="nw")
        page_canvas.configure(yscrollcommand=page_scrollbar.set)
        page_canvas.grid(row=0, column=0, sticky="nsew")
        page_scrollbar.grid(row=0, column=1, sticky="ns")

        def resize_content(event):
            page_canvas.itemconfigure(content_window, width=event.width)

        def update_scroll_region(_event=None):
            page_canvas.configure(scrollregion=page_canvas.bbox("all"))

        def scroll_page(event):
            page_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        def bind_page_scroll(_event):
            page_canvas.bind_all("<MouseWheel>", scroll_page)

        def unbind_page_scroll(_event):
            page_canvas.unbind_all("<MouseWheel>")

        page_canvas.bind("<Configure>", resize_content)
        content.bind("<Configure>", update_scroll_region)
        content.bind("<Enter>", bind_page_scroll)
        content.bind("<Leave>", unbind_page_scroll)
        content.columnconfigure(0, weight=1)
        content.rowconfigure(2, weight=1)

        ttk.Label(content, textvariable=self.ocr_status_var, wraplength=1020, justify="left").grid(
            row=0,
            column=0,
            sticky="ew",
            pady=(0, 10),
        )

        langtool = ttk.LabelFrame(content, text="LangTool 设置")
        langtool.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        langtool.columnconfigure(1, weight=1)
        self._path_row(langtool, 0, "LangTool 根目录", self.langtool_root_var, "directory")

        tool_tabs = ttk.Notebook(content)
        tool_tabs.grid(row=2, column=0, sticky="nsew")
        ocr = ttk.Frame(tool_tabs, padding=10)
        qa = ttk.Frame(tool_tabs, padding=10)
        log = ttk.Frame(tool_tabs, padding=10)
        tool_tabs.add(ocr, text="OCR识别")
        tool_tabs.add(qa, text="QA报告")
        tool_tabs.add(log, text="运行日志")

        ocr.columnconfigure(1, weight=1)
        ttk.Label(ocr, text="批量 OCR 识别", font=("Segoe UI", 11, "bold")).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))
        row = 1
        row = self._path_row(ocr, row, "截图目录", self.ocr_screenshots_var, "directory")
        row = self._path_row(ocr, row, "OCR输出目录", self.ocr_output_var, "directory_save")
        ttk.Label(ocr, text="识别语言").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Combobox(
            ocr,
            textvariable=self.ocr_lang_var,
            values=["es", "ch", "en", "tr"],
            state="readonly",
            width=12,
        ).grid(row=row, column=1, sticky="w", padx=(8, 8), pady=4)
        ttk.Label(ocr, text="ch=中文，es=西语，en=英文，tr=土耳其语。").grid(row=row, column=2, columnspan=2, sticky="w", pady=4)
        row += 1
        ttk.Label(ocr, text="CPU线程数").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(ocr, textvariable=self.ocr_threads_var, width=10).grid(row=row, column=1, sticky="w", padx=(8, 8), pady=4)
        row += 1
        checks = ttk.Frame(ocr)
        checks.grid(row=row, column=0, columnspan=4, sticky="w", pady=(4, 8))
        ttk.Checkbutton(checks, text="FastDet", variable=self.ocr_fast_det_var).pack(side="left", padx=(0, 16))
        ttk.Checkbutton(checks, text="Preprocess", variable=self.ocr_preprocess_var).pack(side="left", padx=(0, 16))
        ttk.Checkbutton(checks, text="Enable MKL-DNN", variable=self.ocr_mkldnn_var).pack(side="left")
        row += 1
        ocr_help = ttk.LabelFrame(ocr, text="参数说明")
        ocr_help.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(0, 10))
        ocr_help.columnconfigure(0, weight=1)
        ttk.Label(
            ocr_help,
            text=(
                "CPU线程数：控制 OCR 使用的 CPU 线程数量，一般填 8-12；机器卡顿就调小。\n"
                "FastDet：使用更快的检测模型，适合大量 UI 截图，推荐开启。\n"
                "Preprocess：先做灰度/阈值预处理，遇到低对比度、小字、背景干扰时可试；正常 UI 可不开。\n"
                "Enable MKL-DNN：理论上可加速 CPU 推理，但当前环境可能有兼容问题，除非明确测试通过，否则建议关闭。"
            ),
            wraplength=1020,
            justify="left",
        ).grid(row=0, column=0, sticky="ew", padx=8, pady=6)
        row += 1
        ocr_actions = ttk.Frame(ocr)
        ocr_actions.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(4, 0))
        self.ocr_run_button = ttk.Button(ocr_actions, text="开始OCR", command=self.run_ocr_from_ui)
        self.ocr_run_button.pack(side="left")
        ttk.Button(ocr_actions, text="打开OCR输出", command=lambda: self.open_path(self.ocr_output_var.get())).pack(side="left", padx=(8, 0))
        ttk.Button(ocr_actions, text="生成时间戳输出目录", command=self.suggest_ocr_output).pack(side="left", padx=(8, 0))

        qa.columnconfigure(1, weight=1)
        ttk.Label(qa, text="生成 QA 报告", font=("Segoe UI", 11, "bold")).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))
        row = 1
        ttk.Label(qa, text="目标语言").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Combobox(
            qa,
            textvariable=self.qa_lang_var,
            values=["es", "tr", "en"],
            state="readonly",
            width=12,
        ).grid(row=row, column=1, sticky="w", padx=(8, 8), pady=4)
        ttk.Label(qa, text="es=西语，tr=土耳其语，en=英文。只跑QA时请确认这里。").grid(row=row, column=2, columnspan=2, sticky="w", pady=4)
        row += 1
        row = self._path_row(qa, row, "目标语言OCR目录", self.qa_ocr_dir_var, "directory")
        row = self._path_row(qa, row, "目标语言截图目录", self.qa_screenshots_var, "directory")
        row = self._path_row(qa, row, "翻译表Excel", self.qa_translations_var, "file")
        row = self._path_row(qa, row, "中文基准OCR目录", self.qa_baseline_ocr_var, "directory_optional")
        row = self._path_row(qa, row, "上次人工审核报告", self.qa_manual_review_var, "file_optional")
        row = self._path_row(qa, row, "人工通过规则报告", self.qa_manual_pass_rules_var, "file_optional")
        row = self._path_row(qa, row, "QA输出Excel", self.qa_output_var, "file_save")
        ttk.Label(qa, text="最多裁剪图数量").grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(qa, textvariable=self.qa_max_crops_var, width=10).grid(row=row, column=1, sticky="w", padx=(8, 8), pady=4)
        row += 1
        ttk.Checkbutton(qa, text="标注低风险文字框", variable=self.qa_annotate_low_risk_var).grid(row=row, column=0, columnspan=4, sticky="w", pady=4)
        row += 1
        qa_help = ttk.LabelFrame(qa, text="QA参数说明")
        qa_help.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(0, 10))
        qa_help.columnconfigure(0, weight=1)
        ttk.Label(
            qa_help,
            text=(
                "中文基准OCR目录：用中文版截图识别出的中文文本和坐标来辅助确认 Key，能减少目标语言 OCR 误匹配。\n"
                "目标语言：只生成QA、不重跑OCR时，以这里为准；选择OCR目录后会尽量从目录名自动推断。\n"
                "上次人工审核报告：导入人工结论、人工指定Key等复审信息。\n"
                "人工通过规则报告：把你已确认“无需修改”的误报沉淀为自动通过规则，下次同类问题不再进入风险区。\n"
                "最多裁剪图数量：控制生成多少张问题裁剪图；数值越大，报告辅助图片越完整，但生成更慢。"
            ),
            wraplength=1020,
            justify="left",
        ).grid(row=0, column=0, sticky="ew", padx=8, pady=6)
        row += 1
        qa_actions = ttk.Frame(qa)
        qa_actions.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(4, 0))
        self.qa_run_button = ttk.Button(qa_actions, text="生成QA报告", command=self.generate_qa_from_ui)
        self.qa_run_button.pack(side="left")
        ttk.Button(qa_actions, text="打开QA输出", command=lambda: self.open_path(self.qa_output_var.get())).pack(side="left", padx=(8, 0))
        ttk.Button(qa_actions, text="生成输出文件名", command=self.suggest_qa_output).pack(side="left", padx=(8, 0))

        log.columnconfigure(0, weight=1)
        ttk.Label(
            log,
            text="运行日志会显示在下方固定的“运行进度”框里，运行时可以直接滚动查看下载、识别和报错信息。",
            wraplength=1020,
            justify="left",
        ).grid(row=0, column=0, sticky="ew")

        progress = ttk.LabelFrame(content, text="运行进度")
        progress.grid(row=3, column=0, sticky="nsew", pady=(10, 0))
        progress.rowconfigure(0, weight=1)
        progress.columnconfigure(0, weight=1)
        self.ocr_log_text = tk.Text(progress, wrap="word", height=8)
        self.ocr_log_text.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=8)
        log_scrollbar = ttk.Scrollbar(progress, orient="vertical", command=self.ocr_log_text.yview)
        log_scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 8), pady=8)
        self.ocr_log_text.configure(yscrollcommand=log_scrollbar.set)

        bottom = ttk.Frame(content)
        bottom.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        ttk.Button(bottom, text="停止当前任务", command=self.stop_recording).pack(side="left")
        ttk.Button(bottom, text="清空日志", command=self.clear_ocr_log).pack(side="left", padx=(8, 0))
        ttk.Button(bottom, text="打开输出目录", command=self.open_current_ocr_output).pack(side="right")
        self.pipeline_run_button = ttk.Button(bottom, text="Replay + OCR + QA", command=self.replay_ocr_qa_pipeline)
        self.pipeline_run_button.pack(side="right", padx=(0, 8))

    def _path_row(self, parent, row, label, variable, kind):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=4)
        ttk.Entry(parent, textvariable=variable).grid(row=row, column=1, columnspan=2, sticky="ew", padx=(8, 8), pady=4)
        ttk.Button(parent, text="选择", command=lambda: self.browse_ocr_path(variable, kind)).grid(
            row=row,
            column=3,
            sticky="ew",
            pady=4,
        )
        return row + 1

    def start_recording(self):
        if self.recorder.is_recording or self._pending_start is not None or self._countdown_after is not None:
            return

        self.status_var.set("Arming")
        self.tip_var.set("Recording starts in 1.5 seconds. Switch to the target app. Press F8 to stop.")
        self._pending_start = self.root.after(self._start_delay_ms, self._begin_recording)
        self.root.after(250, self.root.iconify)
        self._refresh_button_states()

    def _begin_recording(self):
        self._pending_start = None
        try:
            self.recorder.start()
        except Exception as exc:
            self.status_var.set("Recording failed")
            self.tip_var.set(f"Could not start input listeners: {exc}")
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            messagebox.showerror("Recording failed", str(exc))
            self._refresh_button_states()
            return

        self.status_var.set("Recording")
        self.tip_var.set("Recording now. Press F8 to stop and return to this window.")
        self._update_recording_status()
        self._refresh_button_states()

    def stop_recording(self):
        if self._countdown_after is not None:
            self.root.after_cancel(self._countdown_after)
            self._countdown_after = None
            self._countdown_callback = None
            self.status_var.set("Cancelled")
            self.tip_var.set("Pending execution cancelled.")
            self.root.deiconify()
            self._refresh_button_states()
            return

        if self._pending_start is not None:
            self.root.after_cancel(self._pending_start)
            self._pending_start = None
            self.root.deiconify()
            self.status_var.set("Cancelled")
            self.tip_var.set("Start cancelled.")
            self._refresh_button_states()
            return

        if self._is_replaying or self._background_task_running:
            self._request_stop_execution()
            return

        if not self.recorder.is_recording:
            return

        if self._recording_status_after is not None:
            self.root.after_cancel(self._recording_status_after)
            self._recording_status_after = None
        self.recorder.stop()
        raw_summary = summarize_raw_events(self.recorder.raw_events)
        self.current_recording = self.recorder.build_recording()
        self.current_json_path = None
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

        self.status_var.set("Stopped")
        if self.current_recording.get("actions"):
            self.tip_var.set("Recording captured. Edit actions, save JSON, replay, or generate Python.")
        elif raw_summary["total"] == 0:
            self.tip_var.set(
                "No input events were captured. Run Recorder with the same/admin privilege as the target app, then try again."
            )
        elif raw_summary["actionable"] == 0:
            self.tip_var.set(
                "Only mouse movement was captured. Click, scroll, drag, or type in the target app before stopping."
            )
        else:
            self.tip_var.set(
                "Input events were captured but no editable actions were produced. Try a simple click test, or check whether the target app is running with higher privileges."
            )
        self.last_file_var.set("Recording ready to edit.")
        self._refresh_action_list(select_index=0)
        self._refresh_button_states()

    def _stop_from_hotkey(self):
        self.root.after(0, self.stop_recording)

    def _update_recording_status(self):
        if not self.recorder.is_recording:
            self._recording_status_after = None
            return

        self.count_var.set(f"Recording {format_raw_event_summary(self.recorder.raw_events)}")
        self.tip_var.set(
            "Recording now. Press F8 to stop. If this count does not increase while you click, run Recorder with the same/admin privilege as the target app."
        )
        self._recording_status_after = self.root.after(500, self._update_recording_status)

    def load_json(self):
        path = filedialog.askopenfilename(
            title="Load Recording JSON",
            initialdir=str(self.recordings_dir),
            filetypes=[("JSON files", "*.json")],
        )
        if not path:
            return

        try:
            loaded = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception as exc:
            messagebox.showerror("Load failed", str(exc))
            return

        self.current_recording = self._normalize_loaded_recording(loaded)
        self.current_json_path = Path(path)
        self.last_file_var.set(f"Loaded JSON: {path}")
        self.status_var.set("Loaded")
        self.tip_var.set("JSON loaded. Select a step to edit it.")
        self._refresh_action_list(select_index=0)
        self._refresh_button_states()

    def save_json(self):
        if not self.current_recording:
            messagebox.showwarning("No recording", "Record or load a JSON file first.")
            return

        default_name = self.current_json_path.name if self.current_json_path else f"recording_{_timestamp_slug()}.json"
        path = filedialog.asksaveasfilename(
            title="Save Recording JSON",
            initialdir=str(self.recordings_dir),
            initialfile=default_name,
            defaultextension=".json",
            filetypes=[("JSON files", "*.json")],
        )
        if not path:
            return

        export_recording_json(self.current_recording, path)
        self.current_json_path = Path(path)
        self.last_file_var.set(f"Saved JSON: {path}")
        self.status_var.set("Saved")
        self._refresh_button_states()

    def generate_python(self):
        if not self.current_recording:
            messagebox.showwarning("No recording", "Record or load a JSON file first.")
            return

        default_path = self.generated_dir / f"playback_{_timestamp_slug()}.py"
        path = filedialog.asksaveasfilename(
            title="Save Python Playback Script",
            initialdir=str(self.generated_dir),
            initialfile=default_path.name,
            defaultextension=".py",
            filetypes=[("Python files", "*.py")],
        )
        if not path:
            return

        script = generate_python_script(self.current_recording)
        Path(path).write_text(script, encoding="utf-8")
        self.current_script_path = Path(path)
        self.script_var.set(f"Loaded Python: {path}")
        self.status_var.set("Generated")
        self.last_file_var.set(f"Saved Python: {path}")
        self._refresh_button_states()

    def load_python_script(self):
        path = filedialog.askopenfilename(
            title="Load Python Playback Script",
            initialdir=str(self.generated_dir),
            filetypes=[("Python files", "*.py")],
        )
        if not path:
            return

        self.current_script_path = Path(path)
        self.script_var.set(f"Loaded Python: {path}")
        self.status_var.set("Python Ready")
        self.tip_var.set("Python script selected. Use Run Python to launch it after a countdown.")
        self._refresh_button_states()

    def run_loaded_script(self):
        if not self.current_script_path:
            messagebox.showwarning("No script", "Load a Python script first.")
            return
        self._start_countdown(
            label="Running Python script",
            callback=self._launch_loaded_script,
        )

    def _launch_loaded_script(self):
        try:
            run_python_script(self.current_script_path)
        except Exception as exc:
            self.root.after(0, lambda: messagebox.showerror("Run failed", str(exc)))
            self.root.after(0, self._restore_after_execution)
            return

        def on_started():
            self.status_var.set("Python script launched")
            self.tip_var.set("The loaded Python script has been started.")
            self._restore_after_execution()

        self.root.after(0, on_started)

    def replay_actions(self):
        if not self.current_recording or not self.current_recording.get("actions"):
            messagebox.showwarning("No actions", "Record or load actions first.")
            return
        self._start_countdown(
            label="Replaying actions",
            callback=self._run_replay_thread,
        )

    def _run_replay_thread(self):
        self._is_replaying = True
        self._start_execution_stop_hotkey()
        actions = list(self.current_recording.get("actions", []))

        def worker():
            try:
                playback_actions(
                    actions,
                    sleep_func=self._sleep_with_stop,
                    should_stop=self._stop_requested.is_set,
                )
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("Replay failed", str(exc)))
            finally:
                self.root.after(0, self._finish_replay)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_replay(self):
        was_stopped = self._stop_requested.is_set()
        self._is_replaying = False
        self._is_replay_screenshot = False
        self._stop_execution_stop_hotkey()
        self.status_var.set("Replay stopped" if was_stopped else "Replay finished")
        self.tip_var.set("Replay was stopped." if was_stopped else "Replay complete. Review or edit actions again.")
        self._restore_after_execution()

    def replay_with_screenshots(self):
        if not self.current_recording or not self.current_recording.get("actions"):
            messagebox.showwarning("No actions", "Record or load actions first.")
            return
        self._start_countdown(
            label="Replaying and capturing screenshots",
            callback=self._run_replay_screenshot_thread,
        )

    def _run_replay_screenshot_thread(self):
        self._is_replaying = True
        self._is_replay_screenshot = True
        self._start_execution_stop_hotkey()
        actions = list(self.current_recording.get("actions", []))
        run_dir = self.screenshot_runs_dir / f"screenshots_{_timestamp_slug()}"
        screenshots_dir = run_dir / "screenshots"
        screenshots_dir.mkdir(parents=True, exist_ok=True)
        captured = {"count": 0}
        self.screenshot_var.set(f"Screenshot run: {screenshots_dir}")

        def after_action(index, action):
            if self._stop_requested.is_set():
                return
            if action.get("type") not in self.screenshot_capture_types:
                return
            screenshot_path = screenshot_path_for_action(screenshots_dir, index, action)
            save_screenshot(screenshot_path)
            captured["count"] += 1

        def worker():
            try:
                playback_actions(
                    actions,
                    sleep_func=self._sleep_with_stop,
                    after_action=after_action,
                    should_stop=self._stop_requested.is_set,
                )
                self.root.after(0, lambda: self._finish_replay_screenshot(screenshots_dir, captured["count"]))
            except Exception as exc:
                error_message = str(exc)
                self.root.after(0, lambda message=error_message: messagebox.showerror("Replay + Screenshot failed", message))
                self.root.after(0, self._finish_replay)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_replay_screenshot(self, screenshots_dir, captured_count):
        was_stopped = self._stop_requested.is_set()
        self._is_replaying = False
        self._is_replay_screenshot = False
        self._stop_execution_stop_hotkey()
        self._sync_ocr_paths_from_screenshots(screenshots_dir)
        self.status_var.set("Replay + Screenshot stopped" if was_stopped else "Replay + Screenshot finished")
        self.tip_var.set(
            "Replay + Screenshot was stopped."
            if was_stopped
            else "截图已准备好，可以在 OCR / QA 页继续运行 LangTool OCR。"
        )
        self.screenshot_var.set(f"Screenshots: {captured_count} images saved to {screenshots_dir}")
        self.ocr_status_var.set(f"OCR / QA：截图已准备好：{screenshots_dir}")
        self._restore_after_execution()

    def replay_with_ui_constraints(self):
        if not self.current_recording or not self.current_recording.get("actions"):
            messagebox.showwarning("No actions", "Record or load actions first.")
            return

        translation_table_path = self._select_optional_translation_table()
        self._start_countdown(
            label="Replaying and collecting UI constraints",
            callback=lambda: self._run_replay_ui_constraints_thread(translation_table_path),
        )

    def _run_replay_ui_constraints_thread(self, translation_table_path=None):
        self._is_replaying = True
        self._start_execution_stop_hotkey()
        actions = list(self.current_recording.get("actions", []))
        run_dir = self.ui_constraint_runs_dir / f"ui_constraints_{_timestamp_slug()}"
        session = WpfConstraintCaptureSession(
            run_dir=run_dir,
            sleep_func=self._sleep_with_stop,
        )
        self.ui_constraints_var.set(f"UI constraints: collecting into {run_dir}")

        def worker():
            try:
                playback_actions(
                    actions,
                    sleep_func=self._sleep_with_stop,
                    after_action=session.capture_after_action,
                    should_stop=self._stop_requested.is_set,
                )
                outputs = session.finish(translation_table_path=translation_table_path)
                self.root.after(0, lambda: self._finish_ui_constraints(run_dir, outputs))
            except Exception as exc:
                error_message = str(exc)
                self.root.after(0, lambda message=error_message: messagebox.showerror("Replay + UI Constraints failed", message))
                self.root.after(0, self._finish_replay)

        threading.Thread(target=worker, daemon=True).start()

    def replay_with_dump_screenshot(self):
        if not self.current_recording or not self.current_recording.get("actions"):
            messagebox.showwarning("No actions", "Record or load actions first.")
            return

        translation_table_path = self._select_optional_translation_table()
        self._start_countdown(
            label="Replaying and collecting UI dumps + screenshots",
            callback=lambda: self._run_replay_dump_screenshot_thread(translation_table_path),
        )

    def _run_replay_dump_screenshot_thread(self, translation_table_path=None):
        self._is_replaying = True
        self._start_execution_stop_hotkey()
        actions = list(self.current_recording.get("actions", []))
        run_dir = self.ui_constraint_runs_dir / f"ui_constraints_{_timestamp_slug()}"
        self.ui_constraints_var.set(f"Replay + Dump + Screenshot: collecting into {run_dir}")

        def worker():
            try:
                outputs = run_replay_ui_dump_capture(
                    actions,
                    run_dir=run_dir,
                    sleep_func=self._sleep_with_stop,
                    should_stop=self._stop_requested.is_set,
                    translation_table_path=translation_table_path,
                )
                self.root.after(0, lambda: self._finish_replay_dump_screenshot(run_dir, outputs))
            except Exception as exc:
                error_message = str(exc)
                self.root.after(
                    0,
                    lambda message=error_message: messagebox.showerror("Replay + Dump + Screenshot failed", message),
                )
                self.root.after(0, self._finish_replay)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_replay_dump_screenshot(self, run_dir, outputs):
        was_stopped = self._stop_requested.is_set()
        self._is_replaying = False
        self._stop_execution_stop_hotkey()
        self._sync_ocr_paths_from_screenshots(run_dir / "screenshots")
        self.status_var.set(
            "Replay + Dump + Screenshot stopped"
            if was_stopped
            else "Replay + Dump + Screenshot finished"
        )
        self.tip_var.set(
            "Replay + Dump + Screenshot was stopped. Partial outputs are available."
            if was_stopped
            else "Screenshots, WPF dumps, manifest, and constraint outputs are ready."
        )
        parts = [
            f"run: {run_dir}",
            f"constraints: {outputs.get('constraints_csv')}",
            f"key summary: {outputs.get('key_summary_csv')}",
        ]
        if outputs.get("translation_review_csv"):
            parts.append(f"translation review: {outputs.get('translation_review_csv')}")
        if outputs.get("manifest"):
            parts.append(f"manifest: {outputs.get('manifest')}")
        self.ui_constraints_var.set("Replay + Dump + Screenshot: " + " | ".join(parts))
        self.ocr_status_var.set(f"OCR / QA：截图已准备好：{run_dir / 'screenshots'}")
        self._restore_after_execution()

    def build_ui_constraints(self):
        paths = filedialog.askopenfilenames(
            title="Load WPF UI Dump JSON files",
            initialdir="D:/data/ui_dump",
            filetypes=[("JSON files", "*.json")],
        )
        if not paths:
            return

        translation_table_path = self._select_optional_translation_table()
        run_dir = self.ui_constraint_runs_dir / f"ui_constraints_{_timestamp_slug()}"
        try:
            outputs = build_ui_constraint_outputs(
                input_paths=list(paths),
                output_dir=run_dir,
                translation_table_path=translation_table_path,
            )
        except Exception as exc:
            messagebox.showerror("Build UI Constraints failed", str(exc))
            return

        self._finish_ui_constraints(run_dir, outputs)

    def _select_optional_translation_table(self):
        if not messagebox.askyesno("Translation Table", "Merge a translation Excel or CSV table into the review output?"):
            return None
        path = filedialog.askopenfilename(
            title="Load Translation Table",
            initialdir=str(self.project_root),
            filetypes=[
                ("Excel or CSV files", "*.xlsx *.csv *.tsv"),
                ("Excel workbooks", "*.xlsx"),
                ("CSV files", "*.csv"),
                ("TSV files", "*.tsv"),
            ],
        )
        return path or None

    def _finish_ui_constraints(self, run_dir, outputs):
        was_stopped = self._stop_requested.is_set()
        self._is_replaying = False
        self._stop_execution_stop_hotkey()
        self.status_var.set("UI constraints stopped" if was_stopped else "UI constraints ready")
        self.tip_var.set(
            "UI constraint replay was stopped. Partial outputs are available."
            if was_stopped
            else "UI constraint outputs are ready: constraints, key summary, and optional translation review."
        )
        parts = [
            f"run: {run_dir}",
            f"constraints: {outputs.get('constraints_csv')}",
            f"key summary: {outputs.get('key_summary_csv')}",
        ]
        if outputs.get("translation_review_csv"):
            parts.append(f"translation review: {outputs.get('translation_review_csv')}")
        if outputs.get("manifest"):
            parts.append(f"manifest: {outputs.get('manifest')}")
        self.ui_constraints_var.set("UI constraints: " + " | ".join(parts))
        self._restore_after_execution()

    def _request_stop_execution(self):
        self._stop_requested.set()
        if self._current_ocr_process is not None and self._current_ocr_process.poll() is None:
            try:
                self._current_ocr_process.terminate()
                self._append_ocr_log("已请求停止当前 OCR/QA 进程。")
            except Exception as exc:
                self._append_ocr_log(f"停止 OCR/QA 进程失败：{exc}")
        self.status_var.set("Stopping")
        self.tip_var.set("Stop requested. Waiting for the current operation to finish.")
        self._refresh_button_states()

    def _sleep_with_stop(self, seconds):
        remaining = float(seconds)
        while remaining > 0 and not self._stop_requested.is_set():
            interval = min(0.1, remaining)
            threading.Event().wait(interval)
            remaining -= interval

    def _start_execution_stop_hotkey(self):
        self._stop_requested.clear()
        self._stop_execution_stop_hotkey()
        try:
            from pynput import keyboard
        except Exception:
            return

        def on_press(key):
            key_name = getattr(key, "name", str(key)).lower()
            if key_name == "f8":
                self.root.after(0, self._request_stop_execution)

        self._execution_stop_listener = keyboard.Listener(on_press=on_press)
        self._execution_stop_listener.start()

    def _stop_execution_stop_hotkey(self):
        if self._execution_stop_listener is not None:
            try:
                self._execution_stop_listener.stop()
            except Exception:
                pass
            self._execution_stop_listener = None

    def _start_countdown(self, label, callback):
        if self._countdown_after is not None or self.recorder.is_recording or self._pending_start is not None or self._is_replaying:
            return

        self._countdown_label = label
        self._countdown_callback = callback
        self._countdown_remaining = 3
        self.tip_var.set("Countdown started. Click Stop / Cancel to abort.")
        self._tick_countdown()
        self._refresh_button_states()

    def _tick_countdown(self):
        self.status_var.set(f"{self._countdown_label} in {self._countdown_remaining}s")
        if self._countdown_remaining == 0:
            callback = self._countdown_callback
            self._countdown_callback = None
            self.root.iconify()
            self._countdown_after = self.root.after(
                self._execution_start_delay_ms,
                lambda callback=callback: self._fire_countdown_callback(callback),
            )
            self._refresh_button_states()
            return

        self._countdown_remaining -= 1
        self._countdown_after = self.root.after(1000, self._tick_countdown)

    def _fire_countdown_callback(self, callback):
        self._countdown_after = None
        callback()
        self._refresh_button_states()

    def _restore_after_execution(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self._refresh_button_states()

    def browse_ocr_path(self, variable, kind):
        current = variable.get().strip()
        initial_dir = current if current and Path(current).exists() else str(self.project_root)
        path = ""
        if kind in {"directory", "directory_optional", "directory_save"}:
            path = filedialog.askdirectory(title="选择文件夹", initialdir=initial_dir)
        elif kind in {"file", "file_optional"}:
            path = filedialog.askopenfilename(
                title="选择文件",
                initialdir=initial_dir,
                filetypes=[("所有文件", "*.*")],
            )
        elif kind == "file_save":
            path = filedialog.asksaveasfilename(
                title="保存文件",
                initialdir=initial_dir,
                defaultextension=".xlsx",
                filetypes=[("Excel工作簿", "*.xlsx"), ("所有文件", "*.*")],
            )
        if path:
            variable.set(path)
            if variable is self.qa_ocr_dir_var:
                self._sync_qa_language_from_ocr_dir(path)

    def open_path(self, value):
        if not value:
            messagebox.showwarning("没有路径", "请先选择一个文件夹或文件。")
            return

        path = Path(value)
        if not path.exists():
            messagebox.showwarning("路径不存在", f"路径不存在：{path}")
            return

        target = path if path.is_dir() else path.parent
        try:
            os.startfile(str(path if path.is_dir() else target))
        except Exception as exc:
            messagebox.showerror("打开失败", str(exc))

    def suggest_ocr_output(self):
        lang = self.ocr_lang_var.get().strip() or "es"
        self.ocr_output_var.set(str(self.ocr_runs_dir / f"ocr_{_timestamp_slug()}-{lang}"))

    def suggest_qa_output(self):
        ocr_dir = self.qa_ocr_dir_var.get().strip() or self.ocr_output_var.get().strip()
        base = Path(ocr_dir) if ocr_dir else self.ocr_runs_dir
        lang = self._selected_qa_language(ocr_dir)
        self.qa_output_var.set(str(base / f"qa_report_{lang}_{_timestamp_slug()}.xlsx"))

    def _infer_language_from_path(self, value):
        text = str(value or "").lower()
        parts = [part for part in re.split(r"[^a-zA-Z]+", text) if part]
        for lang in ("tr", "es", "en"):
            if lang in parts or text.endswith(lang):
                return lang
        if "土耳其" in str(value or ""):
            return "tr"
        if "西语" in str(value or "") or "西班牙" in str(value or ""):
            return "es"
        return ""

    def _sync_qa_language_from_ocr_dir(self, value):
        inferred = self._infer_language_from_path(value)
        if inferred:
            self.qa_lang_var.set(inferred)
            if not self.qa_output_var.get().strip():
                self.suggest_qa_output()
        return inferred

    def _selected_qa_language(self, ocr_dir=None):
        inferred = self._infer_language_from_path(ocr_dir or self.qa_ocr_dir_var.get().strip())
        if inferred:
            self.qa_lang_var.set(inferred)
            return inferred
        return self.qa_lang_var.get().strip() or self.ocr_lang_var.get().strip() or "es"

    def _parse_int(self, value, default):
        text = str(value).strip()
        if not text:
            return default
        try:
            return int(text)
        except ValueError:
            raise ValueError(f"整数格式不正确：{text}")

    def _mark_background_task(self, message):
        self._background_task_running = True
        self.status_var.set(message)
        self._refresh_button_states()

    def _finish_background_task(self, status, tip, restore=False):
        self._background_task_running = False
        self.status_var.set(status)
        self.tip_var.set(tip)
        if restore:
            self._restore_after_execution()
        else:
            self._refresh_button_states()

    def _append_ocr_log(self, message):
        if not hasattr(self, "ocr_log_text"):
            return
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.ocr_log_text.insert(tk.END, f"[{timestamp}] {message}\n")
        self.ocr_log_text.see(tk.END)

    def _append_ocr_log_from_thread(self, message):
        self.root.after(0, lambda text=message: self._append_ocr_log(text))

    def _run_command_with_live_log(self, command, *, cwd, env, log_prefix):
        self._append_ocr_log_from_thread(f"{log_prefix}命令：" + " ".join(command))
        output_parts = []
        process = subprocess.Popen(
            command,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self._current_ocr_process = process
        buffer = ""
        try:
            assert process.stdout is not None
            while True:
                if self._stop_requested.is_set() and process.poll() is None:
                    process.terminate()
                chunk = process.stdout.read(1)
                if chunk == "" and process.poll() is not None:
                    break
                if not chunk:
                    continue
                output_parts.append(chunk)
                if chunk in {"\n", "\r"}:
                    line = buffer.strip()
                    if line:
                        self._append_ocr_log_from_thread(line)
                    buffer = ""
                else:
                    buffer += chunk
                    if len(buffer) >= 160:
                        self._append_ocr_log_from_thread(buffer)
                        buffer = ""
            if buffer.strip():
                self._append_ocr_log_from_thread(buffer.strip())
            return process.wait(), "".join(output_parts)
        finally:
            if self._current_ocr_process is process:
                self._current_ocr_process = None

    def clear_ocr_log(self):
        if hasattr(self, "ocr_log_text"):
            self.ocr_log_text.delete("1.0", tk.END)

    def open_current_ocr_output(self):
        for value in [
            self.qa_output_var.get().strip(),
            self.qa_ocr_dir_var.get().strip(),
            self.ocr_output_var.get().strip(),
        ]:
            if value:
                self.open_path(value)
                return
        messagebox.showwarning("没有输出路径", "请先选择或生成 OCR/QA 输出路径。")

    def _selected_screenshot_dir(self):
        return self.ocr_screenshots_var.get().strip() or self.qa_screenshots_var.get().strip()

    def _sync_ocr_paths_from_screenshots(self, screenshots_dir):
        if screenshots_dir:
            self.ocr_screenshots_var.set(str(screenshots_dir))
            self.qa_screenshots_var.set(str(screenshots_dir))

    def _sync_ocr_output_to_qa(self, output_dir):
        if output_dir:
            self.qa_ocr_dir_var.set(str(output_dir))
            self.qa_lang_var.set(self.ocr_lang_var.get().strip() or "es")
            if not self.qa_output_var.get().strip():
                lang = self.qa_lang_var.get().strip() or "es"
                self.qa_output_var.set(str(Path(output_dir) / f"qa_report_{lang}_{_timestamp_slug()}.xlsx"))

    def run_ocr_from_ui(self):
        if self._background_task_running or self._is_replaying:
            return

        input_dir = self.ocr_screenshots_var.get().strip()
        output_dir = self.ocr_output_var.get().strip()
        langtool_root = self.langtool_root_var.get().strip()
        if not input_dir or not output_dir or not langtool_root:
            messagebox.showwarning("缺少输入", "请先选择截图目录、OCR输出目录和 LangTool 根目录。")
            return

        try:
            cpu_threads = self._parse_int(self.ocr_threads_var.get(), 10)
        except ValueError as exc:
            messagebox.showerror("OCR参数不正确", str(exc))
            return
        language = self.ocr_lang_var.get().strip() or "es"
        preprocess = self.ocr_preprocess_var.get()
        fast_detection = self.ocr_fast_det_var.get()
        enable_mkldnn = self.ocr_mkldnn_var.get()

        self._mark_background_task("正在运行 OCR...")
        self.ocr_status_var.set(f"OCR运行中：{input_dir}")
        self._append_ocr_log(f"开始 OCR。截图目录：{input_dir}")

        def worker():
            try:
                langtool_root_path = Path(langtool_root)
                input_path = Path(input_dir)
                output_path = Path(output_dir)
                python_exe = langtool_root_path / ".venv" / "Scripts" / "python.exe"
                script_path = langtool_root_path / "batch_ocr.py"
                if not python_exe.exists():
                    raise FileNotFoundError(f"找不到 LangTool Python：{python_exe}")
                if not script_path.exists():
                    raise FileNotFoundError(f"找不到 LangTool OCR 脚本：{script_path}")
                if not input_path.exists():
                    raise FileNotFoundError(f"截图目录不存在：{input_path}")
                output_path.mkdir(parents=True, exist_ok=True)
                command = build_langtool_command(
                    langtool_root=langtool_root_path,
                    input_dir=input_path,
                    output_dir=output_path,
                    language=language,
                    preprocess=preprocess,
                    fast_detection=fast_detection,
                    enable_mkldnn=enable_mkldnn,
                    cpu_threads=cpu_threads,
                )
                returncode, combined_output = self._run_command_with_live_log(
                    command,
                    cwd=langtool_root_path,
                    env=build_langtool_env(langtool_root=langtool_root_path, work_dir=output_path),
                    log_prefix="OCR",
                )
            except Exception as exc:
                def finalize_error(message=str(exc)):
                    self.ocr_status_var.set(f"OCR失败：{message}")
                    self._append_ocr_log(f"OCR失败：{message}")
                    self._finish_background_task("OCR失败", message)

                self.root.after(0, finalize_error)
                return

            def finalize():
                self._sync_ocr_output_to_qa(output_path)
                if returncode == 0:
                    self.ocr_status_var.set(f"OCR完成：{output_path}")
                    self._finish_background_task(
                        "OCR完成",
                        f"OCR输出已写入：{output_path}",
                    )
                elif self._stop_requested.is_set():
                    self.ocr_status_var.set("OCR已取消。")
                    self._append_ocr_log("OCR已由用户取消。")
                    self._finish_background_task(
                        "OCR已取消",
                        "OCR任务已取消。",
                    )
                else:
                    message = combined_output.strip() or "OCR进程返回了非零退出码。"
                    self.ocr_status_var.set("OCR失败：详情请查看下方运行进度。")
                    self._append_ocr_log(f"OCR失败：{message}")
                    self._finish_background_task(
                        "OCR失败",
                        "OCR失败，详情请查看 OCR / QA 页下方的运行进度。",
                    )

            self.root.after(0, finalize)

        threading.Thread(target=worker, daemon=True).start()

    def generate_qa_from_ui(self):
        if self._background_task_running or self._is_replaying:
            return

        langtool_root = self.langtool_root_var.get().strip()
        ocr_dir = self.qa_ocr_dir_var.get().strip()
        translations = self.qa_translations_var.get().strip()
        output = self.qa_output_var.get().strip()
        if not langtool_root or not ocr_dir or not translations:
            messagebox.showwarning("缺少输入", "请先选择 LangTool 根目录、OCR输出目录和翻译表。")
            return

        target_language = self._selected_qa_language(ocr_dir)
        if not output or re.search(r"qa_report_(es|tr|en)_", Path(output).name) and f"qa_report_{target_language}_" not in Path(output).name:
            self.suggest_qa_output()
            output = self.qa_output_var.get().strip()

        try:
            max_crops = self._parse_int(self.qa_max_crops_var.get(), 3000)
        except ValueError as exc:
            messagebox.showerror("QA参数不正确", str(exc))
            return
        screenshots_dir = Path(self.qa_screenshots_var.get().strip()) if self.qa_screenshots_var.get().strip() else None
        baseline_ocr_dir = Path(self.qa_baseline_ocr_var.get().strip()) if self.qa_baseline_ocr_var.get().strip() else None
        manual_review_path = Path(self.qa_manual_review_var.get().strip()) if self.qa_manual_review_var.get().strip() else None
        manual_pass_rules_path = (
            Path(self.qa_manual_pass_rules_var.get().strip()) if self.qa_manual_pass_rules_var.get().strip() else None
        )
        annotate_low_risk = self.qa_annotate_low_risk_var.get()

        self._mark_background_task("正在生成 QA 报告...")
        self.ocr_status_var.set(f"QA报告生成中：{ocr_dir}")
        self._append_ocr_log(f"开始生成 QA 报告。OCR目录：{ocr_dir}")

        def worker():
            try:
                langtool_root_path = Path(langtool_root)
                ocr_path = Path(ocr_dir)
                translations_path = Path(translations)
                output_path = Path(output)
                python_exe = langtool_root_path / ".venv" / "Scripts" / "python.exe"
                script_path = langtool_root_path / "qa_ocr_report.py"
                if not python_exe.exists():
                    raise FileNotFoundError(f"找不到 LangTool Python：{python_exe}")
                if not script_path.exists():
                    raise FileNotFoundError(f"找不到 LangTool QA 脚本：{script_path}")
                if not ocr_path.exists():
                    raise FileNotFoundError(f"OCR输出目录不存在：{ocr_path}")
                if not translations_path.exists():
                    raise FileNotFoundError(f"翻译表不存在：{translations_path}")
                output_path.parent.mkdir(parents=True, exist_ok=True)
                command = build_langtool_qa_command(
                    langtool_root=langtool_root_path,
                    ocr_dir=ocr_path,
                    translations_path=translations_path,
                    output_path=output_path,
                    target_language=target_language,
                    screenshots_dir=screenshots_dir,
                    baseline_ocr_dir=baseline_ocr_dir,
                    manual_review_path=manual_review_path,
                    manual_pass_rules_path=manual_pass_rules_path,
                    max_crops=max_crops,
                    annotate_low_risk=annotate_low_risk,
                )
                returncode, combined_output = self._run_command_with_live_log(
                    command,
                    cwd=langtool_root_path,
                    env=build_langtool_env(langtool_root=langtool_root_path, work_dir=output_path.parent),
                    log_prefix="QA",
                )
            except Exception as exc:
                def finalize_error(message=str(exc)):
                    self.ocr_status_var.set(f"QA失败：{message}")
                    self._append_ocr_log(f"QA失败：{message}")
                    self._finish_background_task("QA失败", message)

                self.root.after(0, finalize_error)
                return

            def finalize():
                if returncode == 0:
                    self.ocr_status_var.set(f"QA完成：{output_path}")
                    self._finish_background_task(
                        "QA完成",
                        f"QA报告已写入：{output_path}",
                    )
                elif self._stop_requested.is_set():
                    self.ocr_status_var.set("QA已取消。")
                    self._append_ocr_log("QA已由用户取消。")
                    self._finish_background_task(
                        "QA已取消",
                        "QA任务已取消。",
                    )
                else:
                    message = combined_output.strip() or "QA进程返回了非零退出码。"
                    self.ocr_status_var.set("QA失败：详情请查看下方运行进度。")
                    self._append_ocr_log(f"QA失败：{message}")
                    self._finish_background_task(
                        "QA失败",
                        "QA失败，详情请查看 OCR / QA 页下方的运行进度。",
                    )

            self.root.after(0, finalize)

        threading.Thread(target=worker, daemon=True).start()

    def replay_ocr_qa_pipeline(self):
        if not self.current_recording or not self.current_recording.get("actions"):
            messagebox.showwarning("没有动作", "请先录制或加载动作。")
            return

        langtool_root = self.langtool_root_var.get().strip()
        translations = self.qa_translations_var.get().strip()
        if not langtool_root or not translations:
            messagebox.showwarning("缺少输入", "请先选择 LangTool 根目录和翻译表。")
            return

        try:
            cpu_threads = self._parse_int(self.ocr_threads_var.get(), 10)
            max_crops = self._parse_int(self.qa_max_crops_var.get(), 3000)
        except ValueError as exc:
            messagebox.showerror("参数不正确", str(exc))
            return
        language = self.ocr_lang_var.get().strip() or "es"
        preprocess = self.ocr_preprocess_var.get()
        fast_detection = self.ocr_fast_det_var.get()
        enable_mkldnn = self.ocr_mkldnn_var.get()
        ocr_output_path = Path(self.ocr_output_var.get().strip() or (self.ocr_runs_dir / f"ocr_{_timestamp_slug()}-{language}"))
        self.ocr_output_var.set(str(ocr_output_path))
        qa_output_text = self.qa_output_var.get().strip()
        qa_output_path = Path(qa_output_text) if qa_output_text else ocr_output_path / f"qa_report_{language}_{_timestamp_slug()}.xlsx"
        self.qa_output_var.set(str(qa_output_path))
        baseline_ocr_dir = Path(self.qa_baseline_ocr_var.get().strip()) if self.qa_baseline_ocr_var.get().strip() else None
        manual_review_path = Path(self.qa_manual_review_var.get().strip()) if self.qa_manual_review_var.get().strip() else None
        manual_pass_rules_path = (
            Path(self.qa_manual_pass_rules_var.get().strip()) if self.qa_manual_pass_rules_var.get().strip() else None
        )
        annotate_low_risk = self.qa_annotate_low_risk_var.get()

        self._start_countdown(
            label="回放、OCR 和 QA 将在",
            callback=lambda: self._run_replay_ocr_qa_thread(
                langtool_root=Path(langtool_root),
                translations=Path(translations),
                cpu_threads=cpu_threads,
                max_crops=max_crops,
                language=language,
                preprocess=preprocess,
                fast_detection=fast_detection,
                enable_mkldnn=enable_mkldnn,
                ocr_output_path=ocr_output_path,
                qa_output_path=qa_output_path,
                baseline_ocr_dir=baseline_ocr_dir,
                manual_review_path=manual_review_path,
                manual_pass_rules_path=manual_pass_rules_path,
                annotate_low_risk=annotate_low_risk,
            ),
        )

    def _run_replay_ocr_qa_thread(
        self,
        *,
        langtool_root,
        translations,
        cpu_threads,
        max_crops,
        language,
        preprocess,
        fast_detection,
        enable_mkldnn,
        ocr_output_path,
        qa_output_path,
        baseline_ocr_dir,
        manual_review_path,
        manual_pass_rules_path,
        annotate_low_risk,
    ):
        self._is_replaying = True
        self._start_execution_stop_hotkey()
        actions = list(self.current_recording.get("actions", []))
        run_dir = self.screenshot_runs_dir / f"screenshots_{_timestamp_slug()}"
        screenshots_dir = run_dir / "screenshots"
        screenshots_dir.mkdir(parents=True, exist_ok=True)
        self._sync_ocr_paths_from_screenshots(screenshots_dir)
        self.screenshot_var.set(f"Screenshot run: {screenshots_dir}")
        self.ocr_status_var.set("一键流程运行中：正在回放并采集截图...")
        self._append_ocr_log(f"开始一键流程。截图目录：{screenshots_dir}")

        def after_action(index, action):
            if self._stop_requested.is_set():
                return
            if action.get("type") not in self.screenshot_capture_types:
                return
            screenshot_path = screenshot_path_for_action(screenshots_dir, index, action)
            save_screenshot(screenshot_path)

        def worker():
            try:
                playback_actions(
                    actions,
                    sleep_func=self._sleep_with_stop,
                    after_action=after_action,
                    should_stop=self._stop_requested.is_set,
                )
                if self._stop_requested.is_set():
                    self.root.after(0, lambda: self._finish_replay())
                    return

                self.root.after(
                    0,
                    lambda: self.ocr_status_var.set(f"一键流程运行中：正在 OCR 识别 {screenshots_dir}"),
                )
                ocr_output_path.mkdir(parents=True, exist_ok=True)
                ocr_command = build_langtool_command(
                    langtool_root=langtool_root,
                    input_dir=screenshots_dir,
                    output_dir=ocr_output_path,
                    language=language,
                    preprocess=preprocess,
                    fast_detection=fast_detection,
                    enable_mkldnn=enable_mkldnn,
                    cpu_threads=cpu_threads,
                )
                ocr_returncode, ocr_output = self._run_command_with_live_log(
                    ocr_command,
                    cwd=langtool_root,
                    env=build_langtool_env(langtool_root=langtool_root, work_dir=ocr_output_path),
                    log_prefix="一键流程 OCR",
                )
                if self._stop_requested.is_set():
                    raise RuntimeError("一键流程已由用户取消。")
                if ocr_returncode != 0:
                    raise RuntimeError(ocr_output.strip() or "OCR进程失败。")

                self.root.after(0, lambda: self._sync_ocr_output_to_qa(ocr_output_path))
                self.root.after(
                    0,
                    lambda: self.ocr_status_var.set(f"一键流程运行中：正在生成 QA 报告 {qa_output_path}"),
                )
                qa_output_path.parent.mkdir(parents=True, exist_ok=True)
                qa_command = build_langtool_qa_command(
                    langtool_root=langtool_root,
                    ocr_dir=ocr_output_path,
                    translations_path=translations,
                    output_path=qa_output_path,
                    target_language=language,
                    screenshots_dir=screenshots_dir,
                    baseline_ocr_dir=baseline_ocr_dir,
                    manual_review_path=manual_review_path,
                    manual_pass_rules_path=manual_pass_rules_path,
                    max_crops=max_crops,
                    annotate_low_risk=annotate_low_risk,
                )
                qa_returncode, qa_output = self._run_command_with_live_log(
                    qa_command,
                    cwd=langtool_root,
                    env=build_langtool_env(langtool_root=langtool_root, work_dir=qa_output_path.parent),
                    log_prefix="一键流程 QA",
                )
                if self._stop_requested.is_set():
                    raise RuntimeError("一键流程已由用户取消。")
                if qa_returncode != 0:
                    raise RuntimeError(qa_output.strip() or "QA进程失败。")

                def finalize():
                    self._is_replaying = False
                    self._stop_execution_stop_hotkey()
                    self._background_task_running = False
                    self.status_var.set("一键流程完成")
                    self.tip_var.set(f"回放、OCR 和 QA 已完成。QA报告：{qa_output_path}")
                    self.ocr_status_var.set(f"一键流程完成。QA报告：{qa_output_path}")
                    self._restore_after_execution()

                self.root.after(0, finalize)
            except Exception as exc:
                message = str(exc)

                def finalize_error():
                    self._is_replaying = False
                    self._stop_execution_stop_hotkey()
                    self._background_task_running = False
                    if self._stop_requested.is_set():
                        self.status_var.set("一键流程已取消")
                        self.tip_var.set("一键流程已取消。")
                        self.ocr_status_var.set("一键流程已取消。")
                        self._append_ocr_log("一键流程已由用户取消。")
                    else:
                        self.status_var.set("一键流程失败")
                        self.tip_var.set("一键流程失败，详情请查看 OCR / QA 页下方的运行进度。")
                        self.ocr_status_var.set("一键流程失败：详情请查看下方运行进度。")
                        self._append_ocr_log(f"一键流程失败：{message}")
                    self._restore_after_execution()

                self.root.after(0, finalize_error)

        threading.Thread(target=worker, daemon=True).start()

    def clear_recording(self):
        if self.recorder.is_recording:
            self.stop_recording()

        self.recorder.clear()
        self.current_recording = None
        self.current_json_path = None
        self.current_script_path = None
        self.script_var.set("No Python script selected.")
        self.screenshot_var.set("Screenshots: no screenshot run yet.")
        self.ui_constraints_var.set("UI constraints: no report yet.")
        self.last_file_var.set("No file loaded.")
        self.status_var.set("Ready")
        self.tip_var.set("Record or load a JSON file, then edit steps or replay them.")
        self._refresh_action_list(select_index=None)
        self._refresh_button_states()

    def add_action(self):
        self._ensure_recording()
        action = create_default_action(self.action_type_var.get())
        self.current_recording["actions"].append(action)
        self._refresh_action_list(select_index=len(self.current_recording["actions"]) - 1)
        self.status_var.set("Action added")
        self.tip_var.set("The new action was added at the end of the list.")
        self._refresh_button_states()

    def copy_action(self):
        index = self._selected_index()
        if index is None:
            return
        copied = duplicate_action(self.current_recording["actions"][index])
        self.current_recording["actions"].insert(index + 1, copied)
        self._refresh_action_list(select_index=index + 1)
        self.status_var.set("Action copied")
        self._refresh_button_states()

    def delete_action(self):
        index = self._selected_index()
        if index is None:
            return
        del self.current_recording["actions"][index]
        next_index = min(index, len(self.current_recording["actions"]) - 1)
        self._refresh_action_list(select_index=next_index if next_index >= 0 else None)
        self.status_var.set("Action deleted")
        self._refresh_button_states()

    def move_selected_action(self, offset):
        index = self._selected_index()
        if index is None:
            return
        moved, new_index = move_action(self.current_recording["actions"], index, offset)
        self.current_recording["actions"] = moved
        self._refresh_action_list(select_index=new_index)
        self.status_var.set("Action moved")
        self._refresh_button_states()

    def toggle_selected_action(self):
        index = self._selected_index()
        if index is None:
            return
        action = dict(self.current_recording["actions"][index])
        action["enabled"] = not is_action_enabled(action)
        self.current_recording["actions"][index] = action
        self._refresh_action_list(select_index=index)
        self.status_var.set("Action updated")
        self._refresh_button_states()

    def apply_action_changes(self):
        index = self._selected_index()
        if index is None:
            return

        action = dict(self.current_recording["actions"][index])
        try:
            for binding in self._field_bindings:
                if binding["field"] == "enabled":
                    action["enabled"] = bool(binding["var"].get())
                    continue
                action = update_action_field(
                    action,
                    binding["field"],
                    binding["var"].get(),
                    binding["field_type"],
                )
        except Exception as exc:
            messagebox.showerror("Invalid value", str(exc))
            return

        self.current_recording["actions"][index] = action
        self._refresh_action_list(select_index=index)
        self.status_var.set("Changes applied")
        self._refresh_button_states()

    def _refresh_action_list(self, select_index):
        self.action_list.delete(0, tk.END)
        if not self.current_recording:
            self.editor_summary_var.set("No action selected.")
            self._render_editor(None)
            self._update_counts()
            return

        for action in self.current_recording.get("actions", []):
            self.action_list.insert(tk.END, summarize_action(action))

        if select_index is not None and self.current_recording["actions"]:
            self.action_list.selection_set(select_index)
            self.action_list.activate(select_index)
            self.action_list.see(select_index)
        self._on_action_select()
        self._update_counts()

    def _on_action_select(self, _event=None):
        index = self._selected_index()
        if index is None or not self.current_recording or not self.current_recording.get("actions"):
            self.editor_summary_var.set("No action selected.")
            self._render_editor(None)
            return

        action = self.current_recording["actions"][index]
        self.editor_summary_var.set(summarize_action(action))
        self._render_editor(action)
        self._refresh_button_states()

    def _render_editor(self, action):
        for child in self.editor_frame.winfo_children():
            child.destroy()

        self._field_bindings = []
        if action is None:
            return

        ttk.Label(self.editor_frame, text=f"Type: {action['type']}").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        enabled_var = tk.BooleanVar(value=is_action_enabled(action))
        ttk.Label(self.editor_frame, text="Enabled").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Checkbutton(self.editor_frame, variable=enabled_var).grid(row=1, column=1, sticky="w", pady=4)
        self._field_bindings.append({"field": "enabled", "field_type": "bool", "var": enabled_var})

        field_rows = ACTION_DEFINITIONS[action["type"]]["fields"]
        for row_index, (field_name, field_type) in enumerate(field_rows, start=2):
            ttk.Label(self.editor_frame, text=field_name).grid(row=row_index, column=0, sticky="w", padx=(0, 8), pady=4)
            widget, variable = self._create_editor_widget(field_name, field_type, action)
            widget.grid(row=row_index, column=1, sticky="ew", pady=4)
            self._field_bindings.append({"field": field_name, "field_type": field_type, "var": variable})

        self.editor_frame.columnconfigure(1, weight=1)

    def _create_editor_widget(self, field_name, field_type, action):
        current_value = action.get(field_name, "")
        if field_type == "choice":
            variable = tk.StringVar(value=str(current_value))
            widget = ttk.Combobox(self.editor_frame, textvariable=variable, values=["left", "right"], state="readonly")
            return widget, variable
        if field_type == "keys":
            variable = tk.StringVar(value=", ".join(current_value))
            widget = ttk.Entry(self.editor_frame, textvariable=variable)
            return widget, variable

        variable = tk.StringVar(value=str(current_value))
        widget = ttk.Entry(self.editor_frame, textvariable=variable)
        return widget, variable

    def _selected_index(self):
        selection = self.action_list.curselection()
        return selection[0] if selection else None

    def _update_counts(self):
        if not self.current_recording:
            self.count_var.set("0 actions (0 enabled)")
            return

        actions = self.current_recording.get("actions", [])
        enabled_count = sum(1 for action in actions if is_action_enabled(action))
        self.count_var.set(f"{len(actions)} actions ({enabled_count} enabled)")

    def _refresh_button_states(self):
        has_recording = bool(self.current_recording and self.current_recording.get("actions") is not None)
        has_actions = bool(self.current_recording and self.current_recording.get("actions"))
        has_selection = self._selected_index() is not None
        busy = (
            self._pending_start is not None
            or self.recorder.is_recording
            or self._countdown_after is not None
            or self._is_replaying
            or self._background_task_running
        )

        self.start_button.state(["disabled"] if busy else ["!disabled"])
        self.stop_button.state(["!disabled"] if busy else ["disabled"])
        self.load_json_button.state(["disabled"] if busy else ["!disabled"])
        self.save_button.state(["!disabled"] if has_recording and not busy else ["disabled"])
        self.generate_button.state(["!disabled"] if has_recording and not busy else ["disabled"])
        self.replay_button.state(["!disabled"] if has_actions and not busy else ["disabled"])
        self.replay_screenshot_button.state(["!disabled"] if has_actions and not busy else ["disabled"])
        self.replay_constraints_button.state(["!disabled"] if has_actions and not busy else ["disabled"])
        self.replay_dump_screenshot_button.state(["!disabled"] if has_actions and not busy else ["disabled"])
        self.build_constraints_button.state(["disabled"] if busy else ["!disabled"])
        self.load_script_button.state(["disabled"] if busy else ["!disabled"])
        self.run_script_button.state(["!disabled"] if self.current_script_path and not busy else ["disabled"])
        self.clear_button.state(["disabled"] if busy else ["!disabled"])
        for button in [self.ocr_run_button, self.qa_run_button]:
            button.state(["disabled"] if busy else ["!disabled"])
        self.pipeline_run_button.state(["!disabled"] if has_actions and not busy else ["disabled"])

        action_buttons = [
            self.add_action_button,
            self.copy_action_button,
            self.delete_action_button,
            self.move_up_button,
            self.move_down_button,
            self.toggle_button,
            self.apply_button,
        ]

        self.add_action_button.state(["disabled"] if busy else ["!disabled"])
        for button in [self.copy_action_button, self.delete_action_button, self.move_up_button, self.move_down_button, self.toggle_button, self.apply_button]:
            button.state(["!disabled"] if has_selection and not busy else ["disabled"])

    def _ensure_recording(self):
        if self.current_recording is None:
            self.current_recording = {
                "version": RECORDING_VERSION,
                "created_at": datetime.now().astimezone().isoformat(),
                "screen": {"width": 0, "height": 0},
                "actions": [],
            }

    def _normalize_loaded_recording(self, loaded):
        self._ensure_recording()
        recording = {
            "version": loaded.get("version", RECORDING_VERSION),
            "created_at": loaded.get("created_at", datetime.now().astimezone().isoformat()),
            "screen": loaded.get("screen", {"width": 0, "height": 0}),
            "actions": loaded.get("actions", []),
        }
        return recording

    def _on_close(self):
        if self._pending_start is not None:
            self.root.after_cancel(self._pending_start)
            self._pending_start = None
        if self._recording_status_after is not None:
            self.root.after_cancel(self._recording_status_after)
            self._recording_status_after = None
        if self._countdown_after is not None:
            self.root.after_cancel(self._countdown_after)
            self._countdown_after = None
        self._stop_requested.set()
        self._stop_execution_stop_hotkey()
        if self.recorder.is_recording:
            self.recorder.stop()
        self.root.destroy()


def _timestamp_slug():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def main() -> None:
    root = tk.Tk()
    ttk.Style(root).theme_use("vista")
    RecorderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
