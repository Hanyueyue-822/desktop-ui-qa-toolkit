from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import ctypes
import ctypes.wintypes
import os
from pathlib import Path
import re
import subprocess


DEFAULT_LANGTOOL_ROOT = Path(__file__).resolve().parents[2] / "langtool"
DWMWA_EXTENDED_FRAME_BOUNDS = 9


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


@dataclass(frozen=True)
class OcrRunPaths:
    run_dir: Path
    screenshots_dir: Path
    output_dir: Path


@dataclass(frozen=True)
class OcrResult:
    returncode: int
    stdout: str
    stderr: str
    command: list[str]
    output_dir: Path
    summary_csv_path: Path
    details_csv_path: Path
    excel_path: Path

    @property
    def succeeded(self) -> bool:
        return self.returncode == 0


@dataclass(frozen=True)
class QaResult:
    returncode: int
    stdout: str
    stderr: str
    command: list[str]
    output_path: Path

    @property
    def succeeded(self) -> bool:
        return self.returncode == 0


def create_ocr_run_paths(base_dir: Path, run_name: str | None = None) -> OcrRunPaths:
    slug = run_name or datetime.now().strftime("ocr_%Y%m%d_%H%M%S")
    run_dir = base_dir / slug
    screenshots_dir = run_dir / "screenshots"
    output_dir = run_dir / "langtool_output"
    screenshots_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    return OcrRunPaths(run_dir=run_dir, screenshots_dir=screenshots_dir, output_dir=output_dir)


def screenshot_path_for_action(screenshots_dir: Path, index: int, action: dict) -> Path:
    action_type = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(action.get("type", "action"))).strip("_")
    return screenshots_dir / f"step_{index:03d}_{action_type}.png"


def save_screenshot(path: Path, screenshot_func=None) -> Path:
    if screenshot_func is None:
        screenshot_func = _default_screenshot

    image = screenshot_func()
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return path


def _default_screenshot():
    try:
        from PIL import ImageGrab
    except ImportError as exc:
        raise RuntimeError(
            "Screenshot capture needs Pillow. Install it with: python -m pip install Pillow"
        ) from exc

    bbox = get_foreground_window_bounds()
    try:
        return ImageGrab.grab(bbox=bbox, all_screens=True)
    except TypeError:
        return ImageGrab.grab(bbox=bbox)


def get_foreground_window_bounds(min_width: int = 120, min_height: int = 80) -> tuple[int, int, int, int] | None:
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None

        rect = RECT()
        try:
            dwmapi = ctypes.windll.dwmapi
            result = dwmapi.DwmGetWindowAttribute(
                ctypes.wintypes.HWND(hwnd),
                ctypes.c_uint(DWMWA_EXTENDED_FRAME_BOUNDS),
                ctypes.byref(rect),
                ctypes.sizeof(rect),
            )
            if result != 0:
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
        except Exception:
            user32.GetWindowRect(hwnd, ctypes.byref(rect))

        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width < min_width or height < min_height:
            return None
        return (rect.left, rect.top, rect.right, rect.bottom)
    except Exception:
        return None


def build_langtool_command(
    *,
    langtool_root: Path,
    input_dir: Path,
    output_dir: Path,
    language: str = "es",
    preprocess: bool = False,
    fast_detection: bool = False,
    enable_mkldnn: bool = False,
    cpu_threads: int | None = None,
) -> list[str]:
    python_exe = langtool_root / ".venv" / "Scripts" / "python.exe"
    script_path = langtool_root / "batch_ocr.py"
    command = [
        str(python_exe),
        str(script_path),
        "-Input",
        str(input_dir),
        "-Output",
        str(output_dir),
        "-Lang",
        language,
    ]
    if cpu_threads is not None:
        command.extend(["-CpuThreads", str(cpu_threads)])
    if fast_detection:
        command.append("-FastDet")
    if preprocess:
        command.append("-Preprocess")
    if enable_mkldnn:
        command.append("-EnableMkldnn")
    return command


def build_incremental_ocr_command(
    *,
    langtool_root: Path,
    input_dir: Path,
    output_dir: Path,
    language: str = "es",
    preprocess: bool = False,
    checkpoint_every: int = 5,
) -> list[str]:
    python_exe = langtool_root / ".venv" / "Scripts" / "python.exe"
    script_path = Path(__file__).resolve().parent / "incremental_ocr.py"
    command = [
        str(python_exe),
        str(script_path),
        "--langtool-root",
        str(langtool_root),
        "--input",
        str(input_dir),
        "--output",
        str(output_dir),
        "--lang",
        language,
        "--checkpoint-every",
        str(checkpoint_every),
    ]
    if preprocess:
        command.append("--preprocess")
    return command


def run_langtool_ocr(
    *,
    langtool_root: Path,
    input_dir: Path,
    output_dir: Path,
    language: str = "es",
    preprocess: bool = False,
    fast_detection: bool = False,
    enable_mkldnn: bool = False,
    cpu_threads: int | None = None,
    runner=None,
) -> OcrResult:
    langtool_root = Path(langtool_root)
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    python_exe = langtool_root / ".venv" / "Scripts" / "python.exe"
    script_path = langtool_root / "batch_ocr.py"

    if not python_exe.exists():
        raise FileNotFoundError(f"LangTool Python runtime not found: {python_exe}")
    if not script_path.exists():
        raise FileNotFoundError(f"LangTool OCR script not found: {script_path}")
    if not input_dir.exists():
        raise FileNotFoundError(f"Screenshot folder not found: {input_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    command = build_langtool_command(
        langtool_root=langtool_root,
        input_dir=input_dir,
        output_dir=output_dir,
        language=language,
        preprocess=preprocess,
        fast_detection=fast_detection,
        enable_mkldnn=enable_mkldnn,
        cpu_threads=cpu_threads,
    )
    env = build_langtool_env(langtool_root=langtool_root, work_dir=output_dir)
    run = runner or subprocess.run
    completed = run(command, cwd=str(langtool_root), capture_output=True, text=True, env=env)
    return OcrResult(
        returncode=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
        command=command,
        output_dir=output_dir,
        summary_csv_path=output_dir / "summary.csv",
        details_csv_path=output_dir / "details.csv",
        excel_path=output_dir / "ocr_results.xlsx",
    )


def run_incremental_langtool_ocr(
    *,
    langtool_root: Path,
    input_dir: Path,
    output_dir: Path,
    language: str = "es",
    preprocess: bool = False,
    checkpoint_every: int = 5,
    runner=None,
) -> OcrResult:
    langtool_root = Path(langtool_root)
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    python_exe = langtool_root / ".venv" / "Scripts" / "python.exe"

    if not python_exe.exists():
        raise FileNotFoundError(f"LangTool Python runtime not found: {python_exe}")
    if not input_dir.exists():
        raise FileNotFoundError(f"Screenshot folder not found: {input_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    command = build_incremental_ocr_command(
        langtool_root=langtool_root,
        input_dir=input_dir,
        output_dir=output_dir,
        language=language,
        preprocess=preprocess,
        checkpoint_every=checkpoint_every,
    )
    env = build_langtool_env(langtool_root=langtool_root, work_dir=output_dir)
    env["PYTHONPATH"] = str(langtool_root)
    run = runner or subprocess.run
    completed = run(command, cwd=str(langtool_root), capture_output=True, text=True, env=env)
    return OcrResult(
        returncode=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
        command=command,
        output_dir=output_dir,
        summary_csv_path=output_dir / "summary.csv",
        details_csv_path=output_dir / "details.csv",
        excel_path=output_dir / "ocr_results.xlsx",
    )


def build_langtool_qa_command(
    *,
    langtool_root: Path,
    ocr_dir: Path,
    translations_path: Path,
    output_path: Path,
    target_language: str = "es",
    target_column: str | None = None,
    screenshots_dir: Path | None = None,
    baseline_ocr_dir: Path | None = None,
    manual_review_path: Path | None = None,
    manual_pass_rules_path: Path | None = None,
    max_crops: int | None = None,
    annotate_low_risk: bool = False,
) -> list[str]:
    python_exe = langtool_root / ".venv" / "Scripts" / "python.exe"
    script_path = langtool_root / "qa_ocr_report.py"
    command = [
        str(python_exe),
        str(script_path),
        "--ocr-dir",
        str(ocr_dir),
        "--translations",
        str(translations_path),
        "--output",
        str(output_path),
        "--target-lang",
        target_language,
    ]
    if target_column:
        command.extend(["--target-column", target_column])
    _append_optional_path(command, "--screenshots", screenshots_dir)
    _append_optional_path(command, "--baseline-ocr-dir", baseline_ocr_dir)
    _append_optional_path(command, "--manual-review", manual_review_path)
    _append_optional_path(command, "--manual-pass-rules", manual_pass_rules_path)
    if max_crops is not None:
        command.extend(["--max-crops", str(max_crops)])
    if annotate_low_risk:
        command.append("--annotate-low-risk")
    return command


def run_langtool_qa(
    *,
    langtool_root: Path,
    ocr_dir: Path,
    translations_path: Path,
    output_path: Path,
    target_language: str = "es",
    target_column: str | None = None,
    screenshots_dir: Path | None = None,
    baseline_ocr_dir: Path | None = None,
    manual_review_path: Path | None = None,
    manual_pass_rules_path: Path | None = None,
    max_crops: int | None = None,
    annotate_low_risk: bool = False,
    runner=None,
) -> QaResult:
    langtool_root = Path(langtool_root)
    ocr_dir = Path(ocr_dir)
    translations_path = Path(translations_path)
    output_path = Path(output_path)
    python_exe = langtool_root / ".venv" / "Scripts" / "python.exe"
    script_path = langtool_root / "qa_ocr_report.py"

    if not python_exe.exists():
        raise FileNotFoundError(f"LangTool Python runtime not found: {python_exe}")
    if not script_path.exists():
        raise FileNotFoundError(f"LangTool QA script not found: {script_path}")
    if not ocr_dir.exists():
        raise FileNotFoundError(f"OCR output folder not found: {ocr_dir}")
    if not translations_path.exists():
        raise FileNotFoundError(f"Translation table not found: {translations_path}")
    _validate_optional_folder(screenshots_dir, "Screenshot folder")
    _validate_optional_folder(baseline_ocr_dir, "Baseline OCR folder")
    _validate_optional_file(manual_review_path, "Manual review workbook")
    _validate_optional_file(manual_pass_rules_path, "Manual pass rules workbook")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = build_langtool_qa_command(
        langtool_root=langtool_root,
        ocr_dir=ocr_dir,
        translations_path=translations_path,
        output_path=output_path,
        target_language=target_language,
        target_column=target_column,
        screenshots_dir=screenshots_dir,
        baseline_ocr_dir=baseline_ocr_dir,
        manual_review_path=manual_review_path,
        manual_pass_rules_path=manual_pass_rules_path,
        max_crops=max_crops,
        annotate_low_risk=annotate_low_risk,
    )
    env = build_langtool_env(langtool_root=langtool_root, work_dir=output_path.parent)
    run = runner or subprocess.run
    completed = run(command, cwd=str(langtool_root), capture_output=True, text=True, env=env)
    return QaResult(
        returncode=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
        command=command,
        output_path=output_path,
    )


def build_langtool_env(*, langtool_root: Path, work_dir: Path) -> dict[str, str]:
    env = os.environ.copy()
    langtool_root = Path(langtool_root)
    paddle_home = langtool_root / ".home"
    paddlex_cache = langtool_root / ".paddlex-cache"
    paddle_home.mkdir(parents=True, exist_ok=True)
    paddlex_cache.mkdir(parents=True, exist_ok=True)
    env["HOME"] = str(paddle_home)
    env["USERPROFILE"] = str(paddle_home)
    env["PADDLE_PDX_CACHE_HOME"] = str(paddlex_cache)
    env["PADDLE_PDX_MODEL_SOURCE"] = "bos"
    env["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    env["PYTHONPATH"] = str(langtool_root)
    return env


def _append_optional_path(command: list[str], flag: str, path: Path | None) -> None:
    if path:
        command.extend([flag, str(path)])


def _validate_optional_folder(path: Path | None, label: str) -> None:
    if path and not Path(path).exists():
        raise FileNotFoundError(f"{label} not found: {path}")


def _validate_optional_file(path: Path | None, label: str) -> None:
    if path and not Path(path).exists():
        raise FileNotFoundError(f"{label} not found: {path}")
