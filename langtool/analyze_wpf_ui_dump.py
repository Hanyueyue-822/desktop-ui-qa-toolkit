from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


DEFAULT_DUMP_DIR = Path(r"D:\data\ui_dump")
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "outputs"

TEXT_CONTROL_TYPES = {"TextBlock", "Label"}
TARGET_CONTROL_TYPES = {"TextBox", "ComboBox", "DatePicker", "Button", "PasswordBox"}
KEY_CANDIDATE_FIELDS = (
    "resource_key_hint",
    "binding_path",
    "automation_id",
    "automation_name",
    "name",
)

TRUNCATION_TOLERANCE = 2.0
MIN_SPACING = 8.0


def load_dump(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as file:
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError(f"Dump root must be a JSON object: {path}")
    return data


def _float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _bool_or_false(value: Any) -> bool:
    return value is True


def _string_or_empty(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _control_text(control: dict[str, Any]) -> str:
    text = _string_or_empty(control.get("text"))
    if text:
        return text
    return _string_or_empty(control.get("content"))


def get_control_key(control: dict[str, Any]) -> tuple[str | None, str | None]:
    for field_name in KEY_CANDIDATE_FIELDS:
        value = _string_or_empty(control.get(field_name))
        if value:
            return value, field_name
    return None, None


def normalize_control(control: dict[str, Any]) -> dict[str, Any]:
    bounds = control.get("bounds") if isinstance(control.get("bounds"), dict) else {}
    key, key_source = get_control_key(control)
    normalized = dict(control)
    normalized["id"] = control.get("id")
    normalized["control_type"] = _string_or_empty(control.get("control_type"))
    normalized["key"] = key
    normalized["key_source"] = key_source
    normalized["text_value"] = _control_text(control)
    normalized["is_visible"] = _bool_or_false(control.get("is_visible"))
    normalized["left"] = _float_or_none(bounds.get("screen_x"))
    normalized["top"] = _float_or_none(bounds.get("screen_y"))
    normalized["width"] = _float_or_none(bounds.get("width"))
    normalized["height"] = _float_or_none(bounds.get("height"))
    normalized["actual_width"] = _float_or_none(control.get("actual_width"))
    normalized["actual_height"] = _float_or_none(control.get("actual_height"))
    normalized["desired_width"] = _float_or_none(control.get("desired_width"))
    normalized["desired_height"] = _float_or_none(control.get("desired_height"))
    normalized["text_render_width"] = _float_or_none(control.get("text_render_width"))
    normalized["bounds"] = {
        "screen_x": normalized["left"],
        "screen_y": normalized["top"],
        "width": normalized["width"],
        "height": normalized["height"],
    }
    return normalized


def is_text_control(control: dict[str, Any]) -> bool:
    return control.get("control_type") in TEXT_CONTROL_TYPES


def is_target_control(control: dict[str, Any]) -> bool:
    return control.get("control_type") in TARGET_CONTROL_TYPES


def has_bounds(control: dict[str, Any]) -> bool:
    return (
        control.get("left") is not None
        and control.get("top") is not None
        and control.get("width") is not None
        and control.get("height") is not None
    )


def center_y(control: dict[str, Any]) -> float:
    return float(control["top"]) + float(control["height"]) / 2.0


def left(control: dict[str, Any]) -> float:
    return float(control["left"])


def right(control: dict[str, Any]) -> float:
    return float(control["left"]) + float(control["width"])


def same_row(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if not has_bounds(a) or not has_bounds(b):
        return False
    max_height = max(float(a["height"]), float(b["height"]))
    return abs(center_y(a) - center_y(b)) < max_height / 2.0


def _base_issue(
    rule: str,
    severity: str,
    control: dict[str, Any],
    message: str,
    metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "rule": rule,
        "severity": severity,
        "control_id": control.get("id"),
        "control_type": control.get("control_type"),
        "key": control.get("key"),
        "key_source": control.get("key_source"),
        "name": control.get("name"),
        "automation_id": control.get("automation_id"),
        "automation_name": control.get("automation_name"),
        "binding_path": control.get("binding_path"),
        "resource_key_hint": control.get("resource_key_hint"),
        "parent_id": control.get("parent_id"),
        "parent_type": control.get("parent_type"),
        "text": control.get("text_value"),
        "message": message,
        "metrics": metrics or {},
        "bounds": control.get("bounds"),
    }


def detect_text_truncation(controls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for control in controls:
        if not is_text_control(control) or not control.get("text_value"):
            continue

        actual_width = control.get("actual_width")
        if actual_width is None:
            actual_width = control.get("width")
        if actual_width is None:
            continue

        text_render_width = control.get("text_render_width")
        desired_width = control.get("desired_width")
        render_delta = (
            text_render_width - actual_width
            if text_render_width is not None
            else None
        )
        desired_delta = (
            desired_width - actual_width
            if desired_width is not None
            else None
        )

        render_exceeds = render_delta is not None and render_delta > TRUNCATION_TOLERANCE
        desired_exceeds = desired_delta is not None and desired_delta > TRUNCATION_TOLERANCE
        if not render_exceeds and not desired_exceeds:
            continue

        severity = "high" if render_exceeds else "medium"
        issues.append(
            _base_issue(
                "text_truncation",
                severity,
                control,
                "Text render width or desired width exceeds actual width.",
                {
                    "actual_width": actual_width,
                    "text_render_width": text_render_width,
                    "desired_width": desired_width,
                    "render_delta": render_delta,
                    "desired_delta": desired_delta,
                },
            )
        )
    return issues


def _candidate_pairs(
    controls: list[dict[str, Any]],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    texts = [control for control in controls if is_text_control(control) and control.get("text_value")]
    targets = [control for control in controls if is_target_control(control)]
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for text_control in texts:
        for target_control in targets:
            if text_control.get("id") == target_control.get("id"):
                continue
            if not same_row(text_control, target_control):
                continue
            # This first-pass pairing assumes the input control sits to the right
            # of the label-like text on the same row.
            if left(target_control) < left(text_control):
                continue
            pairs.append((text_control, target_control))
    return pairs


def detect_overlap(controls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for text_control, target_control in _candidate_pairs(controls):
        gap = left(target_control) - right(text_control)
        if gap > 0:
            continue
        issues.append(
            _base_issue(
                "control_overlap",
                "high",
                text_control,
                "Text control overlaps or touches the target control on the same row.",
                {
                    "target_control_id": target_control.get("id"),
                    "target_control_type": target_control.get("control_type"),
                    "target_key": target_control.get("key"),
                    "target_key_source": target_control.get("key_source"),
                    "target_name": target_control.get("name"),
                    "text_right": right(text_control),
                    "target_left": left(target_control),
                    "horizontal_gap": gap,
                },
            )
        )
    return issues


def detect_spacing(controls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for text_control, target_control in _candidate_pairs(controls):
        gap = left(target_control) - right(text_control)
        if not (0 <= gap < MIN_SPACING):
            continue
        issues.append(
            _base_issue(
                "insufficient_spacing",
                "medium",
                text_control,
                "Text control is too close to the target control on the same row.",
                {
                    "target_control_id": target_control.get("id"),
                    "target_control_type": target_control.get("control_type"),
                    "target_key": target_control.get("key"),
                    "target_key_source": target_control.get("key_source"),
                    "target_name": target_control.get("name"),
                    "text_right": right(text_control),
                    "target_left": left(target_control),
                    "horizontal_gap": gap,
                    "minimum_spacing": MIN_SPACING,
                },
            )
        )
    return issues


def build_report(source_dump: Path, dump: dict[str, Any]) -> dict[str, Any]:
    raw_controls = dump.get("controls", [])
    if not isinstance(raw_controls, list):
        raise ValueError("Dump field 'controls' must be a list.")

    controls = [
        normalize_control(control)
        for control in raw_controls
        if isinstance(control, dict)
    ]
    visible_controls = [control for control in controls if control.get("is_visible")]

    issues: list[dict[str, Any]] = []
    issues.extend(detect_text_truncation(visible_controls))
    issues.extend(detect_overlap(visible_controls))
    issues.extend(detect_spacing(visible_controls))

    high_count = sum(1 for issue in issues if issue.get("severity") == "high")
    medium_count = sum(1 for issue in issues if issue.get("severity") == "medium")
    low_count = sum(1 for issue in issues if issue.get("severity") == "low")
    keyed_control_count = sum(1 for control in visible_controls if control.get("key"))

    return {
        "source_dump": str(source_dump),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "window_title": dump.get("window_title"),
        "view_name": dump.get("view_name"),
        "summary": {
            "control_count": len(raw_controls),
            "visible_control_count": len(visible_controls),
            "keyed_control_count": keyed_control_count,
            "issue_count": len(issues),
            "high_count": high_count,
            "medium_count": medium_count,
            "low_count": low_count,
        },
        "issues": issues,
    }


def write_report(report: dict[str, Any], output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    output_path = output_dir / f"wpf_ui_dump_report_{timestamp}.json"
    with output_path.open("w", encoding="utf-8-sig", newline="\n") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
    return output_path


def find_latest_dump(dump_dir: Path) -> Path:
    candidates = sorted(
        dump_dir.glob("ui_dump_*.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError(f"No ui_dump_*.json files found in {dump_dir}")
    return candidates[0]


def print_summary(report: dict[str, Any], report_path: Path) -> None:
    summary = report["summary"]
    print("WPF UI Dump QA Report")
    print(f"Source dump: {report['source_dump']}")
    print(f"Window title: {report.get('window_title')}")
    print(f"View name: {report.get('view_name')}")
    print(f"Controls: {summary['control_count']} ({summary['visible_control_count']} visible)")
    print(f"Controls with key: {summary['keyed_control_count']}")
    print(
        "Issues: "
        f"{summary['issue_count']} "
        f"(high={summary['high_count']}, "
        f"medium={summary['medium_count']}, "
        f"low={summary['low_count']})"
    )
    print(f"Report: {report_path}")
    if report["issues"]:
        print("")
        print("Top issues:")
        for issue in report["issues"][:10]:
            text = issue.get("text") or ""
            if len(text) > 60:
                text = text[:57] + "..."
            print(
                f"- [{issue['severity']}] {issue['rule']} "
                f"id={issue.get('control_id')} "
                f"type={issue.get('control_type')} "
                f"key={issue.get('key')!r} "
                f"text={text!r}"
            )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Analyze a WPF Visual Tree JSON dump for i18n UI QA risks."
    )
    parser.add_argument(
        "--dump",
        type=Path,
        help="Path to a WPF ui_dump_*.json file. If omitted, the latest dump is used.",
    )
    parser.add_argument(
        "--dump-dir",
        type=Path,
        default=DEFAULT_DUMP_DIR,
        help=f"Directory used to find the latest dump when --dump is omitted. Default: {DEFAULT_DUMP_DIR}",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Directory for JSON reports. Default: {DEFAULT_OUTPUT_DIR}",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    dump_path = args.dump if args.dump else find_latest_dump(args.dump_dir)
    dump_path = dump_path.resolve()
    report = build_report(dump_path, load_dump(dump_path))
    report_path = write_report(report, args.output_dir)
    print_summary(report, report_path.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
