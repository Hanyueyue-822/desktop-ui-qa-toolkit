from pathlib import Path

from recorder.replay_ui_dump_capture import run_replay_ui_dump_capture


class FakeSession:
    instances = []

    def __init__(
        self,
        *,
        run_dir,
        dump_dir,
        controller=None,
        screenshot_func=None,
        sleep_func=None,
        capture_action_types=None,
    ):
        self.run_dir = Path(run_dir)
        self.dump_dir = Path(dump_dir)
        self.controller = controller
        self.screenshot_func = screenshot_func
        self.sleep_func = sleep_func
        self.capture_action_types = set(capture_action_types or [])
        self.captured = []
        self.finish_calls = []
        FakeSession.instances.append(self)

    def capture_after_action(self, index, action):
        if action.get("type") in self.capture_action_types:
            self.captured.append((index, action.get("type")))

    def finish(self, *, translation_table_path=None, translation_csv_path=None):
        self.finish_calls.append(
            {
                "translation_table_path": translation_table_path,
                "translation_csv_path": translation_csv_path,
            }
        )
        return {
            "constraints_json": self.run_dir / "constraints.json",
            "constraints_csv": self.run_dir / "constraints.csv",
            "key_summary_csv": self.run_dir / "key_summary.csv",
            "translation_review_csv": None,
            "manifest": self.run_dir / "manifest.json",
        }


def test_run_replay_ui_dump_capture_skips_wait_actions(tmp_path):
    FakeSession.instances.clear()
    playback_calls = []

    def fake_playback(actions, sleep_func=None, after_action=None, should_stop=None):
        playback_calls.append(
            {
                "actions": list(actions),
                "sleep_func": sleep_func,
                "should_stop": should_stop,
            }
        )
        for index, action in enumerate(actions, start=1):
            if should_stop and should_stop():
                break
            after_action(index, action)

    outputs = run_replay_ui_dump_capture(
        [
            {"type": "click"},
            {"type": "wait"},
            {"type": "type_text"},
        ],
        tmp_path / "run",
        translation_table_path=tmp_path / "translation.xlsx",
        sleep_func=lambda _: None,
        should_stop=lambda: False,
        playback_func=fake_playback,
        session_factory=FakeSession,
    )

    session = FakeSession.instances[-1]
    assert session.capture_action_types == {"click", "type_text"}
    assert session.captured == [(1, "click"), (3, "type_text")]
    assert session.finish_calls == [
        {
            "translation_table_path": tmp_path / "translation.xlsx",
            "translation_csv_path": None,
        }
    ]
    assert outputs["manifest"] == tmp_path / "run" / "manifest.json"
    assert len(playback_calls) == 1
    assert playback_calls[0]["actions"][1]["type"] == "wait"


def test_run_replay_ui_dump_capture_stops_before_later_actions(tmp_path):
    FakeSession.instances.clear()
    stop_state = {"value": False}

    def should_stop():
        return stop_state["value"]

    def fake_playback(actions, sleep_func=None, after_action=None, should_stop=None):
        for index, action in enumerate(actions, start=1):
            if index == 2:
                stop_state["value"] = True
            if should_stop and should_stop():
                break
            after_action(index, action)

    run_replay_ui_dump_capture(
        [
            {"type": "click"},
            {"type": "type_text"},
            {"type": "hotkey"},
        ],
        tmp_path / "run",
        sleep_func=lambda _: None,
        should_stop=should_stop,
        playback_func=fake_playback,
        session_factory=FakeSession,
    )

    session = FakeSession.instances[-1]
    assert session.captured == [(1, "click")]
