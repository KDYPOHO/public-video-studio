"""Explicit, reproducible local-AI setup. Never receives project media or documents."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import platform
import shutil
import stat
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USER_AGENT = 'PublicVideoStudio/0.1 (local setup)'
WHISPER_TAG = 'b5907'
LLAMA_TAG = 'b13132'


def install_ocr():
    """Fetch only official language data, verifying Git's content hash before use."""
    repo = 'tesseract-ocr/tessdata_fast'
    commit = fetch_json(f'https://api.github.com/repos/{repo}/commits/main')['sha']
    target = ROOT / 'models/tessdata'
    target.mkdir(parents=True, exist_ok=True)
    records = []
    for language in ('kor', 'eng'):
        name = f'{language}.traineddata'
        metadata = fetch_json(f'https://api.github.com/repos/{repo}/contents/{name}?ref={commit}')
        request = urllib.request.Request(metadata['download_url'], headers={'User-Agent': USER_AGENT})
        with urllib.request.urlopen(request, timeout=90) as response:
            data = response.read()
        git_hash = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
        if git_hash != metadata['sha']:
            raise ValueError(f'checksum mismatch: {name}')
        partial = target / (name + '.part')
        partial.write_bytes(data)
        partial.replace(target / name)
        records.append({'name': name, 'url': metadata['download_url'], 'commit': commit,
                        'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)})
        print(f'OK OCR {name}', flush=True)
    record_path = ROOT / 'runtime/ocr-languages.json'
    record_path.parent.mkdir(parents=True, exist_ok=True)
    record_path.write_text(json.dumps(records, indent=2), encoding='utf-8')
    return records


def fetch_json(url: str):
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(req, timeout=90) as response:
        return json.load(response)


def verify_sha256(path: Path, expected: str) -> str:
    with path.open('rb') as source:
        digest = hashlib.file_digest(source, 'sha256').hexdigest()
    if digest.lower() != expected.removeprefix('sha256:').lower():
        raise ValueError(f'checksum mismatch: {path.name}')
    return digest


def extract_safe(archive: Path, destination: Path):
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()

    def check(name: str):
        if not (root / name).resolve().is_relative_to(root):
            raise ValueError('unsafe archive member')

    if archive.suffix == '.zip':
        with zipfile.ZipFile(archive) as source:
            for member in source.infolist():
                check(member.filename)
                if stat.S_ISLNK(member.external_attr >> 16):
                    raise ValueError('archive symlink is not allowed')
            source.extractall(root)
    else:
        with tarfile.open(archive) as source:
            for member in source.getmembers():
                check(member.name)
                if member.issym() or member.islnk() or member.isdev():
                    raise ValueError('archive links and devices are not allowed')
            source.extractall(root, filter='data')


def download(url: str, target: Path, expected: str, size: int = 0):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        try:
            return verify_sha256(target, expected)
        except ValueError:
            target.replace(target.with_name(target.name + f'.invalid-{int(time.time())}'))
    partial = target.with_name(target.name + '.part')
    for attempt in range(4):
        try:
            offset = partial.stat().st_size if partial.exists() else 0
            headers = {'User-Agent': USER_AGENT}
            if offset:
                headers['Range'] = f'bytes={offset}-'
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=120) as response:
                append = offset > 0 and response.status == 206
                with partial.open('ab' if append else 'wb') as out:
                    shutil.copyfileobj(response, out, length=4 * 1024 * 1024)
            if size and partial.stat().st_size != size:
                raise ValueError(f'incomplete download: {target.name}')
            digest = verify_sha256(partial, expected)
            partial.replace(target)
            print(f'OK {target.name} ({target.stat().st_size // 1048576} MiB)', flush=True)
            return digest
        except Exception:
            if attempt == 3:
                raise
            time.sleep(1 + attempt)


def release_asset(repo: str, tag: str, suffix: str):
    release = fetch_json(f'https://api.github.com/repos/{repo}/releases/tags/{tag}')
    asset = next((a for a in release['assets'] if a['name'].endswith(suffix)), None)
    if not asset or not asset.get('digest', '').startswith('sha256:'):
        raise ValueError(f'Official checksum not available: {repo} {suffix}')
    return {'name': asset['name'], 'url': asset['browser_download_url'], 'sha256': asset['digest'][7:], 'size': asset['size']}


def model_asset(repo: str, filename: str):
    tree = fetch_json(f'https://huggingface.co/api/models/{repo}/tree/main')
    file = next(a for a in tree if a['path'] == filename)
    return {'name': filename, 'url': f'https://huggingface.co/{repo}/resolve/main/{filename}',
            'sha256': file['lfs']['oid'], 'size': file['size']}


def install(cpu: bool = False):
    tasks = []
    if platform.system() == 'Windows':
        if platform.machine().lower() not in ('amd64', 'x86_64'):
            raise RuntimeError('First Windows build targets x64 only.')
        tasks.append(('whisper', release_asset('ggml-org/whisper.cpp', WHISPER_TAG,
                     'whisper-bin-x64.zip' if cpu else 'whisper-bin-win-cuda-12.4.0-x64.zip')))
        tasks.append(('llama', release_asset('ggml-org/llama.cpp', LLAMA_TAG,
                     'bin-win-cpu-x64.zip' if cpu else 'llama-' + LLAMA_TAG + '-bin-win-cuda-12.4-x64.zip')))
        if not cpu:
            tasks.append(('llama', release_asset('ggml-org/llama.cpp', LLAMA_TAG, 'cudart-llama-bin-win-cuda-12.4-x64.zip')))
    elif platform.system() == 'Darwin':
        if platform.machine() != 'arm64':
            raise RuntimeError('Intel Mac is outside the first validation target.')
        tasks.append(('llama', release_asset('ggml-org/llama.cpp', LLAMA_TAG, 'bin-macos-arm64.tar.gz')))
        if not shutil.which('whisper-cli'):
            raise RuntimeError('Install whisper-cpp from Homebrew first: brew install whisper-cpp. No settings or security protections were changed.')
    else:
        raise RuntimeError('First validation targets Windows x64 and Apple Silicon macOS.')

    tasks += [('model', model_asset('ggerganov/whisper.cpp', 'ggml-large-v3-turbo-q5_0.bin')),
              ('model', model_asset('Qwen/Qwen3-4B-GGUF', 'Qwen3-4B-Q4_K_M.gguf'))]
    total = sum(asset['size'] for _, asset in tasks)
    if shutil.disk_usage(ROOT).free < total * 2 + 2_000_000_000:
        raise RuntimeError('Not enough free space for checked downloads and extracted runtimes.')
    print(f'Downloading official tools and models: {total / 1e9:.2f} GB. Project media stays local.', flush=True)

    def fetch(task):
        kind, asset = task
        target = ROOT / ('models' if kind == 'model' else 'runtime/downloads') / asset['name']
        download(asset['url'], target, asset['sha256'], asset['size'])
        return task, target

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        completed = list(pool.map(fetch, tasks))
    records = []
    for (kind, asset), path in completed:
        if kind != 'model':
            extract_safe(path, ROOT / 'runtime' / kind)
        records.append({**asset, 'kind': kind, 'path': str(path.relative_to(ROOT))})
    manifest = {'installed_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'platform': platform.platform(),
                'backend': 'cpu' if cpu else ('metal' if os.name != 'nt' else 'cuda-12.4'),
                'whisper_tag': WHISPER_TAG, 'llama_tag': LLAMA_TAG, 'assets': records}
    manifest_path = ROOT / 'runtime/installation.json'
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding='utf-8')
    install_ocr()
    print('Installation complete. Run the application for actual integration checks.', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cpu', action='store_true', help='Install Windows CPU tools instead of CUDA tools')
    args = parser.parse_args()
    install(args.cpu)
