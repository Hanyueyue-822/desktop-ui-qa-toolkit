from copy import deepcopy

from recorder.models import is_action_enabled


def summarize_action(action):
    prefix = "" if is_action_enabled(action) else "[off] "
    action_type = action["type"]

    if action_type in {"click", "right_click", "double_click"}:
        button = action.get("button", "right" if action_type == "right_click" else "left")
        return f"{prefix}{action_type} ({action['x']}, {action['y']}) {button}"
    if action_type == "wait":
        return f"{prefix}wait {action['seconds']}s"
    if action_type == "type_text":
        return f"{prefix}type_text {action['text']!r}"
    if action_type == "hotkey":
        return f"{prefix}hotkey {'+'.join(action['keys'])}"
    if action_type == "scroll":
        return f"{prefix}scroll ({action['x']}, {action['y']}) dy={action['dy']}"
    if action_type == "drag":
        return (
            f"{prefix}drag ({action['start_x']}, {action['start_y']}) -> "
            f"({action['end_x']}, {action['end_y']}) {action['button']}"
        )
    return f"{prefix}{action_type}"


def move_action(actions, index, offset):
    target_index = max(0, min(len(actions) - 1, index + offset))
    if index == target_index:
        return list(actions), index

    updated = list(actions)
    item = updated.pop(index)
    updated.insert(target_index, item)
    return updated, target_index


def duplicate_action(action):
    return deepcopy(action)


def parse_field_value(value, field_type):
    if field_type == "int":
        return int(value)
    if field_type == "float":
        return float(value)
    if field_type == "keys":
        return [part.strip() for part in value.split(",") if part.strip()]
    return value


def update_action_field(action, field_name, raw_value, field_type):
    updated = deepcopy(action)
    updated[field_name] = parse_field_value(raw_value, field_type)
    return updated
