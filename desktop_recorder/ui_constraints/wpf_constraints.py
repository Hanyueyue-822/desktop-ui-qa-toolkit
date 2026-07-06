from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import ctypes
import csv
import json
import math
import posixpath
from pathlib import Path
import re
import shutil
import struct
import time
from typing import Any
import zipfile
import xml.etree.ElementTree as ET

from recorder.ocr_integration import get_foreground_window_bounds, save_screenshot, screenshot_path_for_action


DEFAULT_DUMP_DIR = Path("D:/data/ui_dump")
DEFAULT_CAPTURE_ACTION_TYPES = {"click", "right_click", "double_click"}
RISK_ORDER = {"overflow": 4, "high": 3, "medium": 2, "low": 1, "none": 0}
RISK_THRESHOLDS = {
    "high_remaining_px": 4.0,
    "medium_remaining_px": 12.0,
}
CONSTRAINT_FIELDNAMES = [
    "source_path",
    "source_created_at",
    "process",
    "window_title",
    "page",
    "control_id",
    "parent_id",
    "control_type",
    "key",
    "key_source",
    "current_text",
    "max_available_width",
    "current_text_width",
    "spanish_text_width",
    "x_char_width",
    "constraint_x_count",
    "current_text_x_count",
    "spanish_x_count",
    "remaining_x_count",
    "remaining_width",
    "risk_level",
    "is_clipped",
    "desired_exceeds_actual",
    "screen_x",
    "screen_y",
    "width",
    "height",
]
KEY_SUMMARY_FIELDNAMES = [
    "key",
    "risk_level",
    "occurrences",
    "page_count",
    "pages",
    "control_types",
    "min_max_available_width",
    "max_current_text_width",
    "max_spanish_text_width",
    "min_constraint_x_count",
    "max_current_text_x_count",
    "max_spanish_x_count",
    "min_remaining_x_count",
    "min_remaining_width",
    "strictest_page",
    "strictest_control_type",
    "strictest_source_path",
]


@dataclass
class WpfConstraintCaptureSession:
    run_dir: Path
    dump_dir: Path = DEFAULT_DUMP_DIR
    controller: Any | None = None
    screenshot_func: Any | None = None
    sleep_func: Any = time.sleep
    dump_wait_timeout: float = 20.0
    dump_wait_interval: float = 0.25
    after_action_delay: float = 0.45
    trigger_delay: float = 0.35
    capture_action_types: set[str] | None = None
    manifest: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.run_dir = Path(self.run_dir)
        self.dump_dir = Path(self.dump_dir)
        self.screenshots_dir = self.run_dir / "screenshots"
        self.dumps_dir = self.run_dir / "dumps"
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        self.dumps_dir.mkdir(parents=True, exist_ok=True)
        if self.capture_action_types is None:
            self.capture_action_types = set(DEFAULT_CAPTURE_ACTION_TYPES)
        self.manifest = {
            "schema_version": "1.0",
            "created_at": datetime.now().astimezone().isoformat(),
            "dump_dir": str(self.dump_dir),
            "screenshots_dir": str(self.screenshots_dir),
            "dumps_dir": str(self.dumps_dir),
            "steps": [],
        }

    def capture_after_action(self, index: int, action: dict[str, Any]) -> None:
        if action.get("type") not in self.capture_action_types:
            return

        action_type = _safe_slug(str(action.get("type", "action")))
        baseline_state = snapshot_dump_dir(self.dump_dir)
        self.sleep_func(self.after_action_delay)

        screenshot_path = save_step_screenshot(
            self.screenshots_dir,
            index,
            action,
            screenshot_func=self.screenshot_func,
        )

        trigger_wpf_dump_export(controller=self.controller)
        self.sleep_func(self.trigger_delay)
        step_entry = {
            "step_index": index,
            "action_type": action.get("type"),
            "action": dict(action),
            "screenshot_path": str(screenshot_path),
            "dump_source_path": None,
            "dump_path": None,
            "dump_error": None,
        }
        try:
            dump_path = wait_for_changed_dump(
                self.dump_dir,
                baseline_state=baseline_state,
                timeout=self.dump_wait_timeout,
                interval=self.dump_wait_interval,
                sleep_func=self.sleep_func,
            )
            copied_dump_path = self.dumps_dir / f"step_{index:03d}_{action_type}.json"
            shutil.copy2(dump_path, copied_dump_path)
            step_entry["dump_source_path"] = str(dump_path)
            step_entry["dump_path"] = str(copied_dump_path)
        except TimeoutError as exc:
            step_entry["dump_error"] = str(exc)
        self.manifest["steps"].append(step_entry)

    def finish(
        self,
        *,
        translation_csv_path: str | Path | None = None,
        translation_table_path: str | Path | None = None,
    ) -> dict[str, Path | None]:
        manifest_path = self.run_dir / "manifest.json"
        manifest_path.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        dump_paths = list(self.dumps_dir.glob("*.json"))
        if not dump_paths:
            raise TimeoutError(
                f"No WPF dumps were captured. Check that the target app is focused and exports ui_dump_*.json to {self.dump_dir} when Ctrl+Shift+F12 is pressed. Manifest: {manifest_path}"
            )
        outputs = build_ui_constraint_outputs(
            input_paths=dump_paths,
            output_dir=self.run_dir,
            translation_csv_path=translation_csv_path,
            translation_table_path=translation_table_path,
        )
        outputs["manifest"] = manifest_path
        return outputs


def trigger_wpf_dump_export(controller: Any | None = None) -> None:
    if controller is None:
        import pyautogui as controller

        controller.FAILSAFE = True
        controller.PAUSE = 0.0
    controller.hotkey("ctrl", "shift", "f12")


def save_step_screenshot(
    screenshots_dir: str | Path,
    index: int,
    action: dict[str, Any],
    *,
    screenshot_func: Any | None = None,
) -> Path:
    png_path = screenshot_path_for_action(Path(screenshots_dir), index, action)
    try:
        return save_screenshot(png_path, screenshot_func=screenshot_func)
    except RuntimeError as exc:
        if "Pillow" not in str(exc):
            raise
        bmp_path = png_path.with_suffix(".bmp")
        save_windows_screenshot_bmp(bmp_path)
        return bmp_path


def save_windows_screenshot_bmp(path: str | Path, bbox: tuple[int, int, int, int] | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if bbox is None:
        bbox = get_foreground_window_bounds()
    if bbox is None:
        user32 = ctypes.windll.user32
        bbox = (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))

    left, top, right, bottom = [int(value) for value in bbox]
    width = max(1, right - left)
    height = max(1, bottom - top)
    row_stride = ((width * 3 + 3) // 4) * 4
    image_size = row_stride * height

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    screen_dc = user32.GetDC(0)
    memory_dc = gdi32.CreateCompatibleDC(screen_dc)
    bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
    previous = gdi32.SelectObject(memory_dc, bitmap)

    try:
        if not gdi32.BitBlt(memory_dc, 0, 0, width, height, screen_dc, left, top, 0x00CC0020):
            raise RuntimeError("Windows screenshot capture failed.")

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", ctypes.c_uint32),
                ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32),
            ]

        header = BITMAPINFOHEADER(
            40,
            width,
            height,
            1,
            24,
            0,
            image_size,
            0,
            0,
            0,
            0,
        )
        buffer = ctypes.create_string_buffer(image_size)
        lines = gdi32.GetDIBits(screen_dc, bitmap, 0, height, buffer, ctypes.byref(header), 0)
        if lines != height:
            raise RuntimeError("Windows screenshot bitmap extraction failed.")

        file_header = struct.pack("<2sIHHI", b"BM", 14 + 40 + image_size, 0, 0, 14 + 40)
        with path.open("wb") as handle:
            handle.write(file_header)
            handle.write(bytes(header))
            handle.write(buffer.raw)
    finally:
        gdi32.SelectObject(memory_dc, previous)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(0, screen_dc)

    return path


def latest_dump_file(dump_dir: str | Path) -> Path | None:
    dump_dir = Path(dump_dir)
    candidates = [path for path in dump_dir.glob("ui_dump_*.json") if path.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime_ns)


def snapshot_dump_dir(dump_dir: str | Path) -> dict[str, int]:
    dump_dir = Path(dump_dir)
    return {
        str(path.resolve()): path.stat().st_mtime_ns
        for path in dump_dir.glob("ui_dump_*.json")
        if path.is_file()
    }


def wait_for_changed_dump(
    dump_dir: str | Path,
    *,
    baseline_state: dict[str, int] | None = None,
    timeout: float = 20.0,
    interval: float = 0.25,
    sleep_func: Any = time.sleep,
) -> Path:
    baseline_state = baseline_state or {}
    deadline = time.monotonic() + timeout
    while time.monotonic() <= deadline:
        changed = []
        for path in Path(dump_dir).glob("ui_dump_*.json"):
            if not path.is_file():
                continue
            resolved = str(path.resolve())
            mtime = path.stat().st_mtime_ns
            if resolved not in baseline_state or mtime > baseline_state[resolved]:
                changed.append(path)
        if changed:
            candidate = max(changed, key=lambda path: path.stat().st_mtime_ns)
            if _is_file_stable(candidate, sleep_func=sleep_func, interval=min(interval, 0.1)):
                return candidate
        sleep_func(interval)
    raise TimeoutError(f"No new or changed WPF UI dump appeared in {dump_dir} within {timeout}s")


def wait_for_new_dump(
    dump_dir: str | Path,
    *,
    baseline_path: str | Path | None = None,
    timeout: float = 8.0,
    interval: float = 0.25,
    sleep_func: Any = time.sleep,
) -> Path:
    baseline_path = Path(baseline_path) if baseline_path is not None else None
    baseline_mtime = baseline_path.stat().st_mtime_ns if baseline_path and baseline_path.exists() else -1
    deadline = time.monotonic() + timeout
    while time.monotonic() <= deadline:
        candidate = latest_dump_file(dump_dir)
        if candidate and candidate.stat().st_mtime_ns > baseline_mtime:
            if _is_file_stable(candidate, sleep_func=sleep_func, interval=min(interval, 0.1)):
                return candidate
        sleep_func(interval)
    raise TimeoutError(f"No new WPF UI dump appeared in {dump_dir} within {timeout}s")


def collect_constraint_records_from_files(paths: list[str | Path]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(Path(item) for item in paths):
        dump = json.loads(path.read_text(encoding="utf-8-sig"))
        records.extend(collect_constraint_records_from_dump(dump, source_path=path))
    return records


def collect_constraint_records_from_dump(
    dump: dict[str, Any],
    *,
    source_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    records = []
    for control in dump.get("controls") or []:
        key, key_source = extract_control_key(control)
        if not key:
            continue

        text = _control_text(control)
        width_constraint = compute_width_constraint(control)
        x_counts = compute_x_counts(control, width_constraint)
        bounds = _bounds(control)
        records.append(
            {
                "source_path": str(source_path) if source_path is not None else "",
                "source_created_at": dump.get("created_at") or "",
                "process": dump.get("process") or "",
                "window_title": dump.get("window_title") or "",
                "page": control.get("view_name") or dump.get("view_name") or "",
                "control_id": control.get("id"),
                "parent_id": control.get("parent_id"),
                "control_type": control.get("control_type") or "",
                "key": key,
                "key_source": key_source,
                "current_text": text,
                "max_available_width": width_constraint["max_available_width"],
                "current_text_width": width_constraint["current_text_width"],
                "spanish_text_width": x_counts["spanish_text_width"],
                "x_char_width": x_counts["x_char_width"],
                "constraint_x_count": x_counts["constraint_x_count"],
                "current_text_x_count": x_counts["current_text_x_count"],
                "spanish_x_count": x_counts["spanish_x_count"],
                "remaining_x_count": x_counts["remaining_x_count"],
                "remaining_width": width_constraint["remaining_width"],
                "risk_level": width_constraint["risk_level"],
                "is_clipped": bool(control.get("is_clipped")),
                "desired_exceeds_actual": bool(control.get("desired_exceeds_actual")),
                "screen_x": bounds.get("screen_x"),
                "screen_y": bounds.get("screen_y"),
                "width": bounds.get("width"),
                "height": bounds.get("height"),
            }
        )
    return records


def extract_control_key(control: dict[str, Any]) -> tuple[str, str]:
    for field_name in ("resource_key_hint", "binding_path", "automation_id", "automation_name", "name"):
        value = _clean_text(control.get(field_name))
        if _looks_like_key(value):
            return value, field_name
    return "", ""


def compute_width_constraint(control: dict[str, Any]) -> dict[str, float | str | None]:
    bounds = _bounds(control)
    max_available_width = _first_number(
        control.get("max_available_width"),
        control.get("text_available_width"),
        control.get("actual_text_available_width"),
        control.get("layout_constraint_width"),
        bounds.get("width"),
        control.get("actual_width"),
        control.get("render_width"),
        control.get("desired_width"),
    )
    current_text_width = _first_number(control.get("text_render_width"), control.get("render_width"))
    remaining_width = None
    if max_available_width is not None and current_text_width is not None:
        remaining_width = max_available_width - current_text_width
    risk_level = risk_level_for_widths(
        max_available_width=max_available_width,
        current_text_width=current_text_width,
        is_clipped=bool(control.get("is_clipped")),
        desired_exceeds_actual=bool(control.get("desired_exceeds_actual")),
    )
    return {
        "max_available_width": max_available_width,
        "current_text_width": current_text_width,
        "remaining_width": remaining_width,
        "risk_level": risk_level,
    }


def compute_x_counts(
    control: dict[str, Any],
    width_constraint: dict[str, float | str | None],
) -> dict[str, float | None]:
    max_available_width = _first_number(width_constraint.get("max_available_width"))
    current_text_width = _first_number(width_constraint.get("current_text_width"))
    spanish_text_width = _first_number(control.get("spanish_text_width"))
    x_char_width = _first_number(control.get("x_char_width"))

    constraint_x_exact = _divide(max_available_width, x_char_width)
    current_text_x_exact = _divide(current_text_width, x_char_width)
    spanish_x_exact = _divide(spanish_text_width, x_char_width)

    constraint_x_count = _first_number(control.get("constraint_x_count"))
    if constraint_x_count is None and constraint_x_exact is not None:
        constraint_x_count = float(int(constraint_x_exact // 1))

    current_text_x_count = _first_number(control.get("current_text_x_count"))
    if current_text_x_count is None and current_text_x_exact is not None:
        current_text_x_count = float(_ceil(current_text_x_exact))

    spanish_x_count = _first_number(control.get("spanish_x_count"))
    if spanish_x_count is None and spanish_x_exact is not None:
        spanish_x_count = float(_ceil(spanish_x_exact))

    remaining_x_count = _first_number(control.get("remaining_x_count"))
    if remaining_x_count is None:
        remaining_x_exact = _divide(
            max_available_width - spanish_text_width
            if max_available_width is not None and spanish_text_width is not None
            else None,
            x_char_width,
        )
        if remaining_x_exact is not None:
            remaining_x_count = float(_floor_toward_risk(remaining_x_exact))

    return {
        "spanish_text_width": spanish_text_width,
        "x_char_width": x_char_width,
        "constraint_x_count": constraint_x_count,
        "current_text_x_count": current_text_x_count,
        "spanish_x_count": spanish_x_count,
        "remaining_x_count": remaining_x_count,
    }


def risk_level_for_widths(
    *,
    max_available_width: float | None,
    current_text_width: float | None,
    is_clipped: bool = False,
    desired_exceeds_actual: bool = False,
) -> str:
    if max_available_width is None or current_text_width is None:
        return "medium" if is_clipped or desired_exceeds_actual else "none"

    remaining_width = max_available_width - current_text_width
    if remaining_width < 0:
        return "overflow"
    if remaining_width <= RISK_THRESHOLDS["high_remaining_px"] or (
        is_clipped and remaining_width <= RISK_THRESHOLDS["medium_remaining_px"]
    ):
        return "high"
    if remaining_width <= RISK_THRESHOLDS["medium_remaining_px"] or desired_exceeds_actual:
        return "medium"
    return "low"


def summarize_key_constraints(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        key = _clean_text(record.get("key"))
        if key:
            grouped.setdefault(key, []).append(record)

    summaries = []
    for key, key_records in grouped.items():
        strictest = max(
            key_records,
            key=lambda item: (
                RISK_ORDER.get(item.get("risk_level"), 0),
                -_none_last_number(item.get("remaining_width")),
            ),
        )
        summaries.append(
            {
                "key": key,
                "risk_level": strictest.get("risk_level"),
                "occurrences": len(key_records),
                "page_count": len({_clean_text(item.get("page")) for item in key_records if _clean_text(item.get("page"))}),
                "pages": " | ".join(sorted({_clean_text(item.get("page")) for item in key_records if _clean_text(item.get("page"))})),
                "control_types": " | ".join(
                    sorted({_clean_text(item.get("control_type")) for item in key_records if _clean_text(item.get("control_type"))})
                ),
                "min_max_available_width": _min_value(item.get("max_available_width") for item in key_records),
                "max_current_text_width": _max_value(item.get("current_text_width") for item in key_records),
                "max_spanish_text_width": _max_value(item.get("spanish_text_width") for item in key_records),
                "min_constraint_x_count": _min_value(item.get("constraint_x_count") for item in key_records),
                "max_current_text_x_count": _max_value(item.get("current_text_x_count") for item in key_records),
                "max_spanish_x_count": _max_value(item.get("spanish_x_count") for item in key_records),
                "min_remaining_x_count": _min_value(item.get("remaining_x_count") for item in key_records),
                "min_remaining_width": _min_value(item.get("remaining_width") for item in key_records),
                "strictest_page": strictest.get("page"),
                "strictest_control_type": strictest.get("control_type"),
                "strictest_source_path": strictest.get("source_path"),
            }
        )
    summaries.sort(key=lambda item: (RISK_ORDER.get(item["risk_level"], 0) * -1, item["key"]))
    return summaries


def merge_translation_constraints(
    translation_rows: list[dict[str, Any]],
    key_summaries: list[dict[str, Any]],
    *,
    key_column: str = "TextOrKey",
) -> list[dict[str, Any]]:
    summary_by_key = {item["key"]: item for item in key_summaries}
    merged = []
    for row in translation_rows:
        candidates = split_translation_keys(row.get(key_column, ""))
        matched_candidates = [candidate for candidate in candidates if candidate in summary_by_key]
        output_candidates = matched_candidates or candidates or [""]
        for candidate in output_candidates:
            summary = summary_by_key.get(candidate)
            merged_row = dict(row)
            merged_row.update(
                {
                    "ConstraintKey": candidate,
                    "ConstraintMatched": bool(summary),
                    "ConstraintRisk": summary.get("risk_level") if summary else "",
                    "ConstraintOccurrences": summary.get("occurrences") if summary else "",
                    "ConstraintPages": summary.get("pages") if summary else "",
                    "ConstraintControlTypes": summary.get("control_types") if summary else "",
                    "ConstraintMinAvailableWidth": summary.get("min_max_available_width") if summary else "",
                    "ConstraintMaxCurrentTextWidth": summary.get("max_current_text_width") if summary else "",
                    "ConstraintMaxSpanishTextWidth": summary.get("max_spanish_text_width") if summary else "",
                    "ConstraintMinXCount": summary.get("min_constraint_x_count") if summary else "",
                    "ConstraintMaxCurrentTextXCount": summary.get("max_current_text_x_count") if summary else "",
                    "ConstraintMaxSpanishXCount": summary.get("max_spanish_x_count") if summary else "",
                    "ConstraintMinRemainingXCount": summary.get("min_remaining_x_count") if summary else "",
                    "ConstraintMinRemainingWidth": summary.get("min_remaining_width") if summary else "",
                    "ConstraintStrictestPage": summary.get("strictest_page") if summary else "",
                    "ConstraintStrictestSourcePath": summary.get("strictest_source_path") if summary else "",
                }
            )
            merged.append(merged_row)
    return merged


def split_translation_keys(value: Any) -> list[str]:
    text = _clean_text(value)
    if not text:
        return []
    return [part.strip() for part in re.split(r"\s*\|\s*", text) if part.strip()]


def build_ui_constraint_outputs(
    *,
    input_paths: list[str | Path],
    output_dir: str | Path,
    translation_csv_path: str | Path | None = None,
    translation_table_path: str | Path | None = None,
) -> dict[str, Path | None]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    translation_path = translation_table_path or translation_csv_path

    records = collect_constraint_records_from_files(input_paths)
    key_summary = summarize_key_constraints(records)
    constraints_json_path = output_dir / "constraints.json"
    constraints_csv_path = output_dir / "constraints.csv"
    key_summary_csv_path = output_dir / "key_summary.csv"
    review_csv_path = output_dir / "translation_constraints_review.csv" if translation_path else None

    constraints_json_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "generated_at": datetime.now().astimezone().isoformat(),
                "input_paths": [str(Path(path)) for path in input_paths],
                "translation_table_path": str(translation_path) if translation_path else None,
                "constraints": records,
                "key_summary": key_summary,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    _write_csv(constraints_csv_path, records, CONSTRAINT_FIELDNAMES)
    _write_csv(key_summary_csv_path, key_summary, KEY_SUMMARY_FIELDNAMES)

    if translation_path:
        translation_rows, translation_fieldnames = _read_table_rows(translation_path)
        merged_rows = merge_translation_constraints(translation_rows, key_summary)
        review_fieldnames = translation_fieldnames + [
            field
            for field in [
                "ConstraintKey",
                "ConstraintMatched",
                "ConstraintRisk",
                "ConstraintOccurrences",
                "ConstraintPages",
                "ConstraintControlTypes",
                "ConstraintMinAvailableWidth",
                "ConstraintMaxCurrentTextWidth",
                "ConstraintMaxSpanishTextWidth",
                "ConstraintMinXCount",
                "ConstraintMaxCurrentTextXCount",
                "ConstraintMaxSpanishXCount",
                "ConstraintMinRemainingXCount",
                "ConstraintMinRemainingWidth",
                "ConstraintStrictestPage",
                "ConstraintStrictestSourcePath",
            ]
            if field not in translation_fieldnames
        ]
        _write_csv(review_csv_path, merged_rows, review_fieldnames)

    return {
        "constraints_json": constraints_json_path,
        "constraints_csv": constraints_csv_path,
        "key_summary_csv": key_summary_csv_path,
        "translation_review_csv": review_csv_path,
    }


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _read_csv_rows(path: str | Path) -> tuple[list[dict[str, Any]], list[str]]:
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader), list(reader.fieldnames or [])


def _read_table_rows(path: str | Path) -> tuple[list[dict[str, Any]], list[str]]:
    table_path = Path(path)
    suffix = table_path.suffix.lower()
    if suffix == ".xlsx":
        return _read_xlsx_first_sheet(table_path)
    if suffix == ".tsv":
        with table_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            return list(reader), list(reader.fieldnames or [])
    if suffix == ".csv":
        return _read_csv_rows(table_path)
    if suffix == ".xls":
        raise ValueError("Legacy .xls is not supported yet. Please save the workbook as .xlsx.")
    raise ValueError(f"Unsupported translation table format: {table_path.suffix}")


def _read_xlsx_first_sheet(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    with zipfile.ZipFile(path) as workbook:
        shared_strings = _read_xlsx_shared_strings(workbook)
        sheet_path = _first_xlsx_sheet_path(workbook)
        root = ET.fromstring(workbook.read(sheet_path))

    rows = []
    for row in root.findall(".//{*}sheetData/{*}row"):
        values: dict[int, str] = {}
        for cell in row.findall("{*}c"):
            ref = cell.attrib.get("r", "")
            column_index = _xlsx_column_index(ref)
            if column_index is None:
                continue
            values[column_index] = _xlsx_cell_value(cell, shared_strings)
        if values:
            max_column = max(values)
            rows.append([values.get(index, "") for index in range(1, max_column + 1)])

    if not rows:
        return [], []

    header_index = next((index for index, row in enumerate(rows) if any(_clean_text(value) for value in row)), 0)
    fieldnames = [_clean_text(value) for value in rows[header_index]]
    data_rows = []
    for row in rows[header_index + 1 :]:
        if not any(_clean_text(value) for value in row):
            continue
        data_rows.append(
            {
                fieldnames[index]: row[index] if index < len(row) else ""
                for index in range(len(fieldnames))
                if fieldnames[index]
            }
        )
    return data_rows, [field for field in fieldnames if field]


def _read_xlsx_shared_strings(workbook: zipfile.ZipFile) -> list[str]:
    try:
        root = ET.fromstring(workbook.read("xl/sharedStrings.xml"))
    except KeyError:
        return []
    strings = []
    for item in root.findall("{*}si"):
        parts = [text_node.text or "" for text_node in item.findall(".//{*}t")]
        strings.append("".join(parts))
    return strings


def _first_xlsx_sheet_path(workbook: zipfile.ZipFile) -> str:
    try:
        workbook_root = ET.fromstring(workbook.read("xl/workbook.xml"))
        rels_root = ET.fromstring(workbook.read("xl/_rels/workbook.xml.rels"))
        first_sheet = workbook_root.find(".//{*}sheet")
        if first_sheet is not None:
            rel_id = first_sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
            for relationship in rels_root.findall("{*}Relationship"):
                if relationship.attrib.get("Id") == rel_id:
                    target = relationship.attrib.get("Target", "worksheets/sheet1.xml")
                    return _xlsx_relationship_target_path("xl/workbook.xml", target)
    except KeyError:
        pass
    return "xl/worksheets/sheet1.xml"


def _xlsx_relationship_target_path(source_path: str, target: str) -> str:
    if "://" in target:
        raise ValueError(f"External worksheet relationships are not supported: {target}")

    target = target.replace("\\", "/")
    if target.startswith("/"):
        return target.lstrip("/")
    if target.startswith("xl/"):
        return target
    return posixpath.normpath(posixpath.join(posixpath.dirname(source_path), target))


def _xlsx_cell_value(cell: ET.Element, shared_strings: list[str]) -> str:
    cell_type = cell.attrib.get("t")
    if cell_type == "inlineStr":
        return "".join(text_node.text or "" for text_node in cell.findall(".//{*}t"))
    value_node = cell.find("{*}v")
    raw_value = value_node.text if value_node is not None else ""
    if cell_type == "s":
        try:
            return shared_strings[int(raw_value)]
        except (ValueError, IndexError):
            return raw_value
    return raw_value


def _xlsx_column_index(ref: str) -> int | None:
    match = re.match(r"([A-Z]+)", ref.upper())
    if not match:
        return None
    index = 0
    for char in match.group(1):
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index


def _is_file_stable(path: Path, *, sleep_func: Any, interval: float) -> bool:
    first_size = path.stat().st_size
    sleep_func(interval)
    return path.exists() and path.stat().st_size == first_size


def _control_text(control: dict[str, Any]) -> str:
    for field_name in ("text", "content", "automation_name", "name"):
        value = _clean_text(control.get(field_name))
        if value:
            return value
    return ""


def _looks_like_key(value: str) -> bool:
    if not value:
        return False
    if " " in value:
        return False
    if len(value) > 120:
        return False
    return bool(re.search(r"[A-Za-z_]", value))


def _bounds(control: dict[str, Any]) -> dict[str, float | None]:
    raw_bounds = control.get("bounds") or {}
    return {
        "screen_x": _number(raw_bounds.get("screen_x")),
        "screen_y": _number(raw_bounds.get("screen_y")),
        "width": _number(raw_bounds.get("width")),
        "height": _number(raw_bounds.get("height")),
    }


def _first_number(*values: Any) -> float | None:
    for value in values:
        number = _number(value)
        if number is not None:
            return number
    return None


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _divide(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return numerator / denominator


def _ceil(value: float) -> int:
    return int(math.ceil(value))


def _floor_toward_risk(value: float) -> int:
    if abs(value) < 0.05:
        return 0
    if value > 0:
        return int(math.floor(value))
    return int(math.ceil(value))


def _min_value(values: Any) -> float | None:
    numbers = [_number(value) for value in values]
    numbers = [value for value in numbers if value is not None]
    return min(numbers) if numbers else None


def _max_value(values: Any) -> float | None:
    numbers = [_number(value) for value in values]
    numbers = [value for value in numbers if value is not None]
    return max(numbers) if numbers else None


def _none_last_number(value: Any) -> float:
    number = _number(value)
    return number if number is not None else 10**9


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _safe_slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_") or "action"
