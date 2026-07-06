from recorder.editor_state import (
    duplicate_action,
    move_action,
    parse_field_value,
    summarize_action,
    update_action_field,
)


def test_summarize_action_marks_disabled_steps():
    summary = summarize_action({"type": "click", "x": 10, "y": 20, "button": "left", "enabled": False})

    assert summary == "[off] click (10, 20) left"


def test_move_action_reorders_item():
    actions = [
        {"type": "click", "x": 1, "y": 1, "button": "left"},
        {"type": "wait", "seconds": 0.5},
        {"type": "type_text", "text": "ok"},
    ]

    moved, new_index = move_action(actions, 2, -1)

    assert moved == [
        {"type": "click", "x": 1, "y": 1, "button": "left"},
        {"type": "type_text", "text": "ok"},
        {"type": "wait", "seconds": 0.5},
    ]
    assert new_index == 1


def test_duplicate_action_returns_detached_copy():
    action = {"type": "hotkey", "keys": ["ctrl", "s"], "enabled": True}

    copied = duplicate_action(action)
    copied["keys"].append("shift")

    assert action == {"type": "hotkey", "keys": ["ctrl", "s"], "enabled": True}
    assert copied == {"type": "hotkey", "keys": ["ctrl", "s", "shift"], "enabled": True}


def test_parse_field_value_converts_supported_types():
    assert parse_field_value("42", "int") == 42
    assert parse_field_value("0.75", "float") == 0.75
    assert parse_field_value("ctrl, s", "keys") == ["ctrl", "s"]
    assert parse_field_value("hello", "text") == "hello"


def test_update_action_field_applies_parsed_value():
    action = {"type": "wait", "seconds": 0.5, "enabled": True}

    updated = update_action_field(action, "seconds", "1.25", "float")

    assert updated == {"type": "wait", "seconds": 1.25, "enabled": True}
