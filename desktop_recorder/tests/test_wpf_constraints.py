import csv
import json
import zipfile

from ui_constraints.wpf_constraints import (
    WpfConstraintCaptureSession,
    build_ui_constraint_outputs,
    collect_constraint_records_from_dump,
    compute_width_constraint,
    extract_control_key,
    merge_translation_constraints,
    save_step_screenshot,
    summarize_key_constraints,
    trigger_wpf_dump_export,
    wait_for_changed_dump,
)


def test_extract_control_key_prefers_resource_key_then_binding_path():
    assert extract_control_key(
        {
            "resource_key_hint": "ExportImageTurnOnCompression",
            "binding_path": "DisplayName",
        }
    ) == ("ExportImageTurnOnCompression", "resource_key_hint")

    assert extract_control_key({"resource_key_hint": "", "binding_path": "DisplayName"}) == (
        "DisplayName",
        "binding_path",
    )


def test_compute_width_constraint_reports_remaining_width_and_risk():
    control = {
        "bounds": {"width": 100},
        "text_render_width": 112,
        "is_clipped": True,
    }

    result = compute_width_constraint(control)

    assert result["max_available_width"] == 100
    assert result["current_text_width"] == 112
    assert result["remaining_width"] == -12
    assert result["risk_level"] == "overflow"


def test_summarize_key_constraints_keeps_strictest_occurrence():
    records = [
        {
            "key": "Save",
            "risk_level": "low",
            "remaining_width": 30,
            "max_available_width": 120,
            "current_text_width": 90,
            "page": "PageA",
            "control_type": "Button",
            "source_path": "a.json",
        },
        {
            "key": "Save",
            "risk_level": "overflow",
            "remaining_width": -5,
            "max_available_width": 80,
            "current_text_width": 85,
            "page": "PageB",
            "control_type": "Label",
            "source_path": "b.json",
        },
    ]

    summary = summarize_key_constraints(records)

    assert summary[0]["key"] == "Save"
    assert summary[0]["risk_level"] == "overflow"
    assert summary[0]["occurrences"] == 2
    assert summary[0]["min_max_available_width"] == 80
    assert summary[0]["max_current_text_width"] == 90
    assert summary[0]["min_remaining_width"] == -5
    assert summary[0]["strictest_page"] == "PageB"


def test_merge_translation_constraints_splits_text_or_key_and_matches_summary():
    rows = [
        {"TextOrKey": "QusetionBox.StopRay | StopRay", "DisplayEs": "Detener"},
        {"TextOrKey": "MissingKey", "DisplayEs": "Nada"},
    ]
    summary = [
        {
            "key": "StopRay",
            "risk_level": "high",
            "occurrences": 1,
            "pages": "CapturePage",
            "control_types": "Button",
            "min_max_available_width": 80,
            "max_current_text_width": 76,
            "min_remaining_width": 4,
            "strictest_page": "CapturePage",
            "strictest_source_path": "dump.json",
        }
    ]

    merged = merge_translation_constraints(rows, summary)

    assert len(merged) == 2
    assert merged[0]["ConstraintKey"] == "StopRay"
    assert merged[0]["ConstraintMatched"] is True
    assert merged[0]["ConstraintRisk"] == "high"
    assert merged[1]["ConstraintKey"] == "MissingKey"
    assert merged[1]["ConstraintMatched"] is False


def test_collect_constraint_records_from_dump_extracts_page_and_widths():
    dump = {
        "created_at": "2026-05-21T08:59:31+08:00",
        "process": "MainFrame.exe",
        "window_title": "Configuracion",
        "view_name": "SettingFrame.SettingFrameView",
        "controls": [
            {
                "id": 8,
                "control_type": "Label",
                "content": "Exportar datos comprimidos",
                "resource_key_hint": "ExportImageTurnOnCompression",
                "bounds": {"screen_x": 537, "screen_y": 232, "width": 240, "height": 30},
                "text_render_width": 217.25,
            }
        ],
    }

    records = collect_constraint_records_from_dump(dump, source_path="dump.json")

    assert records[0]["key"] == "ExportImageTurnOnCompression"
    assert records[0]["page"] == "SettingFrame.SettingFrameView"
    assert records[0]["control_type"] == "Label"
    assert records[0]["max_available_width"] == 240
    assert records[0]["current_text_width"] == 217.25
    assert round(records[0]["remaining_width"], 2) == 22.75


def test_collect_constraint_records_from_dump_extracts_x_counts():
    dump = {
        "view_name": "Settings",
        "controls": [
            {
                "id": 1,
                "control_type": "TextBlock",
                "text": "Export",
                "spanish_text": "Exportar",
                "resource_key_hint": "Export",
                "max_available_width": 200,
                "text_render_width": 54,
                "spanish_text_width": 86,
                "x_char_width": 10,
            }
        ],
    }

    records = collect_constraint_records_from_dump(dump, source_path="dump.json")

    assert records[0]["constraint_x_count"] == 20
    assert records[0]["current_text_x_count"] == 6
    assert records[0]["spanish_x_count"] == 9
    assert records[0]["remaining_x_count"] == 11


def test_build_ui_constraint_outputs_accepts_utf8_bom_dump(tmp_path):
    dump_path = tmp_path / "ui_dump_001.json"
    dump_path.write_text(
        json.dumps(
            {
                "view_name": "Settings",
                "controls": [
                    {
                        "id": 1,
                        "control_type": "Label",
                        "content": "Disk alert",
                        "resource_key_hint": "DiskAlarmThreshold",
                        "bounds": {"width": 100, "height": 20},
                        "text_render_width": 96,
                        "spanish_text_width": 110,
                        "x_char_width": 10,
                    }
                ],
            }
        ),
        encoding="utf-8-sig",
    )

    outputs = build_ui_constraint_outputs(
        input_paths=[dump_path],
        output_dir=tmp_path / "out",
    )

    assert outputs["constraints_json"].is_file()
    constraints_csv = outputs["constraints_csv"].read_text(encoding="utf-8-sig")
    assert "constraint_x_count" in constraints_csv
    assert "spanish_x_count" in constraints_csv


def test_build_ui_constraint_outputs_writes_all_expected_files(tmp_path):
    dump_path = tmp_path / "ui_dump_001.json"
    dump_path.write_text(
        json.dumps(
            {
                "view_name": "Settings",
                "controls": [
                    {
                        "id": 1,
                        "control_type": "Label",
                        "content": "Disk alert",
                        "resource_key_hint": "DiskAlarmThreshold",
                        "bounds": {"width": 100, "height": 20},
                        "text_render_width": 96,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    translation_path = tmp_path / "translations.csv"
    with translation_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["TextOrKey", "DisplayEs"])
        writer.writeheader()
        writer.writerow({"TextOrKey": "DiskAlarmThreshold", "DisplayEs": "Alerta de disco"})

    outputs = build_ui_constraint_outputs(
        input_paths=[dump_path],
        output_dir=tmp_path / "out",
        translation_csv_path=translation_path,
    )

    assert outputs["constraints_json"].is_file()
    assert outputs["constraints_csv"].is_file()
    assert outputs["key_summary_csv"].is_file()
    assert outputs["translation_review_csv"].is_file()


def test_build_ui_constraint_outputs_accepts_xlsx_translation_table(tmp_path):
    dump_path = tmp_path / "ui_dump_001.json"
    dump_path.write_text(
        json.dumps(
            {
                "view_name": "Settings",
                "controls": [
                    {
                        "id": 1,
                        "control_type": "Label",
                        "content": "Disk alert",
                        "resource_key_hint": "DiskAlarmThreshold",
                        "bounds": {"width": 100, "height": 20},
                        "text_render_width": 96,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    translation_path = tmp_path / "translations.xlsx"
    _write_simple_xlsx(
        translation_path,
        [
            ["TextOrKey", "DisplayEs"],
            ["DiskAlarmThreshold", "Alerta de disco"],
        ],
    )

    outputs = build_ui_constraint_outputs(
        input_paths=[dump_path],
        output_dir=tmp_path / "out",
        translation_table_path=translation_path,
    )

    with outputs["translation_review_csv"].open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["ConstraintKey"] == "DiskAlarmThreshold"
    assert rows[0]["ConstraintMatched"] == "True"


def test_build_ui_constraint_outputs_accepts_xlsx_absolute_sheet_target(tmp_path):
    dump_path = tmp_path / "ui_dump_001.json"
    dump_path.write_text(
        json.dumps(
            {
                "view_name": "Settings",
                "controls": [
                    {
                        "id": 1,
                        "control_type": "Label",
                        "content": "Disk alert",
                        "resource_key_hint": "DiskAlarmThreshold",
                        "bounds": {"width": 100, "height": 20},
                        "text_render_width": 96,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    translation_path = tmp_path / "translations.xlsx"
    _write_simple_xlsx(
        translation_path,
        [
            ["TextOrKey", "DisplayEs"],
            ["DiskAlarmThreshold", "Alerta de disco"],
        ],
        sheet_target="/xl/worksheets/sheet1.xml",
    )

    outputs = build_ui_constraint_outputs(
        input_paths=[dump_path],
        output_dir=tmp_path / "out",
        translation_table_path=translation_path,
    )

    with outputs["translation_review_csv"].open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["ConstraintKey"] == "DiskAlarmThreshold"
    assert rows[0]["ConstraintMatched"] == "True"


def test_build_ui_constraint_outputs_accepts_xlsx_workbook_root_sheet_target(tmp_path):
    dump_path = tmp_path / "ui_dump_001.json"
    dump_path.write_text(
        json.dumps(
            {
                "view_name": "Settings",
                "controls": [
                    {
                        "id": 1,
                        "control_type": "Label",
                        "content": "Disk alert",
                        "resource_key_hint": "DiskAlarmThreshold",
                        "bounds": {"width": 100, "height": 20},
                        "text_render_width": 96,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    translation_path = tmp_path / "translations.xlsx"
    _write_simple_xlsx(
        translation_path,
        [
            ["TextOrKey", "DisplayEs"],
            ["DiskAlarmThreshold", "Alerta de disco"],
        ],
        sheet_target="xl/worksheets/sheet1.xml",
    )

    outputs = build_ui_constraint_outputs(
        input_paths=[dump_path],
        output_dir=tmp_path / "out",
        translation_table_path=translation_path,
    )

    with outputs["translation_review_csv"].open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["ConstraintKey"] == "DiskAlarmThreshold"
    assert rows[0]["ConstraintMatched"] == "True"


def test_trigger_wpf_dump_export_uses_ctrl_shift_f12():
    class FakeController:
        def __init__(self):
            self.calls = []

        def hotkey(self, *keys):
            self.calls.append(keys)

    controller = FakeController()

    trigger_wpf_dump_export(controller=controller)

    assert controller.calls == [("ctrl", "shift", "f12")]


def test_save_step_screenshot_falls_back_to_bmp_when_pillow_is_missing(tmp_path, monkeypatch):
    saved = []

    def fake_save_screenshot(path, screenshot_func=None):
        raise RuntimeError("Screenshot capture needs Pillow. Install it with: python -m pip install Pillow")

    def fake_save_bmp(path):
        path.write_text("bmp", encoding="utf-8")
        saved.append(path)
        return path

    monkeypatch.setattr("ui_constraints.wpf_constraints.save_screenshot", fake_save_screenshot)
    monkeypatch.setattr("ui_constraints.wpf_constraints.save_windows_screenshot_bmp", fake_save_bmp)

    path = save_step_screenshot(tmp_path, 1, {"type": "click"})

    assert path == tmp_path / "step_001_click.bmp"
    assert saved == [path]
    assert path.read_text(encoding="utf-8") == "bmp"


def test_capture_session_saves_screenshot_dump_and_manifest(tmp_path):
    dump_dir = tmp_path / "ui_dump"
    dump_dir.mkdir()

    class FakeImage:
        def save(self, path):
            path.write_text("png", encoding="utf-8")

    class FakeController:
        def hotkey(self, *keys):
            dump_path = dump_dir / "ui_dump_20260521_090000_000.json"
            dump_path.write_text(
                json.dumps(
                    {
                        "view_name": "Settings",
                        "controls": [
                            {
                                "id": 1,
                                "control_type": "Label",
                                "resource_key_hint": "DiskAlarmThreshold",
                                "content": "Disk alert",
                                "bounds": {"width": 100, "height": 20},
                                "text_render_width": 96,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

    session = WpfConstraintCaptureSession(
        run_dir=tmp_path / "run",
        dump_dir=dump_dir,
        controller=FakeController(),
        screenshot_func=lambda: FakeImage(),
        sleep_func=lambda _: None,
        dump_wait_timeout=0.1,
        dump_wait_interval=0.01,
        trigger_delay=0,
    )

    session.capture_after_action(1, {"type": "click", "x": 1, "y": 2, "button": "left"})
    outputs = session.finish()

    assert (tmp_path / "run" / "screenshots" / "step_001_click.png").is_file()
    assert (tmp_path / "run" / "dumps" / "step_001_click.json").is_file()
    assert outputs["manifest"].is_file()
    manifest = json.loads(outputs["manifest"].read_text(encoding="utf-8"))
    assert manifest["steps"][0]["step_index"] == 1


def test_capture_session_skips_wait_actions(tmp_path):
    session = WpfConstraintCaptureSession(
        run_dir=tmp_path / "run",
        dump_dir=tmp_path / "ui_dump",
        sleep_func=lambda _: None,
    )

    session.capture_after_action(2, {"type": "wait", "seconds": 1.0})

    assert session.manifest["steps"] == []
    assert list(session.screenshots_dir.glob("*")) == []
    assert list(session.dumps_dir.glob("*")) == []


def test_wait_for_changed_dump_detects_overwritten_existing_file(tmp_path):
    dump_dir = tmp_path / "ui_dump"
    dump_dir.mkdir()
    dump_path = dump_dir / "ui_dump_20260521_090000_000.json"
    dump_path.write_text("old", encoding="utf-8")
    baseline = {str(dump_path.resolve()): dump_path.stat().st_mtime_ns}

    calls = []

    def sleep(_):
        calls.append(True)
        if len(calls) == 1:
            dump_path.write_text("new", encoding="utf-8")

    assert wait_for_changed_dump(
        dump_dir,
        baseline_state=baseline,
        timeout=1,
        interval=0.01,
        sleep_func=sleep,
    ) == dump_path


def _write_simple_xlsx(path, rows, sheet_target="worksheets/sheet1.xml"):
    shared_strings = []
    shared_index = {}

    def shared(value):
        value = str(value)
        if value not in shared_index:
            shared_index[value] = len(shared_strings)
            shared_strings.append(value)
        return shared_index[value]

    sheet_rows = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(row, start=1):
            ref = f"{_xlsx_col(column_index)}{row_index}"
            cells.append(f'<c r="{ref}" t="s"><v>{shared(value)}</v></c>')
        sheet_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    shared_xml = "".join(f"<si><t>{value}</t></si>" for value in shared_strings)
    sheet_xml = "".join(sheet_rows)

    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>
</Types>""",
        )
        archive.writestr(
            "xl/workbook.xml",
            """<?xml version="1.0" encoding="UTF-8"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>
</workbook>""",
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            f"""<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="{sheet_target}"/>
</Relationships>""",
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            f"""<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{sheet_xml}</sheetData></worksheet>""",
        )
        archive.writestr(
            "xl/sharedStrings.xml",
            f"""<?xml version="1.0" encoding="UTF-8"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="{len(shared_strings)}" uniqueCount="{len(shared_strings)}">{shared_xml}</sst>""",
        )


def _xlsx_col(index):
    result = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(ord("A") + remainder) + result
    return result
