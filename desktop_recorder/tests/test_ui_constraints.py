import csv
import json

from recorder.ui_constraints import (
    collect_ui_constraints,
    collect_ui_constraints_from_file,
    export_ui_constraint_report_json,
    export_ui_constraints_csv,
)


def test_collect_ui_constraints_reports_layout_and_text_issues():
    dump = {
        "schema_version": "1.0",
        "created_at": "2026-05-21T08:59:31+08:00",
        "process": "MainFrame.exe",
        "window_title": "Settings",
        "view_name": "SettingsView",
        "controls": [
            {
                "id": 1,
                "control_type": "Button",
                "name": "CloseButton",
                "bounds": {"screen_x": 10, "screen_y": 20, "width": 24, "height": 24},
                "actual_width": 24,
                "actual_height": 24,
                "desired_width": 44,
                "desired_height": 24,
                "desired_exceeds_actual": True,
                "is_clipped": True,
                "is_visible": True,
            },
            {
                "id": 2,
                "control_type": "Label",
                "content": "Very long label",
                "bounds": {"screen_x": 50, "screen_y": 20, "width": 100, "height": 20},
                "actual_width": 100,
                "actual_height": 20,
                "desired_width": 100,
                "desired_height": 20,
                "text_render_width": 130,
                "text_render_height": 20,
                "is_clipped": False,
                "is_visible": True,
            },
        ],
    }

    report = collect_ui_constraints(dump, source_path="D:/data/ui_dump/sample.json")

    assert report["source"]["process"] == "MainFrame.exe"
    assert report["summary"]["controls"] == 2
    assert report["summary"]["by_rule"]["layout.desired_exceeds_actual"] == 1
    assert report["summary"]["by_rule"]["layout.clipped"] == 1
    assert report["summary"]["by_rule"]["text.overflow"] == 1
    assert [item["rule_id"] for item in report["constraints"]][:1] == ["text.overflow"]


def test_collect_ui_constraints_reports_non_active_binding_only_when_path_exists():
    dump = {
        "controls": [
            {
                "id": 1,
                "control_type": "TextBlock",
                "binding_path": "Title",
                "binding_status": "",
                "bounds": {"width": 10, "height": 10},
            },
            {
                "id": 2,
                "control_type": "TextBlock",
                "binding_path": "",
                "binding_status": "",
                "bounds": {"width": 10, "height": 10},
            },
            {
                "id": 3,
                "control_type": "TextBlock",
                "binding_path": "Subtitle",
                "binding_status": "Active",
                "bounds": {"width": 10, "height": 10},
            },
        ]
    }

    report = collect_ui_constraints(dump)

    assert [item["control"]["id"] for item in report["constraints"]] == [1]
    assert report["constraints"][0]["rule_id"] == "binding.not_active"


def test_collect_ui_constraints_from_file_and_exporters(tmp_path):
    dump_path = tmp_path / "ui_dump.json"
    dump_path.write_text(
        json.dumps(
            {
                "process": "MainFrame.exe",
                "controls": [
                    {
                        "id": 7,
                        "control_type": "TextBlock",
                        "text": "Name",
                        "bounds": {"screen_x": 1, "screen_y": 2, "width": 0, "height": 8},
                        "is_visible": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    report = collect_ui_constraints_from_file(dump_path)
    json_path = export_ui_constraint_report_json(report, tmp_path / "report.json")
    csv_path = export_ui_constraints_csv(report, tmp_path / "report.csv")

    saved_report = json.loads(json_path.read_text(encoding="utf-8"))
    assert saved_report["summary"]["by_rule"]["layout.zero_size"] == 1

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["control_id"] == "7"
    assert rows[0]["rule_id"] == "layout.zero_size"


def test_collect_ui_constraints_from_file_accepts_utf8_bom(tmp_path):
    dump_path = tmp_path / "ui_dump.json"
    dump_path.write_text(
        json.dumps(
            {
                "process": "MainFrame.exe",
                "controls": [
                    {
                        "id": 8,
                        "control_type": "TextBlock",
                        "text": "Name",
                        "bounds": {"width": 10, "height": 8},
                    }
                ],
            }
        ),
        encoding="utf-8-sig",
    )

    report = collect_ui_constraints_from_file(dump_path)

    assert report["source"]["process"] == "MainFrame.exe"
