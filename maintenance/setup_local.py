"""Beginner setup: standard library only; no administrator or policy changes."""

import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


class SetupError(RuntimeError):
    pass


def supported_python(version):
    return (3, 11) <= tuple(version[:2]) <= (3, 13)


class SetupLock:
    def __init__(self, root):
        self.path = Path(root) / ".cache/setup.lock"
        self.file = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open("a+b")
        self.file.seek(0, 2)
        if self.file.tell() == 0:
            self.file.write(b"0")
            self.file.flush()
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            self.file.close()
            raise SetupError("다른 설치 창이 실행 중입니다. 그 창이 끝난 뒤 다시 여세요.") from error
        return self

    def __exit__(self, *args):
        self.file.close()  # OS lock is also released after an interrupted/killed installer.


def probe(command):
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=15)
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def platform_preflight():
    system, machine = platform.system(), platform.machine().lower()
    if system == "Windows":
        if machine not in {"amd64", "x86_64"} or sys.maxsize <= 2**32:
            raise SetupError("이 설치 파일은 Windows x64용입니다. ARM Windows는 아직 지원하지 않습니다.")
    elif system == "Darwin":
        if machine != "arm64":
            raise SetupError("Mac은 Apple Silicon용입니다. Intel Mac·Rosetta 터미널에서는 설치를 멈춥니다.")
        if int(platform.mac_ver()[0].split(".")[0] or 0) < 15:
            raise SetupError("Mac 설치 대상은 macOS 15 이상입니다. 운영체제 버전을 확인하세요.")
        if not shutil.which("brew"):
            raise SetupError(
                "Homebrew가 필요합니다. https://brew.sh 에서 설치 안내를 확인한 뒤\n"
                "터미널에서 brew install python@3.12 whisper-cpp 를 실행하세요."
            )
        if not shutil.which("whisper-cli"):
            raise SetupError("음성 도구가 필요합니다. 터미널에서 brew install whisper-cpp 를 실행한 뒤 다시 여세요.")
    else:
        raise SetupError("설치 도우미는 Windows x64와 Apple Silicon macOS 15 이상용입니다.")


def choose_cpu(force=False):
    if force:
        return True
    if platform.system() != "Windows":
        return False
    tool = shutil.which("nvidia-smi")
    output = probe([tool, "--query-gpu=name,driver_version", "--format=csv,noheader"]) if tool else ""
    # CUDA 12.4 on Windows requires driver 551.61 or newer.
    for line in output.splitlines():
        match = re.search(r"NVIDIA.+,\s*(\d+)\.(\d+)", line, re.I)
        if match and tuple(map(int, match.groups())) >= (551, 61):
            return False
    return True


def venv_python():
    return ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"


def frontend_tools(root):
    if (root / "app/dist/index.html").is_file():
        return None
    node, npm = shutil.which("node"), shutil.which("npm")
    version = probe([node, "--version"]) if node else ""
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", version)
    if not node or not npm or not match or tuple(map(int, match.groups())) < (22, 12, 0):
        raise SetupError(
            "화면이 미리 만들어진 사용용 ZIP을 받으면 Node.js가 필요 없습니다.\n"
            "소스 코드로 설치하려면 Node.js 22.12 이상을 https://nodejs.org 에서 설치하고 다시 여세요."
        )
    return npm


def run_command(command, cwd):
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
    options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    try:
        process = subprocess.Popen(command, cwd=cwd, env=env, **options)
    except OSError as error:
        raise SetupError(f"필요한 도구를 실행하지 못했습니다: {command[0]}\n자세히: {error}") from error
    try:
        code = process.wait()
    except KeyboardInterrupt:
        try:
            if os.name == "nt":
                process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], cwd=cwd, capture_output=True)
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        raise
    if code:
        raise SetupError(
            f"설치 단계가 완료되지 않았습니다 (종료 코드 {code}).\n"
            "인터넷 연결과 남은 저장 공간을 확인하고 처음설치를 다시 여세요.\n"
            f"자세히: {' '.join(map(str, command))}"
        )


def install(root=ROOT, force_cpu=False, check=False):
    root = Path(root).resolve()
    if not supported_python(sys.version_info):
        raise SetupError("Python 3.11~3.13이 필요합니다. Python 3.12 설치 후 다시 여세요.")
    platform_preflight()
    npm = frontend_tools(root)
    cpu = choose_cpu(force_cpu)
    backend = "CPU (속도는 느릴 수 있습니다)" if cpu else ("NVIDIA CUDA 12.4" if os.name == "nt" else "Apple Metal")
    print(f"공공영상 제작소 0.1 · 처음 설치\nPython {platform.python_version()} · {backend}", flush=True)
    print(
        "처음 한 번 모델 약 3GB와 실행 도구를 다운로드합니다. 인터넷과 충분한 저장 공간이 필요합니다.\n"
        "Ctrl+C로 취소할 수 있습니다. 다시 열면 완료된 파일·다운로드 캐시를 확인해 이어서 설치합니다.\n"
        "재실행할 때도 공식 파일 확인을 위한 인터넷 연결이 필요합니다.",
        flush=True,
    )
    if check:
        print("설치 전 확인 완료. 파일을 설치하거나 변경하지 않았습니다.", flush=True)
        return
    with SetupLock(root):
        state = root / ".cache/setup-state.json"

        def stage(name):
            print(f"\n{name}", flush=True)
            state.write_text(
                json.dumps({"stage": name, "backend": backend}, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        python = venv_python()
        stage("1/4 · 이 폴더 전용 실행 환경 준비")
        if not (root / python).is_file():
            run_command([sys.executable, "-X", "utf8", "-m", "venv", ".venv"], root)
        else:
            version = probe([str(root / python), "-c", "import platform; print(platform.python_version())"])
            parts = version.split(".")
            if (
                len(parts) < 2
                or not all(x.isdigit() for x in parts[:2])
                or not supported_python(tuple(map(int, parts[:2])))
            ):
                raise SetupError(
                    "기존 .venv 실행 환경이 호환되지 않습니다. 사용용 ZIP을 새 폴더에 풀어 다시 설치하세요. 원본 폴더는 보존하세요."
                )
        # Windows resolves executable paths before applying child cwd; use an absolute executable.
        python = str(root / python)
        if not probe([python, "-X", "utf8", "-m", "pip", "--version"]):
            stage("1/4 · 중단된 환경의 패키지 설치 도구 복구")
            recovery_help = (
                "패키지 설치 도구(pip)를 복구하지 못했습니다. Python 설치를 복구하거나 다시 설치한 뒤, "
                "사용용 ZIP을 새 폴더에 풀어 처음설치를 실행하세요. 기존 원본 폴더는 보존하세요."
            )
            try:
                # ensurepip uses wheels bundled with Python; no network is needed for this recovery.
                run_command([python, "-X", "utf8", "-m", "ensurepip", "--upgrade"], root)
            except (SetupError, OSError) as error:
                raise SetupError(f"{recovery_help}\n자세히: {error}") from error
            if not probe([python, "-X", "utf8", "-m", "pip", "--version"]):
                raise SetupError(recovery_help)
        stage("2/4 · 영상 제작 프로그램 설치")
        run_command([python, "-X", "utf8", "-m", "pip", "install", "-r", "requirements.txt"], root)
        stage("3/4 · 화면 준비")
        if npm:
            run_command([npm, "--prefix", "app", "ci"], root)
            run_command([npm, "--prefix", "app", "run", "build"], root)
        else:
            print("사용용 ZIP의 완성된 화면을 사용합니다. Node.js 설치가 필요 없습니다.", flush=True)
        stage("4/4 · 음성·편집 AI와 화면 글자 도구 설치")
        command = [python, "-X", "utf8", "maintenance/install_local_ai.py"]
        if cpu:
            command.append("--cpu")
        run_command(command, root)
        stage("설치 완료")
        print(
            "\nWindows: 실행.cmd를 두 번 누르세요.\nMac: 이 폴더의 터미널에서 ./start.sh 를 실행하세요.\n"
            "화면에서 ① 영상 선택 → ② 올리고 자동 제작 → ③ 검수본 다운로드 순서로 사용합니다.",
            flush=True,
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", action="store_true", help="NVIDIA 대신 Windows CPU 도구 설치")
    parser.add_argument("--check", action="store_true", help="설치 전 환경만 확인하며 변경·다운로드하지 않음")
    args = parser.parse_args(argv)
    try:
        install(force_cpu=args.cpu, check=args.check)
        return 0
    except KeyboardInterrupt:
        print(
            "\n설치를 취소했습니다. 원본·완료 파일·캐시는 보존했습니다. 처음설치를 다시 열어 계속할 수 있습니다.",
            flush=True,
        )
        return 130
    except (SetupError, OSError) as error:
        print(
            f"\n설치를 멈췄습니다.\n{error}\n"
            "CUDA 관련 문제라면 처음설치.cmd --cpu 로 CPU 설치를 선택할 수 있습니다.\n"
            "자세한 안내: docs/설치및사용.md",
            file=sys.stderr,
            flush=True,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
