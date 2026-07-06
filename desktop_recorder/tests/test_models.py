from recorder.models import (
    ACTION_DEFINITIONS,
    create_default_action,
    get_enabled_actions,
    is_action_enabled,
)


def test_action_definitions_expose_supported_types():
    assert "click" in ACTION_DEFINITIONS
    assert "wait" in ACTION_DEFINITIONS
    assert "type_text" in ACTION_DEFINITIONS


def test_create_default_action_sets_enabled_and_defaults():
    action = create_default_action("click")

    assert action == {"type": "click", "enabled": True, "x": 0, "y": 0, "button": "left"}


def test_missing_enabled_flag_is_treated_as_enabled():
    assert is_action_enabled({"type": "click", "x": 1, "y": 2, "button": "left"}) is True


def test_get_enabled_actions_filters_disabled_steps():
    actions = [
        {"type": "click", "x": 1, "y": 2, "button": "left"},
        {"type": "wait", "seconds": 0.5, "enabled": False},
        {"type": "type_text", "text": "abc", "enabled": True},
    ]

    assert get_enabled_actions(actions) == [
        {"type": "click", "x": 1, "y": 2, "button": "left"},
        {"type": "type_text", "text": "abc", "enabled": True},
    ]
