from recorder.diagnostics import format_raw_event_summary, summarize_raw_events


def test_summarize_raw_events_counts_actionable_events():
    raw_events = [
        {"kind": "mouse_move"},
        {"kind": "mouse_down"},
        {"kind": "mouse_up"},
        {"kind": "key_down"},
        {"kind": "key_up"},
        {"kind": "scroll"},
    ]

    summary = summarize_raw_events(raw_events)

    assert summary["total"] == 6
    assert summary["actionable"] == 5
    assert summary["counts"]["mouse_move"] == 1


def test_format_raw_event_summary_is_compact():
    raw_events = [
        {"kind": "mouse_move"},
        {"kind": "mouse_move"},
        {"kind": "mouse_down"},
        {"kind": "mouse_up"},
    ]

    assert format_raw_event_summary(raw_events) == "raw: 4, down/up: 1/1, keys: 0/0, scroll: 0, move: 2"
