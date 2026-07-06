from math import hypot


WAIT_THRESHOLD_SECONDS = 0.3
DOUBLE_CLICK_SECONDS = 0.35
DOUBLE_CLICK_DISTANCE = 5
DRAG_DISTANCE = 5

MODIFIER_KEYS = {"ctrl", "alt", "shift", "cmd", "win"}


def normalize_events(raw_events):
    events = sorted(raw_events, key=lambda event: event["time"])
    timed_actions = []
    active_mouse = {}
    active_modifiers = {}
    pending_click = None
    text_buffer = []
    text_start = None
    text_end = None

    def flush_text():
        nonlocal text_buffer, text_start, text_end
        if not text_buffer:
            return

        timed_actions.append(
            {
                "action": {"type": "type_text", "text": "".join(text_buffer)},
                "start": text_start,
                "end": text_end,
            }
        )
        text_buffer = []
        text_start = None
        text_end = None

    def flush_pending_click():
        nonlocal pending_click
        if pending_click is None:
            return
        timed_actions.append(pending_click)
        pending_click = None

    for event in events:
        kind = event["kind"]
        event_time = event["time"]

        if kind not in {"key_down", "key_up"}:
            flush_text()

        if kind == "mouse_down":
            active_mouse[event["button"]] = {
                "x": event["x"],
                "y": event["y"],
                "time": event_time,
                "last_x": event["x"],
                "last_y": event["y"],
            }
            continue

        if kind == "mouse_move":
            for state in active_mouse.values():
                state["last_x"] = event["x"]
                state["last_y"] = event["y"]
            continue

        if kind == "mouse_up":
            state = active_mouse.pop(event["button"], None)
            if state is None:
                continue

            start_x = state["x"]
            start_y = state["y"]
            end_x = event["x"]
            end_y = event["y"]
            distance = hypot(end_x - start_x, end_y - start_y)

            if distance > DRAG_DISTANCE:
                flush_pending_click()
                timed_actions.append(
                    {
                        "action": {
                            "type": "drag",
                            "button": event["button"],
                            "start_x": start_x,
                            "start_y": start_y,
                            "end_x": end_x,
                            "end_y": end_y,
                        },
                        "start": state["time"],
                        "end": event_time,
                    }
                )
                continue

            if event["button"] == "right":
                flush_pending_click()
                timed_actions.append(
                    {
                        "action": {"type": "right_click", "x": end_x, "y": end_y},
                        "start": state["time"],
                        "end": event_time,
                    }
                )
                continue

            click_action = {
                "action": {
                    "type": "click",
                    "x": end_x,
                    "y": end_y,
                    "button": event["button"],
                },
                "start": state["time"],
                "end": event_time,
            }

            if _can_merge_double_click(pending_click, click_action):
                pending_click = {
                    "action": {
                        "type": "double_click",
                        "x": pending_click["action"]["x"],
                        "y": pending_click["action"]["y"],
                        "button": event["button"],
                    },
                    "start": pending_click["start"],
                    "end": event_time,
                }
                timed_actions.append(pending_click)
                pending_click = None
            else:
                flush_pending_click()
                pending_click = click_action
            continue

        if kind == "scroll":
            flush_pending_click()
            timed_actions.append(
                {
                    "action": {
                        "type": "scroll",
                        "x": event["x"],
                        "y": event["y"],
                        "dx": event["dx"],
                        "dy": event["dy"],
                    },
                    "start": event_time,
                    "end": event_time,
                }
            )
            continue

        if kind == "key_down":
            flush_pending_click()
            key_name = _normalize_key_name(event["key"])
            if key_name in MODIFIER_KEYS:
                active_modifiers[key_name] = event_time
                continue

            if active_modifiers:
                flush_text()
                modifier_names = list(active_modifiers.keys())
                timed_actions.append(
                    {
                        "action": {"type": "hotkey", "keys": modifier_names + [key_name]},
                        "start": min([event_time] + list(active_modifiers.values())),
                        "end": event_time,
                    }
                )
                continue

            if _is_printable_key(event):
                if not text_buffer:
                    text_start = event_time
                text_buffer.append(event["char"])
                text_end = event_time
            continue

        if kind == "key_up":
            flush_pending_click()
            key_name = _normalize_key_name(event["key"])
            if key_name in MODIFIER_KEYS:
                active_modifiers.pop(key_name, None)
            elif _is_printable_key(event) and text_buffer:
                text_end = event_time

    flush_text()
    flush_pending_click()

    final_actions = []
    previous_end = None
    for entry in timed_actions:
        if previous_end is not None:
            gap = round(entry["start"] - previous_end, 2)
            if gap > WAIT_THRESHOLD_SECONDS:
                final_actions.append({"type": "wait", "seconds": gap})
        final_actions.append(entry["action"])
        previous_end = entry["end"]

    return final_actions


def _can_merge_double_click(previous_click, current_click):
    if previous_click is None:
        return False
    if previous_click["action"]["type"] != "click":
        return False
    if previous_click["action"]["button"] != "left":
        return False
    if current_click["action"]["type"] != "click":
        return False
    if current_click["action"]["button"] != "left":
        return False

    time_gap = current_click["start"] - previous_click["end"]
    if time_gap > DOUBLE_CLICK_SECONDS:
        return False

    distance = hypot(
        current_click["action"]["x"] - previous_click["action"]["x"],
        current_click["action"]["y"] - previous_click["action"]["y"],
    )
    return distance <= DOUBLE_CLICK_DISTANCE


def _normalize_key_name(key_name):
    return str(key_name).lower()


def _is_printable_key(event):
    char = event.get("char")
    return isinstance(char, str) and len(char) == 1 and char.isprintable()
