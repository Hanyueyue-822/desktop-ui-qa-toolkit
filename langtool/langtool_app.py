from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


class LangToolApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.project_root = Path(__file__).resolve().parent
        self.output_dir = self.project_root / "output"
        self.python_exe = self.project_root / ".venv" / "Scripts" / "python.exe"
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.current_process: subprocess.Popen | None = None
        self.worker_thread: threading.Thread | None = None
        self.task_running = False

        self.status_var = tk.StringVar(value="就绪")
        self.process_var = tk.StringVar(value="当前没有运行中的任务。")

        self.ocr_input_var = tk.StringVar()
        self.ocr_output_var = tk.StringVar(value=str(self.output_dir / f"ocr_{_timestamp_slug()}"))
        self.ocr_lang_var = tk.StringVar(value="es")
        self.ocr_fast_det_var = tk.BooleanVar(value=True)
        self.ocr_preprocess_var = tk.BooleanVar(value=False)
        self.ocr_mkldnn_var = tk.BooleanVar(value=False)
        self.ocr_threads_var = tk.StringVar(value="10")

        self.qa_ocr_dir_var = tk.StringVar()
        self.qa_screenshots_var = tk.StringVar()
        self.qa_translations_var = tk.StringVar()
        self.qa_baseline_var = tk.StringVar()
        self.qa_manual_review_var = tk.StringVar()
        self.qa_manual_pass_var = tk.StringVar()
        self.qa_output_var = tk.StringVar()
        self.qa_max_crops_var = tk.StringVar(value="3000")
        self.qa_annotate_low_var = tk.BooleanVar(value=False)

        self._configure_window()
        self._build_ui()
        self._poll_log_queue()

    def _configure_window(self) -> None:
        self.root.title("LangTool OCR 与西语界面 QA 工具")
        self.root.geometry("1180x760")
        self.root.minsize(1040, 660)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, padding=12)
        container.pack(fill="both", expand=True)

        ttk.Label(container, text="LangTool OCR 与西语界面 QA 工具", font=("Segoe UI", 15, "bold")).pack(anchor="w")
        ttk.Label(container, textvariable=self.status_var).pack(anchor="w", pady=(8, 0))
        ttk.Label(container, textvariable=self.process_var, wraplength=1120, justify="left").pack(anchor="w", pady=(4, 10))

        notebook = ttk.Notebook(container)
        notebook.pack(fill="both", expand=True)

        ocr_tab = ttk.Frame(notebook, padding=10)
        qa_tab = ttk.Frame(notebook, padding=10)
        log_tab = ttk.Frame(notebook, padding=10)
        notebook.add(ocr_tab, text="OCR识别")
        notebook.add(qa_tab, text="QA报告")
        notebook.add(log_tab, text="运行日志")

        self._build_ocr_tab(ocr_tab)
        self._build_qa_tab(qa_tab)
        self._build_log_tab(log_tab)

        bottom = ttk.Frame(container)
        bottom.pack(fill="x", pady=(10, 0))
        self.stop_button = ttk.Button(bottom, text="停止当前任务", command=self.stop_process)
        self.stop_button.pack(side="left")
        ttk.Button(bottom, text="清空日志", command=self.clear_log).pack(side="left", padx=(8, 0))
        ttk.Button(bottom, text="打开输出目录", command=lambda: self.open_path(self.output_dir)).pack(side="right")
        self._refresh_button_states()

    def _build_ocr_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(1, weight=1)
        row = 0
        ttk.Label(parent, text="批量 OCR 识别", font=("Segoe UI", 12, "bold")).grid(row=row, column=0, columnspan=3, sticky="w")
        row += 1

        row = self._path_row(parent, row, "截图目录", self.ocr_input_var, "directory")
        row = self._path_row(parent, row, "OCR输出目录", self.ocr_output_var, "directory_save")

        ttk.Label(parent, text="识别语言").grid(row=row, column=0, sticky="w", pady=5)
        lang_box = ttk.Combobox(parent, textvariable=self.ocr_lang_var, values=["es", "ch", "en", "tr"], state="readonly", width=12)
        lang_box.grid(row=row, column=1, sticky="w", pady=5)
        ttk.Label(parent, text="ch=中文，es=西语，en=英文，tr=土耳其语。").grid(row=row, column=2, sticky="w", padx=(8, 0))
        row += 1

        ttk.Label(parent, text="CPU线程数").grid(row=row, column=0, sticky="w", pady=5)
        ttk.Entry(parent, textvariable=self.ocr_threads_var, width=12).grid(row=row, column=1, sticky="w", pady=5)
        row += 1

        checks = ttk.Frame(parent)
        checks.grid(row=row, column=0, columnspan=3, sticky="w", pady=(4, 8))
        ttk.Checkbutton(checks, text="FastDet", variable=self.ocr_fast_det_var).pack(side="left", padx=(0, 16))
        ttk.Checkbutton(checks, text="Preprocess", variable=self.ocr_preprocess_var).pack(side="left", padx=(0, 16))
        ttk.Checkbutton(checks, text="Enable MKL-DNN", variable=self.ocr_mkldnn_var).pack(side="left")
        row += 1

        help_frame = ttk.LabelFrame(parent, text="参数说明")
        help_frame.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        help_frame.columnconfigure(0, weight=1)
        help_text = (
            "CPU线程数：控制 OCR 使用的 CPU 线程数量。一般填 8-12；机器卡顿就调小。\n"
            "FastDet：使用更快的检测模型，适合大量 UI 截图，推荐开启。\n"
            "Preprocess：先做灰度/阈值预处理，遇到低对比度、小字、背景干扰时可试；正常 UI 可不开。\n"
            "Enable MKL-DNN：理论上可加速 CPU 推理，但当前环境曾出现兼容问题，除非你明确测试通过，否则建议关闭。"
        )
        ttk.Label(help_frame, text=help_text, wraplength=1080, justify="left").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        row += 1

        actions = ttk.Frame(parent)
        actions.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        self.ocr_run_button = ttk.Button(actions, text="开始OCR", command=self.run_ocr)
        self.ocr_run_button.pack(side="left")
        ttk.Button(actions, text="打开OCR输出", command=lambda: self.open_path(self.ocr_output_var.get())).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="生成时间戳输出目录", command=self.suggest_ocr_output).pack(side="left", padx=(8, 0))

    def _build_qa_tab(self, parent: ttk.Frame) -> None:
        parent.columnconfigure(1, weight=1)
        row = 0
        ttk.Label(parent, text="生成 QA 报告", font=("Segoe UI", 12, "bold")).grid(row=row, column=0, columnspan=3, sticky="w")
        row += 1

        row = self._path_row(parent, row, "西语OCR目录", self.qa_ocr_dir_var, "directory")
        row = self._path_row(parent, row, "西语截图目录", self.qa_screenshots_var, "directory")
        row = self._path_row(parent, row, "翻译表Excel", self.qa_translations_var, "file_xlsx")
        row = self._path_row(parent, row, "中文基准OCR目录", self.qa_baseline_var, "directory_optional")
        row = self._path_row(parent, row, "上次人工审核报告", self.qa_manual_review_var, "file_xlsx_optional")
        row = self._path_row(parent, row, "人工通过规则报告", self.qa_manual_pass_var, "file_xlsx_optional")
        row = self._path_row(parent, row, "QA输出Excel", self.qa_output_var, "file_xlsx_save")

        ttk.Label(parent, text="最多裁剪图数量").grid(row=row, column=0, sticky="w", pady=5)
        ttk.Entry(parent, textvariable=self.qa_max_crops_var, width=12).grid(row=row, column=1, sticky="w", pady=5)
        row += 1

        ttk.Checkbutton(parent, text="标注低风险文字框", variable=self.qa_annotate_low_var).grid(
            row=row, column=0, columnspan=3, sticky="w", pady=5
        )
        row += 1

        qa_help_frame = ttk.LabelFrame(parent, text="QA参数说明")
        qa_help_frame.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        qa_help_frame.columnconfigure(0, weight=1)
        qa_help = (
            "中文基准OCR目录：用中文版截图识别出的中文文本和坐标来辅助确认 Key，能减少西语 OCR 误匹配。\n"
            "上次人工审核报告：导入人工结论、人工指定Key等复审信息。\n"
            "人工通过规则报告：把你已确认“无需修改”的误报沉淀为自动通过规则，下次同类问题不再进入风险区。\n"
            "最多裁剪图数量：控制生成多少张问题裁剪图；数值越大，报告辅助图片越完整，但生成更慢。"
        )
        ttk.Label(qa_help_frame, text=qa_help, wraplength=1080, justify="left").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        row += 1

        actions = ttk.Frame(parent)
        actions.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        self.qa_run_button = ttk.Button(actions, text="生成QA报告", command=self.run_qa)
        self.qa_run_button.pack(side="left")
        ttk.Button(actions, text="打开QA输出", command=lambda: self.open_path(self.qa_output_var.get())).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="生成输出文件名", command=self.suggest_qa_output).pack(side="left", padx=(8, 0))

    def _build_log_tab(self, parent: ttk.Frame) -> None:
        parent.rowconfigure(0, weight=1)
        parent.columnconfigure(0, weight=1)
        frame = ttk.Frame(parent)
        frame.grid(row=0, column=0, sticky="nsew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)

        self.log_text = tk.Text(frame, wrap="word", height=24)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.log_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scrollbar.set)

    def _path_row(self, parent: ttk.Frame, row: int, label: str, variable: tk.StringVar, kind: str) -> int:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=5)
        ttk.Entry(parent, textvariable=variable).grid(row=row, column=1, sticky="ew", pady=5, padx=(8, 8))
        ttk.Button(parent, text="选择", command=lambda: self.browse_path(variable, kind)).grid(row=row, column=2, sticky="ew", pady=5)
        return row + 1

    def browse_path(self, variable: tk.StringVar, kind: str) -> None:
        current = variable.get().strip()
        initial_dir = current if current and Path(current).is_dir() else str(self.project_root)
        path = ""
        if kind.startswith("directory"):
            path = filedialog.askdirectory(title="选择文件夹", initialdir=initial_dir)
        elif kind == "file_xlsx_save":
            path = filedialog.asksaveasfilename(
                title="保存QA报告",
                initialdir=initial_dir,
                defaultextension=".xlsx",
                filetypes=[("Excel工作簿", "*.xlsx")],
            )
        elif kind == "file_xlsx" or kind == "file_xlsx_optional":
            path = filedialog.askopenfilename(
                title="选择Excel文件",
                initialdir=initial_dir,
                filetypes=[("Excel工作簿", "*.xlsx"), ("所有文件", "*.*")],
            )
        if path:
            variable.set(path)

    def suggest_ocr_output(self) -> None:
        lang = self.ocr_lang_var.get().strip() or "ocr"
        self.ocr_output_var.set(str(self.output_dir / f"ocr_{_timestamp_slug()}-{lang}"))

    def suggest_qa_output(self) -> None:
        ocr_dir = Path(self.qa_ocr_dir_var.get().strip()) if self.qa_ocr_dir_var.get().strip() else self.output_dir
        self.qa_output_var.set(str(ocr_dir / f"qa_report_{_timestamp_slug()}.xlsx"))

    def run_ocr(self) -> None:
        if self.task_running:
            return
        input_dir = self.ocr_input_var.get().strip()
        output_dir = self.ocr_output_var.get().strip()
        lang = self.ocr_lang_var.get().strip()
        threads = self.ocr_threads_var.get().strip() or "10"
        if not input_dir or not output_dir:
            messagebox.showwarning("缺少输入", "请先选择截图目录和OCR输出目录。")
            return
        command = [
            str(self.python_exe),
            str(self.project_root / "batch_ocr.py"),
            "-Input",
            input_dir,
            "-Output",
            output_dir,
            "-Lang",
            lang,
            "-CpuThreads",
            threads,
        ]
        if self.ocr_fast_det_var.get():
            command.append("-FastDet")
        if self.ocr_preprocess_var.get():
            command.append("-Preprocess")
        if self.ocr_mkldnn_var.get():
            command.append("-EnableMkldnn")
        self.start_process(command, "OCR")

    def run_qa(self) -> None:
        if self.task_running:
            return
        ocr_dir = self.qa_ocr_dir_var.get().strip()
        translations = self.qa_translations_var.get().strip()
        output = self.qa_output_var.get().strip()
        if not ocr_dir or not translations:
            messagebox.showwarning("缺少输入", "请先选择西语OCR目录和翻译表。")
            return
        if not output:
            self.suggest_qa_output()
            output = self.qa_output_var.get().strip()

        command = [
            str(self.python_exe),
            str(self.project_root / "qa_ocr_report.py"),
            "--ocr-dir",
            ocr_dir,
            "--translations",
            translations,
            "--output",
            output,
            "--max-crops",
            self.qa_max_crops_var.get().strip() or "3000",
        ]
        self._append_optional_arg(command, "--screenshots", self.qa_screenshots_var.get())
        self._append_optional_arg(command, "--baseline-ocr-dir", self.qa_baseline_var.get())
        self._append_optional_arg(command, "--manual-review", self.qa_manual_review_var.get())
        self._append_optional_arg(command, "--manual-pass-rules", self.qa_manual_pass_var.get())
        if self.qa_annotate_low_var.get():
            command.append("--annotate-low-risk")
        self.start_process(command, "QA")

    def _append_optional_arg(self, command: list[str], flag: str, value: str) -> None:
        value = value.strip()
        if value:
            command.extend([flag, value])

    def start_process(self, command: list[str], label: str) -> None:
        if not self.python_exe.exists():
            messagebox.showerror("找不到Python环境", f"找不到项目虚拟环境：\n{self.python_exe}")
            return
        label_text = "OCR识别" if label == "OCR" else "QA报告"
        self.status_var.set(f"{label_text}运行中")
        self.process_var.set(" ".join(_quote(part) for part in command))
        self.task_running = True
        self.append_log("")
        self.append_log(f"=== {label_text}开始：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ===")
        self.append_log(self.process_var.get())
        self._refresh_button_states()

        def worker() -> None:
            return_code = -1
            try:
                env = self._process_env()
                self.current_process = subprocess.Popen(
                    command,
                    cwd=str(self.project_root),
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                )
                assert self.current_process.stdout is not None
                for line in self.current_process.stdout:
                    self.log_queue.put(line.rstrip("\n"))
                return_code = self.current_process.wait()
            except Exception as exc:
                self.log_queue.put(f"ERROR: {exc}")
            finally:
                self.log_queue.put(f"=== {label_text}结束，退出码 {return_code} ===")
                self.root.after(0, lambda code=return_code, name=label: self._finish_process(name, code))

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()

    def _process_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(self.project_root)
        env["HOME"] = str(self.project_root / ".home")
        env["USERPROFILE"] = str(self.project_root / ".home")
        env["PADDLE_PDX_CACHE_HOME"] = str(self.project_root / ".paddlex-cache")
        env["PADDLE_PDX_MODEL_SOURCE"] = "bos"
        env["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
        return env

    def stop_process(self) -> None:
        if self.current_process is None:
            if self.task_running:
                self.append_log("任务正在启动，请稍等片刻后再停止。")
            return
        self.append_log("正在停止当前任务...")
        self.current_process.terminate()

    def _finish_process(self, label: str, return_code: int) -> None:
        self.current_process = None
        self.worker_thread = None
        self.task_running = False
        label_text = "OCR识别" if label == "OCR" else "QA报告"
        self.status_var.set(f"{label_text}完成" if return_code == 0 else f"{label_text}失败")
        self._refresh_button_states()
        if return_code != 0:
            messagebox.showwarning(f"{label_text}结束", f"{label_text}退出码为 {return_code}，请查看“运行日志”。")

    def _poll_log_queue(self) -> None:
        try:
            while True:
                self.append_log(self.log_queue.get_nowait())
        except queue.Empty:
            pass
        self.root.after(120, self._poll_log_queue)

    def append_log(self, text: str) -> None:
        self.log_text.insert(tk.END, text + "\n")
        self.log_text.see(tk.END)

    def clear_log(self) -> None:
        self.log_text.delete("1.0", tk.END)

    def open_path(self, path_value: str | Path) -> None:
        path = Path(str(path_value).strip())
        if not str(path).strip():
            return
        if path.is_file():
            os.startfile(str(path))  # type: ignore[attr-defined]
            return
        if path.exists():
            os.startfile(str(path))  # type: ignore[attr-defined]
            return
        parent = path.parent
        if parent.exists():
            os.startfile(str(parent))  # type: ignore[attr-defined]
        else:
            messagebox.showwarning("路径不存在", str(path))

    def _refresh_button_states(self) -> None:
        running = self.task_running
        for button in [self.ocr_run_button, self.qa_run_button]:
            button.state(["disabled"] if running else ["!disabled"])
        self.stop_button.state(["!disabled"] if running else ["disabled"])

    def _on_close(self) -> None:
        if self.task_running:
            if not messagebox.askyesno("任务运行中", "当前还有任务在运行，是否停止并关闭？"):
                return
            if self.current_process is not None:
                self.current_process.terminate()
        self.root.destroy()


def _timestamp_slug() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _quote(value: str) -> str:
    if not value or any(char.isspace() for char in value):
        return f'"{value}"'
    return value


def main() -> None:
    root = tk.Tk()
    try:
        ttk.Style(root).theme_use("vista")
    except tk.TclError:
        pass
    LangToolApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
