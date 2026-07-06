from __future__ import annotations

from collections import Counter
from datetime import datetime
import csv
import json
from pathlib import Path
from typing import Any


SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}
ACTIVE_BINDING_STATUSES = {"Active"}


def load_ui_dump(path: str | Path) -> dict[str, Any]:
    dump_path = Path(path)
    return json.loads(dump_path.read_text(encoding="utf-8-sig"))


def collect_ui_constraints(
    dump: dict[str, Any],
    *,
    source_path: str | Path | None = None,
    tolerance: float = 1.0,
) -> dict[str, Any]:
    controls = list(dump.get("controls") or [])
    constraints: list[dict[str, Any]] = []

    for control in controls:
        constraints.extend(_constraints_for_control(control, tolerance=tolerance))

    constraints.sort(
        key=lambda item: (
            SEVERITY_ORDER.get(item["severity"], 99),
            item.get("control", {}).get("id") or 0,
            item["rule_id"],
        )
    )

    return {
        "schema_version": "1.0",
        "generated_at": datetime.now().astimezone().isoformat(),
        "source": {
            "path": str(source_path) if source_path is not None else None,
            "schema_version": dump.get("schema_version"),
            "created_at": dump.get("created_at"),
            "process": dump.get("process"),
            "window_title": dump.get("window_title"),
            "view_name": dump.get("view_name"),
            "dpi": dump.get("dpi"),
        },
        "summary": _build_summary(controls, constraints),
        "constraints": constraints,
    }


def collect_ui_constraints_from_file(
    path: str | Path,
    *,
    tolerance: float = 1.0,
) -> dict[str, Any]:
    dump_path = Path(path)
    return collect_ui_constraints(load_ui_dump(dump_path), source_path=dump_path, tolerance=tolerance)


def export_ui_constraint_report_json(report: dict[str, Any], path: str | Path) -> Path:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


def export_ui_constraints_csv(report: dict[str, Any], path: str | Path) -> Path:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rows = [_csv_row(report, constraint) for constraint in report.get("constraints", [])]
    fieldnames = [
        "source_path",
        "process",
        "window_title",
        "view_name",
        "control_id",
        "parent_id",
        "control_type",
        "control_label",
        "rule_id",
        "severity",
        "message",
        "screen_x",
        "screen_y",
        "width",
        "height",
        "actual_width",
        "actual_height",
        "desired_width",
        "desired_height",
        "render_width",
        "render_height",
        "text_render_width",
        "text_render_height",
    ]
    with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return output_path


def _constraints_for_control(control: dict[str, Any], *, tolerance: float) -> list[dict[str, Any]]:
    constraints = []
    bounds = _bounds(control)

    if _is_visible(control) and (
        _is_non_positive(bounds.get("width")) or _is_non_positive(bounds.get("height"))
    ):
        constraints.append(
            _constraint(
                control,
                "layout.zero_size",
                "error",
                "Visible control has zero or negative bounds.",
            )
        )

    if _desired_exceeds_actual(control, tolerance=tolerance):
        constraints.append(
            _constraint(
                control,
                "layout.desired_exceeds_actual",
                "warning",
                "Desired size is larger than actual size.",
            )
        )

    if _text_overflows_bounds(control, tolerance=tolerance):
        constraints.append(
            _constraint(
                control,
                "text.overflow",
                "error",
                "Rendered text is larger than the control bounds.",
            )
        )

    if control.get("is_clipped") is True:
        constraints.append(
            _constraint(
                control,
                "layout.clipped",
                "warning",
                "Control is reported as clipped.",
            )
        )

    binding_path = _clean_text(control.get("binding_path"))
    binding_status = _clean_text(control.get("binding_status"))
    if binding_path and binding_status not in ACTIVE_BINDING_STATUSES:
        constraints.append(
            _constraint(
                control,
                "binding.not_active",
                "error",
                "Binding path is present but binding status is not Active.",
            )
        )

    return constraints


def _constraint(control: dict[str, Any], rule_id: str, severity: str, message: str) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "severity": severity,
        "message": message,
        "control": _control_summary(control),
        "measurements": _measurements(control),
    }


def _control_summary(control: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": control.get("id"),
        "parent_id": control.get("parent_id"),
        "control_type": control.get("control_type"),
        "label": _control_label(control),
        "name": control.get("name"),
        "automation_id": control.get("automation_id"),
        "automation_name": control.get("automation_name"),
        "text": control.get("text"),
        "content": control.get("content"),
        "binding_path": control.get("binding_path"),
        "binding_status": control.get("binding_status"),
        "parent_type": control.get("parent_type"),
        "parent_name": control.get("parent_name"),
        "view_name": control.get("view_name"),
        "bounds": _bounds(control),
    }


def _measurements(control: dict[str, Any]) -> dict[str, Any]:
    return {
        "actual_width": _number(control.get("actual_width")),
        "actual_height": _number(control.get("actual_height")),
        "desired_width": _number(control.get("desired_width")),
        "desired_height": _number(control.get("desired_height")),
        "render_width": _number(control.get("render_width")),
        "render_height": _number(control.get("render_height")),
        "text_render_width": _number(control.get("text_render_width")),
        "text_render_height": _number(control.get("text_render_height")),
        "desired_exceeds_actual": control.get("desired_exceeds_actual"),
        "is_clipped": control.get("is_clipped"),
        "has_clip": control.get("has_clip"),
        "parent_clip_to_bounds": control.get("parent_clip_to_bounds"),
        "is_visible": control.get("is_visible"),
        "visibility": control.get("visibility"),
        "is_enabled": control.get("is_enabled"),
    }


def _build_summary(controls: list[dict[str, Any]], constraints: list[dict[str, Any]]) -> dict[str, Any]:
    by_severity = Counter(item["severity"] for item in constraints)
    by_rule = Counter(item["rule_id"] for item in constraints)
    return {
        "controls": len(controls),
        "constraints": len(constraints),
        "by_severity": dict(sorted(by_severity.items())),
        "by_rule": dict(sorted(by_rule.items())),
    }


def _csv_row(report: dict[str, Any], constraint: dict[str, Any]) -> dict[str, Any]:
    source = report.get("source") or {}
    control = constraint.get("control") or {}
    bounds = control.get("bounds") or {}
    measurements = constraint.get("measurements") or {}
    return {
        "source_path": source.get("path"),
        "process": source.get("process"),
        "window_title": source.get("window_title"),
        "view_name": source.get("view_name"),
        "control_id": control.get("id"),
        "parent_id": control.get("parent_id"),
        "control_type": control.get("control_type"),
        "control_label": control.get("label"),
        "rule_id": constraint.get("rule_id"),
        "severity": constraint.get("severity"),
        "message": constraint.get("message"),
        "screen_x": bounds.get("screen_x"),
        "screen_y": bounds.get("screen_y"),
        "width": bounds.get("width"),
        "height": bounds.get("height"),
        "actual_width": measurements.get("actual_width"),
        "actual_height": measurements.get("actual_height"),
        "desired_width": measurements.get("desired_width"),
        "desired_height": measurements.get("desired_height"),
        "render_width": measurements.get("render_width"),
        "render_height": measurements.get("render_height"),
        "text_render_width": measurements.get("text_render_width"),
        "text_render_height": measurements.get("text_render_height"),
    }


def _control_label(control: dict[str, Any]) -> str:
    for key in ("text", "content", "automation_name", "name", "automation_id"):
        value = _clean_text(control.get(key))
        if value:
            return value
    control_type = control.get("control_type") or "Control"
    control_id = control.get("id")
    return f"{control_type}#{control_id}" if control_id is not None else str(control_type)


def _bounds(control: dict[str, Any]) -> dict[str, float | None]:
    raw_bounds = control.get("bounds") or {}
    return {
        "screen_x": _number(raw_bounds.get("screen_x")),
        "screen_y": _number(raw_bounds.get("screen_y")),
        "width": _number(raw_bounds.get("width")),
        "height": _number(raw_bounds.get("height")),
    }


def _desired_exceeds_actual(control: dict[str, Any], *, tolerance: float) -> bool:
    if control.get("desired_exceeds_actual") is True:
        return True
    actual_width = _number(control.get("actual_width"))
    actual_height = _number(control.get("actual_height"))
    desired_width = _number(control.get("desired_width"))
    desired_height = _number(control.get("desired_height"))
    return (
        desired_width is not None
        and actual_width is not None
        and desired_width > actual_width + tolerance
    ) or (
        desired_height is not None
        and actual_height is not None
        and desired_height > actual_height + tolerance
    )


def _text_overflows_bounds(control: dict[str, Any], *, tolerance: float) -> bool:
    bounds = _bounds(control)
    text_width = _number(control.get("text_render_width"))
    text_height = _number(control.get("text_render_height"))
    width = bounds.get("width")
    height = bounds.get("height")
    return (
        text_width is not None and width is not None and text_width > width + tolerance
    ) or (
        text_height is not None and height is not None and text_height > height + tolerance
    )


def _is_visible(control: dict[str, Any]) -> bool:
    return control.get("is_visible") is True or control.get("visibility") == "Visible"


def _is_non_positive(value: float | None) -> bool:
    return value is None or value <= 0


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()
