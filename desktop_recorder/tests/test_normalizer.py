from recorder.normalizer import normalize_events


def test_normalize_left_and_right_clicks_with_wait():
    raw_events = [
        {"kind": "mouse_down", "time": 0.00, "x": 100, "y": 200, "button": "left"},
        {"kind": "mouse_up", "time": 0.05, "x": 100, "y": 200, "button": "left"},
        {"kind": "mouse_down", "time": 0.60, "x": 210, "y": 300, "button": "right"},
        {"kind": "mouse_up", "time": 0.64, "x": 210, "y": 300, "button": "right"},
    ]

    actions = normalize_events(raw_events)

    assert actions == [
        {"type": "click", "x": 100, "y": 200, "button": "left"},
        {"type": "wait", "seconds": 0.55},
        {"type": "right_click", "x": 210, "y": 300},
    ]


def test_normalize_double_click():
    raw_events = [
        {"kind": "mouse_down", "time": 0.00, "x": 50, "y": 60, "button": "left"},
        {"kind": "mouse_up", "time": 0.05, "x": 50, "y": 60, "button": "left"},
        {"kind": "mouse_down", "time": 0.20, "x": 52, "y": 61, "button": "left"},
        {"kind": "mouse_up", "time": 0.24, "x": 52, "y": 61, "button": "left"},
    ]

    actions = normalize_events(raw_events)

    assert actions == [{"type": "double_click", "x": 50, "y": 60, "button": "left"}]


def test_normalize_drag():
    raw_events = [
        {"kind": "mouse_down", "time": 0.00, "x": 10, "y": 20, "button": "left"},
        {"kind": "mouse_move", "time": 0.05, "x": 60, "y": 90},
        {"kind": "mouse_up", "time": 0.10, "x": 80, "y": 120, "button": "left"},
    ]

    actions = normalize_events(raw_events)

    assert actions == [
        {
            "type": "drag",
            "button": "left",
            "start_x": 10,
            "start_y": 20,
            "end_x": 80,
            "end_y": 120,
        }
    ]


def test_normalize_printable_text_and_hotkey():
    raw_events = [
        {"kind": "key_down", "time": 0.00, "key": "h", "char": "h"},
        {"kind": "key_up", "time": 0.01, "key": "h", "char": "h"},
        {"kind": "key_down", "time": 0.05, "key": "i", "char": "i"},
        {"kind": "key_up", "time": 0.06, "key": "i", "char": "i"},
        {"kind": "key_down", "time": 0.50, "key": "ctrl"},
        {"kind": "key_down", "time": 0.55, "key": "s", "char": "s"},
        {"kind": "key_up", "time": 0.56, "key": "s", "char": "s"},
        {"kind": "key_up", "time": 0.60, "key": "ctrl"},
    ]

    actions = normalize_events(raw_events)

    assert actions == [
        {"type": "type_text", "text": "hi"},
        {"type": "wait", "seconds": 0.44},
        {"type": "hotkey", "keys": ["ctrl", "s"]},
    ]


def test_normalize_scroll():
    raw_events = [
        {"kind": "scroll", "time": 0.00, "x": 300, "y": 400, "dx": 0, "dy": -3},
    ]

    actions = normalize_events(raw_events)

    assert actions == [{"type": "scroll", "x": 300, "y": 400, "dx": 0, "dy": -3}]
