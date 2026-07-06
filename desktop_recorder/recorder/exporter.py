from pathlib import Path
import json

from recorder.models import get_enabled_actions


def generate_python_script(recording):
    lines = [
        "import time",
        "import pyautogui",
        "",
        "pyautogui.FAILSAFE = True",
        "pyautogui.PAUSE = 0.0",
        "",
        "",
        "def main():",
    ]

    for action in get_enabled_actions(recording.get("actions", [])):
        lines.extend(_render_action(action))

    lines.extend(
        [
            "",
            "",
            "if __name__ == '__main__':",
            "    main()",
        ]
    )
    return "\n".join(lines) + "\n"


def export_recording_json(recording, path):
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(recording, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _render_action(action):
    action_type = action["type"]

    if action_type == "click":
        return [
            f"    pyautogui.click({action['x']}, {action['y']}, button={action['button']!r})"
        ]
    if action_type == "right_click":
        return [f"    pyautogui.click({action['x']}, {action['y']}, button='right')"]
    if action_type == "double_click":
        return [
            (
                f"    pyautogui.doubleClick({action['x']}, {action['y']}, "
                f"button={action['button']!r})"
            )
        ]
    if action_type == "scroll":
        return [
            f"    pyautogui.moveTo({action['x']}, {action['y']})",
            f"    pyautogui.scroll({action['dy']})",
        ]
    if action_type == "drag":
        return [
            f"    pyautogui.moveTo({action['start_x']}, {action['start_y']})",
            (
                f"    pyautogui.dragTo({action['end_x']}, {action['end_y']}, "
                f"button={action['button']!r})"
            ),
        ]
    if action_type == "type_text":
        return [f"    pyautogui.write({action['text']!r}, interval=0.02)"]
    if action_type == "hotkey":
        keys = ", ".join(repr(key) for key in action["keys"])
        return [f"    pyautogui.hotkey({keys})"]
    if action_type == "wait":
        return [f"    time.sleep({action['seconds']})"]

    return [f"    # Unsupported action skipped: {action_type}"]
