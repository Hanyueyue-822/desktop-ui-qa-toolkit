from __future__ import annotations

from pathlib import Path
import time
from typing import Any, Callable

from recorder.playback import playback_actions
from ui_constraints.wpf_constraints import DEFAULT_DUMP_DIR, WpfConstraintCaptureSession


def run_replay_ui_dump_capture(
    actions: list[dict[str, Any]],
    run_dir: str | Path,
    *,
    translation_table_path: str | Path | None = None,
    dump_dir: str | Path = DEFAULT_DUMP_DIR,
    controller: Any | None = None,
    screenshot_func: Any | None = None,
    sleep_func: Callable[[float], None] = time.sleep,
    should_stop: Callable[[], bool] | None = None,
    playback_func=playback_actions,
    session_factory=WpfConstraintCaptureSession,
) -> dict[str, Path | None]:
    run_dir = Path(run_dir)
    capture_action_types = _capture_action_types(actions)
    session = session_factory(
        run_dir=run_dir,
        dump_dir=dump_dir,
        controller=controller,
        screenshot_func=screenshot_func,
        sleep_func=sleep_func,
        capture_action_types=capture_action_types,
    )
    if should_stop is None:
        should_stop = lambda: False

    playback_func(
        actions,
        sleep_func=sleep_func,
        after_action=session.capture_after_action,
        should_stop=should_stop,
    )
    return session.finish(translation_table_path=translation_table_path)


def _capture_action_types(actions: list[dict[str, Any]]) -> set[str]:
    capture_types: set[str] = set()
    for action in actions:
        action_type = action.get("type")
        if not action_type or action_type == "wait":
            continue
        capture_types.add(str(action_type))
    return capture_types
