from pathlib import Path

from recorder.script_runner import build_python_command, run_python_script


def test_build_python_command_uses_current_interpreter_by_default():
    command = build_python_command(Path("G:/workspace/Python/desktop_recorder/generated/test.py"))

    assert command[0]
    assert command[1].endswith("test.py")


def test_run_python_script_uses_injected_popen_factory(tmp_path):
    calls = []

    def fake_popen(command, cwd=None):
        calls.append((command, cwd))
        return "process"

    script_path = tmp_path / "playback.py"
    script_path.write_text("print('ok')", encoding="utf-8")

    result = run_python_script(script_path, popen_factory=fake_popen)

    assert result == "process"
    assert calls == [([build_python_command(script_path)[0], str(script_path)], str(script_path.parent))]
