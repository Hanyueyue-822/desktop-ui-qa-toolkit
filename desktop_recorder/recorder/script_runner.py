from pathlib import Path
import subprocess
import sys


def build_python_command(script_path, python_executable=None):
    interpreter = python_executable or sys.executable
    return [interpreter, str(Path(script_path))]


def run_python_script(script_path, python_executable=None, popen_factory=None):
    script_path = Path(script_path)
    popen = popen_factory or subprocess.Popen
    command = build_python_command(script_path, python_executable=python_executable)
    return popen(command, cwd=str(script_path.parent))
