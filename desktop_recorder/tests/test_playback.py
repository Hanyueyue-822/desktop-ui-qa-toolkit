from recorder.playback import playback_actions


class FakeController:
    def __init__(self):
        self.calls = []

    def click(self, x, y, button="left"):
        self.calls.append(("click", x, y, button))

    def doubleClick(self, x, y, button="left"):
        self.calls.append(("doubleClick", x, y, button))

    def moveTo(self, x, y):
        self.calls.append(("moveTo", x, y))

    def scroll(self, amount):
        self.calls.append(("scroll", amount))

    def dragTo(self, x, y, button="left"):
        self.calls.append(("dragTo", x, y, button))

    def write(self, text, interval=0.02):
        self.calls.append(("write", text, interval))

    def hotkey(self, *keys):
        self.calls.append(("hotkey", list(keys)))


def test_playback_actions_maps_actions_to_controller_calls():
    controller = FakeController()
    sleeps = []
    actions = [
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
    ]

    playback_actions(actions, controller=controller, sleep_func=sleeps.append)

    assert controller.calls == [
        ("click", 100, 200, "left"),
        ("click", 130, 240, "right"),
        ("doubleClick", 180, 260, "left"),
        ("moveTo", 300, 400),
        ("scroll", -3),
        ("moveTo", 10, 20),
        ("dragTo", 50, 80, "left"),
        ("write", "hello", 0.02),
        ("hotkey", ["ctrl", "s"]),
    ]
    assert sleeps == [0.75]


def test_playback_actions_skips_disabled_steps():
    controller = FakeController()

    playback_actions(
        [
            {"type": "click", "x": 1, "y": 2, "button": "left", "enabled": False},
            {"type": "type_text", "text": "ok"},
        ],
        controller=controller,
        sleep_func=lambda _: None,
    )

    assert controller.calls == [("write", "ok", 0.02)]


def test_playback_actions_calls_after_action_for_enabled_steps():
    controller = FakeController()
    observed = []

    playback_actions(
        [
            {"type": "click", "x": 1, "y": 2, "button": "left"},
            {"type": "click", "x": 3, "y": 4, "button": "left", "enabled": False},
            {"type": "wait", "seconds": 0.25},
        ],
        controller=controller,
        sleep_func=lambda _: None,
        after_action=lambda index, action: observed.append((index, action["type"])),
    )

    assert observed == [(1, "click"), (2, "wait")]


def test_playback_actions_stops_before_next_step_when_requested():
    controller = FakeController()
    calls = {"count": 0}

    def should_stop():
        calls["count"] += 1
        return calls["count"] > 2

    playback_actions(
        [
            {"type": "click", "x": 1, "y": 2, "button": "left"},
            {"type": "click", "x": 3, "y": 4, "button": "left"},
        ],
        controller=controller,
        sleep_func=lambda _: None,
        should_stop=should_stop,
    )

    assert controller.calls == [("click", 1, 2, "left")]
