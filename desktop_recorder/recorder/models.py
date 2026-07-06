RECORDING_VERSION = 1

ACTION_DEFINITIONS = {
    "click": {
        "label": "Click",
        "defaults": {"x": 0, "y": 0, "button": "left"},
        "fields": [("x", "int"), ("y", "int"), ("button", "choice")],
    },
    "right_click": {
        "label": "Right Click",
        "defaults": {"x": 0, "y": 0},
        "fields": [("x", "int"), ("y", "int")],
    },
    "double_click": {
        "label": "Double Click",
        "defaults": {"x": 0, "y": 0, "button": "left"},
        "fields": [("x", "int"), ("y", "int"), ("button", "choice")],
    },
    "scroll": {
        "label": "Scroll",
        "defaults": {"x": 0, "y": 0, "dx": 0, "dy": -1},
        "fields": [("x", "int"), ("y", "int"), ("dx", "int"), ("dy", "int")],
    },
    "drag": {
        "label": "Drag",
        "defaults": {"start_x": 0, "start_y": 0, "end_x": 100, "end_y": 100, "button": "left"},
        "fields": [
            ("start_x", "int"),
            ("start_y", "int"),
            ("end_x", "int"),
            ("end_y", "int"),
            ("button", "choice"),
        ],
    },
    "type_text": {
        "label": "Type Text",
        "defaults": {"text": ""},
        "fields": [("text", "text")],
    },
    "hotkey": {
        "label": "Hotkey",
        "defaults": {"keys": ["ctrl", "s"]},
        "fields": [("keys", "keys")],
    },
    "wait": {
        "label": "Wait",
        "defaults": {"seconds": 0.5},
        "fields": [("seconds", "float")],
    },
}


def create_default_action(action_type):
    if action_type not in ACTION_DEFINITIONS:
        raise KeyError(f"Unsupported action type: {action_type}")

    action = {"type": action_type, "enabled": True}
    defaults = ACTION_DEFINITIONS[action_type]["defaults"]
    for key, value in defaults.items():
        action[key] = value[:] if isinstance(value, list) else value
    return action


def is_action_enabled(action):
    return action.get("enabled", True)


def get_enabled_actions(actions):
    return [action for action in actions if is_action_enabled(action)]
