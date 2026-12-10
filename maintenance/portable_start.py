"""Start the self-contained Windows app; models stay in this application folder."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sys
import threading
import urllib.request
import zipfile

from maintenance import install_local_ai as installer
from maintenance.setup_local import SetupLock, choose_cpu, platform_preflight

ROOT = Path(__file__).resolve().parents[1]


def configure_ffmpeg(root=ROOT):
    binary = root / 'runtime/ffmpeg/ffmpeg.exe'
    if binary.is_file():
        os.environ['IMAGEIO_FFMPEG_EXE'] = str(binary)
    return binary


def ensure_ffmpeg(root=ROOT):
    metadata = json.loads((root / 'maintenance/ffmpeg-runtime.json').read_text(encoding='utf-8'))
    target = root / 'runtime/ffmpeg/ffmpeg.exe'
    if target.is_file():
        try:
            installer.verify_sha256(target, metadata['binary_sha256'])
            configure_ffmpeg(root)
            return
        except ValueError:
            pass
    print('영상 처리 도구를 준비합니다. 첫 실행에만 다운로드합니다.', flush=True)
    wheel = root / 'runtime/downloads' / metadata['filename']
    installer.download(metadata['url'], wheel, metadata['sha256'])
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix('.part')
    with zipfile.ZipFile(wheel) as archive:
        # Read one pinned member, never extract arbitrary archive paths.
        with archive.open(metadata['member']) as source, temporary.open('wb') as output:
            while chunk := source.read(1024 * 1024):
                output.write(chunk)
    installer.verify_sha256(temporary, metadata['binary_sha256'])
    os.replace(temporary, target)
    configure_ffmpeg(root)


def ready():
    from studio import adapters, ocr
    models = adapters.installation()
    return all(models[name]['ready'] for name in ['asr', 'llm']) and ocr.ready()


def check():
    platform_preflight()
    import fastapi
    import numpy
    import tesserocr
    import uvicorn
    from PIL import Image
    from studio import VERSION, media
    assert fastapi and numpy and uvicorn and Image
    if not (ROOT / 'app/dist/index.html').is_file():
        raise RuntimeError('화면 파일이 없습니다. Windows 앱 ZIP의 압축을 모두 풀어 주세요.')
    if not media.font_path():
        raise RuntimeError('Windows 한글 글꼴을 찾지 못했습니다.')
    configure_ffmpeg()
    print(json.dumps({
        'version': VERSION, 'python': sys.version.split()[0],
        'bundled_python': Path(sys.executable).resolve().is_relative_to(ROOT / 'runtime/python'),
        'ocr_runtime': tesserocr.tesseract_version().splitlines()[0],
        'ai_ready': ready(), 'external_inference': False,
    }, ensure_ascii=False), flush=True)


@contextmanager
def instance_lock(root=ROOT):
    import msvcrt
    path = root / '.cache/portable.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        handle.seek(0, 2)
        if not handle.tell():
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise RuntimeError('이미 준비 또는 실행 중인 앱 창을 확인해 주세요.') from error
        yield


def existing_instance(root=ROOT):
    try:
        record = json.loads((root / '.cache/portable-instance.json').read_text(encoding='utf-8'))
        port, nonce = record['port'], record['nonce']
        if type(port) is not int or not 1024 <= port <= 65535 or not re.fullmatch(r'[a-f0-9]{48}', nonce):
            return None
        url = f'http://127.0.0.1:{port}'
        # Proxy settings must never redirect a loopback instance check to an external server.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f'{url}/launcher/{nonce}', timeout=1) as response:
            result = json.load(response)
        return url + '/' if result == {'instance': nonce} else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def server_socket():
    for port in range(8765, 8796):
        candidate = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            candidate.bind(('127.0.0.1', port))
            candidate.listen(128)
            return candidate, port
        except OSError:
            candidate.close()
    raise RuntimeError('사용 가능한 로컬 포트가 없습니다. 다른 제작소 창을 확인해 주세요.')


def serve():
    import uvicorn
    from studio.api import create_app
    from studio.store import atomic_json
    nonce = secrets.token_hex(24)
    app = create_app()

    @app.get('/launcher/' + nonce)
    def identity():
        return {'instance': nonce}

    listener, port = server_socket()
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, access_log=False))
    stop = threading.Event()

    def announce():
        while not stop.wait(0.1):
            if server.started:
                atomic_json(ROOT / '.cache/portable-instance.json', {'port': port, 'nonce': nonce})
                print(f'STUDIO_READY http://127.0.0.1:{port}/', flush=True)
                return

    monitor = threading.Thread(target=announce, daemon=True)
    monitor.start()
    try:
        server.run(sockets=[listener])
    finally:
        stop.set()
        monitor.join(timeout=2)
        listener.close()
        (ROOT / '.cache/portable-instance.json').unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description='공공영상 제작소 Windows 앱 시작')
    parser.add_argument('--check', action='store_true', help='추가 설치 없이 포함된 실행 환경 확인')
    parser.add_argument('--prepare-only', action='store_true', help='첫 실행 준비만 진행')
    parser.add_argument('--cpu', action='store_true', help='CPU 실행 도구 선택')
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    platform_preflight()
    if args.check:
        check()
        return 0
    existing = existing_instance()
    if existing and not args.prepare_only:
        print('STUDIO_EXISTING ' + existing, flush=True)
        return 0
    with instance_lock():
        check()
        with SetupLock(ROOT):
            ensure_ffmpeg()
            from maintenance.vc_runtime import ensure as ensure_vc
            ensure_vc(ROOT)
            if not ready():
                print('처음 실행 준비 · AI 모델과 도구를 자동으로 내려받습니다. 인터넷이 필요합니다.', flush=True)
                print('이 PC 폴더 안에만 저장합니다. 영상과 문서는 전송하지 않습니다.', flush=True)
                installer.install(cpu=choose_cpu(args.cpu))
            if not ready():
                raise RuntimeError('AI 준비를 완료하지 못했습니다. 연결과 저장 공간을 확인하고 다시 실행하세요.')
        if args.prepare_only:
            print('준비 완료. 공공영상 제작소 아이콘을 열면 됩니다.', flush=True)
            return 0
        serve()
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print('준비를 중단했습니다. 원본과 완료된 다운로드는 보존했습니다.', flush=True)
        raise SystemExit(130)
    except Exception as error:
        print(f'실행을 완료하지 못했습니다: {error}', file=sys.stderr, flush=True)
        raise SystemExit(1)
