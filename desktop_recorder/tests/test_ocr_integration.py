from pathlib import Path
from types import SimpleNamespace

from recorder.ocr_integration import (
    build_langtool_command,
    build_incremental_ocr_command,
    build_langtool_qa_command,
    create_ocr_run_paths,
    run_incremental_langtool_ocr,
    run_langtool_ocr,
    run_langtool_qa,
    screenshot_path_for_action,
)


def test_create_ocr_run_paths_creates_expected_folders(tmp_path):
    paths = create_ocr_run_paths(tmp_path, run_name="sample")

    assert paths.run_dir == tmp_path / "sample"
    assert paths.screenshots_dir.is_dir()
    assert paths.output_dir.is_dir()


def test_screenshot_path_for_action_uses_step_and_type(tmp_path):
    path = screenshot_path_for_action(tmp_path, 4, {"type": "type_text"})

    assert path == tmp_path / "step_004_type_text.png"


def test_build_langtool_command_passes_input_output_and_language():
    command = build_langtool_command(
        langtool_root=Path("D:/LangTool/LangTool"),
        input_dir=Path("D:/shots"),
        output_dir=Path("D:/out"),
        language="es",
        preprocess=True,
        fast_detection=True,
        enable_mkldnn=True,
        cpu_threads=10,
    )

    assert command[:2] == [
        "D:\\LangTool\\LangTool\\.venv\\Scripts\\python.exe",
        "D:\\LangTool\\LangTool\\batch_ocr.py",
    ]
    assert "-FastDet" in command
    assert "-Preprocess" in command
    assert "-EnableMkldnn" in command
    assert command[command.index("-CpuThreads") + 1] == "10"
    assert "-Input" in command
    assert "-Output" in command
    assert "-Lang" in command


def test_build_incremental_ocr_command_uses_langtool_python():
    command = build_incremental_ocr_command(
        langtool_root=Path("D:/LangTool/LangTool"),
        input_dir=Path("D:/shots"),
        output_dir=Path("D:/out"),
        language="es",
        checkpoint_every=3,
    )

    assert command[0] == "D:\\LangTool\\LangTool\\.venv\\Scripts\\python.exe"
    assert "--checkpoint-every" in command
    assert "3" in command


def test_run_langtool_ocr_uses_injected_runner(tmp_path):
    langtool_root = tmp_path / "LangTool"
    python_dir = langtool_root / ".venv" / "Scripts"
    python_dir.mkdir(parents=True)
    (python_dir / "python.exe").write_text("", encoding="utf-8")
    (langtool_root / "batch_ocr.py").write_text("", encoding="utf-8")
    input_dir = tmp_path / "shots"
    input_dir.mkdir()
    calls = []

    def fake_run(command, cwd=None, capture_output=None, text=None, env=None):
        calls.append((command, cwd, capture_output, text, env))
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    result = run_langtool_ocr(
        langtool_root=langtool_root,
        input_dir=input_dir,
        output_dir=tmp_path / "out",
        runner=fake_run,
    )

    assert result.succeeded
    assert result.stdout == "ok"
    assert calls[0][1] == str(langtool_root)
    assert calls[0][0][0] == str(python_dir / "python.exe")
    assert calls[0][4]["HOME"] == str(langtool_root / ".home")
    assert calls[0][4]["USERPROFILE"] == str(langtool_root / ".home")
    assert calls[0][4]["PADDLE_PDX_CACHE_HOME"] == str(langtool_root / ".paddlex-cache")
    assert calls[0][4]["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] == "True"
    assert calls[0][4]["PYTHONPATH"] == str(langtool_root)


def test_run_incremental_langtool_ocr_uses_injected_runner(tmp_path):
    langtool_root = tmp_path / "LangTool"
    python_dir = langtool_root / ".venv" / "Scripts"
    python_dir.mkdir(parents=True)
    (python_dir / "python.exe").write_text("", encoding="utf-8")
    input_dir = tmp_path / "shots"
    input_dir.mkdir()
    calls = []

    def fake_run(command, cwd=None, capture_output=None, text=None, env=None):
        calls.append((command, cwd, capture_output, text, env))
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    result = run_incremental_langtool_ocr(
        langtool_root=langtool_root,
        input_dir=input_dir,
        output_dir=tmp_path / "out",
        runner=fake_run,
    )

    assert result.succeeded
    assert calls[0][0][0] == str(python_dir / "python.exe")
    assert calls[0][4]["PYTHONPATH"] == str(langtool_root)


def test_build_langtool_qa_command_includes_optional_inputs():
    command = build_langtool_qa_command(
        langtool_root=Path("D:/LangTool/LangTool"),
        ocr_dir=Path("D:/ocr"),
        translations_path=Path("D:/translations.xlsx"),
        output_path=Path("D:/report.xlsx"),
        target_language="tr",
        screenshots_dir=Path("D:/shots"),
        baseline_ocr_dir=Path("D:/baseline"),
        manual_review_path=Path("D:/manual.xlsx"),
        manual_pass_rules_path=Path("D:/pass.xlsx"),
        max_crops=3000,
        annotate_low_risk=True,
    )

    assert command[:2] == [
        "D:\\LangTool\\LangTool\\.venv\\Scripts\\python.exe",
        "D:\\LangTool\\LangTool\\qa_ocr_report.py",
    ]
    assert command[command.index("--ocr-dir") + 1] == "D:\\ocr"
    assert command[command.index("--translations") + 1] == "D:\\translations.xlsx"
    assert command[command.index("--target-lang") + 1] == "tr"
    assert command[command.index("--screenshots") + 1] == "D:\\shots"
    assert command[command.index("--baseline-ocr-dir") + 1] == "D:\\baseline"
    assert command[command.index("--manual-review") + 1] == "D:\\manual.xlsx"
    assert command[command.index("--manual-pass-rules") + 1] == "D:\\pass.xlsx"
    assert command[command.index("--max-crops") + 1] == "3000"
    assert "--annotate-low-risk" in command


def test_run_langtool_qa_uses_injected_runner(tmp_path):
    langtool_root = tmp_path / "LangTool"
    python_dir = langtool_root / ".venv" / "Scripts"
    python_dir.mkdir(parents=True)
    (python_dir / "python.exe").write_text("", encoding="utf-8")
    (langtool_root / "qa_ocr_report.py").write_text("", encoding="utf-8")
    ocr_dir = tmp_path / "ocr"
    ocr_dir.mkdir()
    translations_path = tmp_path / "translations.xlsx"
    translations_path.write_text("", encoding="utf-8")
    calls = []

    def fake_run(command, cwd=None, capture_output=None, text=None, env=None):
        calls.append((command, cwd, capture_output, text, env))
        return SimpleNamespace(returncode=0, stdout="qa ok", stderr="")

    result = run_langtool_qa(
        langtool_root=langtool_root,
        ocr_dir=ocr_dir,
        translations_path=translations_path,
        output_path=tmp_path / "out" / "qa_report.xlsx",
        runner=fake_run,
    )

    assert result.succeeded
    assert result.stdout == "qa ok"
    assert calls[0][1] == str(langtool_root)
    assert calls[0][0][0] == str(python_dir / "python.exe")
    assert calls[0][4]["PYTHONPATH"] == str(langtool_root)
