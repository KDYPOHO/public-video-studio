import importlib.util
from pathlib import Path
import sys
import os
import subprocess

import pytest


def setup_module_api():
    path = Path(__file__).resolve().parents[1] / "maintenance/setup_local.py"
    assert path.is_file(), "Beginner setup entry point must exist"
    spec = importlib.util.spec_from_file_location("local_setup", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_setup_lock_releases_after_error_and_blocks_second_process(tmp_path):
    setup = setup_module_api()
    with pytest.raises(ValueError):
        with setup.SetupLock(tmp_path):
            with pytest.raises(setup.SetupError, match="실행 중"):
                with setup.SetupLock(tmp_path):
                    pass
            raise ValueError("cancel")
    with setup.SetupLock(tmp_path):
        assert (tmp_path / ".cache/setup.lock").is_file()


@pytest.mark.parametrize("version,valid", [((3, 10), False), ((3, 11), True), ((3, 13), True), ((3, 14), False)])
def test_supported_python_range(version, valid):
    assert setup_module_api().supported_python(version) is valid


def test_prebuilt_zip_setup_uses_root_cwd_relative_paths_and_no_node(tmp_path, monkeypatch):
    setup = setup_module_api()
    root = tmp_path / "한글 공백 설치"
    (root / "app/dist").mkdir(parents=True)
    (root / "app/dist/index.html").write_text("built", encoding="utf-8")
    monkeypatch.setattr(setup, "platform_preflight", lambda: None)
    monkeypatch.setattr(setup, "choose_cpu", lambda force=False: True)
    commands = []

    def run(command, cwd):
        commands.append((command, cwd))
        if "venv" in command:
            target = root / setup.venv_python()
            target.parent.mkdir(parents=True)
            target.write_text("fake executable", encoding="utf-8")

    monkeypatch.setattr(setup, "run_command", run)
    monkeypatch.setattr(setup, "probe", lambda command: "3.12.0")
    setup.install(root)
    assert all(cwd == root for _, cwd in commands)
    assert any("venv" in cmd for cmd, _ in commands)
    assert any("requirements.txt" in cmd for cmd, _ in commands)
    assert any("maintenance/install_local_ai.py" in cmd and "--cpu" in cmd for cmd, _ in commands)
    assert not any("npm" in str(cmd) or "node" in str(cmd) for cmd, _ in commands)
    assert (root / ".cache/setup-state.json").is_file()


def test_missing_dist_requires_node_before_installing_anything(tmp_path, monkeypatch):
    setup = setup_module_api()
    monkeypatch.setattr(setup, "platform_preflight", lambda: None)
    monkeypatch.setattr(setup.shutil, "which", lambda name: None)
    monkeypatch.setattr(setup, "run_command", lambda *args: pytest.fail("No installation before preflight"))
    with pytest.raises(setup.SetupError, match="Node"):
        setup.install(tmp_path)


def test_gpu_selection_requires_working_modern_driver(monkeypatch):
    setup = setup_module_api()
    monkeypatch.setattr(setup.platform, "system", lambda: "Windows")
    monkeypatch.setattr(setup.shutil, "which", lambda name: "nvidia-smi.exe")
    monkeypatch.setattr(setup, "probe", lambda *args: "NVIDIA RTX 4060, 566.36")
    assert setup.choose_cpu() is False
    assert setup.choose_cpu(True) is True
    monkeypatch.setattr(setup, "probe", lambda *args: "NVIDIA GTX, 531.00")
    assert setup.choose_cpu() is True
    monkeypatch.setattr(setup, "probe", lambda *args: "")
    assert setup.choose_cpu() is True


def test_real_child_command_receives_utf8_root_and_failure_is_clear(tmp_path):
    setup = setup_module_api()
    root = tmp_path / "한글 작업"
    root.mkdir()
    setup.run_command(
        [sys.executable, "-c", "from pathlib import Path; Path('확인.txt').write_text('성공', encoding='utf-8')"], root
    )
    assert (root / "확인.txt").read_text(encoding="utf-8") == "성공"
    with pytest.raises(setup.SetupError, match="7"):
        setup.run_command([sys.executable, "-c", "raise SystemExit(7)"], root)


@pytest.mark.parametrize("system", ["Darwin", "Linux"])
def test_unsupported_platform_stops_before_installing(tmp_path, monkeypatch, system):
    setup = setup_module_api()
    monkeypatch.setattr(setup.platform, "system", lambda: system)
    monkeypatch.setattr(setup.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(setup, "run_command", lambda *args: pytest.fail("Unsupported OS must not install"))
    with pytest.raises(setup.SetupError, match="Windows 11 x64"):
        setup.install(tmp_path)
    assert not list(tmp_path.iterdir())


def test_source_checkout_builds_with_node_from_root(tmp_path, monkeypatch):
    setup = setup_module_api()
    monkeypatch.setattr(setup, "platform_preflight", lambda: None)
    monkeypatch.setattr(setup, "choose_cpu", lambda force=False: True)
    monkeypatch.setattr(setup.shutil, "which", lambda name: name)
    monkeypatch.setattr(setup, "probe", lambda command: "v22.12.0")
    commands = []
    monkeypatch.setattr(setup, "run_command", lambda command, cwd: commands.append((command, cwd)))
    setup.install(tmp_path)
    assert (["npm", "--prefix", "app", "ci"], tmp_path) in commands
    assert (["npm", "--prefix", "app", "run", "build"], tmp_path) in commands


def test_interrupt_exit_and_failed_install_keep_cache(tmp_path, monkeypatch, capsys):
    setup = setup_module_api()

    def interrupt(**kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(setup, "install", interrupt)
    assert setup.main([]) == 130
    assert "취소" in capsys.readouterr().out
    setup = setup_module_api()
    (tmp_path / "app/dist").mkdir(parents=True)
    (tmp_path / "app/dist/index.html").write_text("built")
    (tmp_path / "models").mkdir()
    model = tmp_path / "models/completed.bin"
    model.write_bytes(b"keep")
    monkeypatch.setattr(setup, "platform_preflight", lambda: None)
    monkeypatch.setattr(setup, "choose_cpu", lambda force=False: True)

    def fail(*args):
        raise setup.SetupError("중단")

    monkeypatch.setattr(setup, "run_command", fail)
    with pytest.raises(setup.SetupError):
        setup.install(tmp_path)
    assert model.read_bytes() == b"keep"
    with setup.SetupLock(tmp_path):
        pass


@pytest.mark.skipif(os.name != "nt", reason="Windows bootstrap")
def test_windows_bootstrap_without_python_shows_install_help(tmp_path):
    root = Path(__file__).resolve().parents[1]
    script = tmp_path / "처음설치.cmd"
    script.write_bytes((root / script.name).read_bytes())
    system32 = Path(os.environ["SystemRoot"]) / "System32"
    env = {**os.environ, "PATH": str(system32), "STUDIO_SETUP_NO_PAUSE": "1"}
    result = subprocess.run(
        [str(system32 / "cmd.exe"), "/c", str(script)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    assert result.returncode == 1
    assert "python.org/downloads/windows" in result.stdout
    assert "Add Python to PATH" in result.stdout


def test_real_interrupted_venv_without_pip_recovers_offline(tmp_path, monkeypatch):
    setup = setup_module_api()
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(tmp_path / ".venv")], check=True)
    python = str(tmp_path / setup.venv_python())
    assert subprocess.run([python, "-m", "pip", "--version"], capture_output=True).returncode != 0
    (tmp_path / "app/dist").mkdir(parents=True)
    (tmp_path / "app/dist/index.html").write_text("built")
    (tmp_path / "requirements.txt").write_text("")
    monkeypatch.setattr(setup, "platform_preflight", lambda: None)
    monkeypatch.setattr(setup, "choose_cpu", lambda force=False: True)
    real_run, commands = setup.run_command, []

    def run(command, cwd):
        commands.append(command)
        if "maintenance/install_local_ai.py" in command:
            return  # External model download boundary only.
        if "pip" in command and "install" in command:
            command = [*command, "--no-index", "--disable-pip-version-check"]
        real_run(command, cwd)

    monkeypatch.setattr(setup, "run_command", run)
    setup.install(tmp_path)
    assert subprocess.run([python, "-m", "pip", "--version"], capture_output=True).returncode == 0
    assert any("ensurepip" in command for command in commands)
    assert any("maintenance/install_local_ai.py" in command for command in commands)


def test_failed_pip_recovery_explains_fresh_folder_instead_of_endless_retry(tmp_path, monkeypatch):
    setup = setup_module_api()
    (tmp_path / "app/dist").mkdir(parents=True)
    (tmp_path / "app/dist/index.html").write_text("built")
    python = tmp_path / setup.venv_python()
    python.parent.mkdir(parents=True)
    python.write_text("fake")
    monkeypatch.setattr(setup, "platform_preflight", lambda: None)
    monkeypatch.setattr(setup, "choose_cpu", lambda force=False: True)
    monkeypatch.setattr(setup, "probe", lambda command: "" if "pip" in command else "3.12.0")
    commands = []

    def run(command, cwd):
        commands.append(command)
        raise setup.SetupError("No module named ensurepip")

    monkeypatch.setattr(setup, "run_command", run)
    with pytest.raises(setup.SetupError, match="새 폴더"):
        setup.install(tmp_path)
    assert "ensurepip" in commands[0]
    assert not any("requirements.txt" in command for command in commands)
