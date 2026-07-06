from datetime import datetime, timezone, timedelta

from recorder.recorder import DesktopRecorder


def test_build_recording_returns_metadata_and_normalized_actions():
    recorder = DesktopRecorder(
        screen_provider=lambda: (1920, 1080),
        now_provider=lambda: datetime(2026, 5, 18, 17, 0, tzinfo=timezone(timedelta(hours=8))),
    )
    recorder.raw_events = [
        {"kind": "mouse_down", "time": 0.00, "x": 100, "y": 200, "button": "left"},
        {"kind": "mouse_up", "time": 0.05, "x": 100, "y": 200, "button": "left"},
        {"kind": "key_down", "time": 0.20, "key": "a", "char": "a"},
        {"kind": "key_up", "time": 0.21, "key": "a", "char": "a"},
    ]

    recording = recorder.build_recording()

    assert recording == {
        "version": 1,
        "created_at": "2026-05-18T17:00:00+08:00",
        "screen": {"width": 1920, "height": 1080},
        "actions": [
            {"type": "click", "x": 100, "y": 200, "button": "left"},
            {"type": "type_text", "text": "a"},
        ],
    }


def test_clear_discards_recorded_events():
    recorder = DesktopRecorder(screen_provider=lambda: (800, 600))
    recorder.raw_events = [{"kind": "scroll", "time": 0.00, "x": 10, "y": 20, "dx": 0, "dy": -1}]

    recorder.clear()

    assert recorder.raw_events == []


def test_stop_hotkey_invokes_callback_without_recording_event():
    triggered = []
    recorder = DesktopRecorder(
        screen_provider=lambda: (800, 600),
        stop_callback=lambda: triggered.append("stopped"),
        stop_hotkey="f8",
    )

    class FakeKey:
        name = "f8"
        char = None

    recorder._on_key_press(FakeKey())

    assert triggered == ["stopped"]
    assert recorder.raw_events == []
