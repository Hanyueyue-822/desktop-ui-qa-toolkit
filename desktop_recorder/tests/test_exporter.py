import json

from recorder.exporter import export_recording_json, generate_python_script


def test_export_recording_json_writes_metadata_and_actions(tmp_path):
    recording = {
        "version": 1,
        "created_at": "2026-05-18T17:00:00+08:00",
        "screen": {"width": 1920, "height": 1080},
        "actions": [
            {"type": "click", "x": 100, "y": 200, "button": "left"},
            {"type": "wait", "seconds": 0.4},
        ],
    }
    output_path = tmp_path / "sample.json"

    export_recording_json(recording, output_path)

    saved = json.loads(output_path.read_text(encoding="utf-8"))
    assert saved == recording


def test_generate_python_script_contains_readable_pyautogui_steps():
    recording = {
        "version": 1,
        "created_at": "2026-05-18T17:00:00+08:00",
        "screen": {"width": 1920, "height": 1080},
        "actions": [
            {"type": "click", "x": 100, "y": 200, "button": "left"},
            {"type": "right_click", "x": 130, "y": 240},
            {"type": "double_click", "x": 180, "y": 260, "button": "left"},
            {"type": "scroll", "x": 300, "y": 400, "dx": 0, "dy": -3},
            {
                "type": "drag",
                "button": "left",
                "start_x": 10,
                "start_y": 20,
                "end_x": 50,
                "end_y": 80,
            },
            {"type": "type_text", "text": "hello"},
            {"type": "hotkey", "keys": ["ctrl", "s"]},
            {"type": "wait", "seconds": 0.75},
        ],
    }

    script = generate_python_script(recording)

    assert "import pyautogui" in script
    assert "pyautogui.click(100, 200, button='left')" in script
    assert "pyautogui.click(130, 240, button='right')" in script
    assert "pyautogui.doubleClick(180, 260, button='left')" in script
    assert "pyautogui.moveTo(300, 400)" in script
    assert "pyautogui.scroll(-3)" in script
    assert "pyautogui.dragTo(50, 80, button='left')" in script
    assert "pyautogui.write('hello', interval=0.02)" in script
    assert "pyautogui.hotkey('ctrl', 's')" in script
    assert "time.sleep(0.75)" in script


def test_generate_python_script_skips_disabled_actions():
    recording = {
        "version": 1,
        "created_at": "2026-05-18T17:00:00+08:00",
        "screen": {"width": 1920, "height": 1080},
        "actions": [
            {"type": "click", "x": 100, "y": 200, "button": "left", "enabled": False},
            {"type": "type_text", "text": "hello", "enabled": True},
        ],
    }

    script = generate_python_script(recording)

    assert "pyautogui.click(100, 200, button='left')" not in script
    assert "pyautogui.write('hello', interval=0.02)" in script
