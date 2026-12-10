"""Explicit, reproducible local-AI setup. Never receives project media or documents."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import platform
import shutil
import stat
import sys
import tarfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in {None, ''}:
    sys.path.insert(0, str(ROOT))
USER_AGENT = 'PublicVideoStudio/0.1 (local setup)'
WHISPER_TAG = 'b5907'
LLAMA_TAG = 'b13132'
# Official release API digests verified 2026-12-10. Resolve pinned versions without
# anonymous API requests, which can be rate limited on institutional/shared networks.
RUNTIME_RELEASES = {
    ('ggml-org/whisper.cpp', 'b5907'): {
        'whisper-bin-x64.zip': (
            'ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b', 9168428),
        'whisper-bin-win-cuda-12.4.0-x64.zip': (
            '34f872ce724ca1ff0a4afca481853e5ee74250f8cb22153e499f953562846039', 735571214),
    },
    ('ggml-org/llama.cpp', 'b13132'): {
        'llama-b13132-bin-win-cpu-x64.zip': (
            'a6e7c6fc3473e09dd2af53cb6a1ee5db97278afa27e8e423d88098e698819938', 25646806),
        'llama-b13132-bin-win-cuda-12.4-x64.zip': (
            '5f65acd7c7f9c00be902b79d7fc40d405203c2bd3447672f331f5b237d99aeb9', 377353485),
        'cudart-llama-bin-win-cuda-12.4-x64.zip': (
            '8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6', 391443627),
    },
}
OCR_COMMIT = '87416418657359cb625c412a48b6e1d6d41c29bd'
OCR_FILES = {
    'kor': {'sha256': '6b85e11d9bbf07863b97b3523b1b112844c43e713df8b66418a081fd1060b3b2', 'size': 1677415},
    'eng': {'sha256': '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2', 'size': 4113088},
}


def install_ocr():
    """Verify pinned official data without depending on shared GitHub API quotas."""
    repo = 'tesseract-ocr/tessdata_fast'
    target = ROOT / 'models/tessdata'
    target.mkdir(parents=True, exist_ok=True)
    records = []
    for language, metadata in OCR_FILES.items():
        name = f'{language}.traineddata'
        url = f'https://raw.githubusercontent.com/{repo}/{OCR_COMMIT}/{name}'
        digest = download(url, target / name, metadata['sha256'], metadata['size'])
        records.append({'name': name, 'url': url, 'commit': OCR_COMMIT,
                        'sha256': digest, 'size': (target / name).stat().st_size})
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

    def preserve_invalid(path: Path):
        # Keep evidence and any pre-existing file; repeated failures must not
        # overwrite a quarantine created in the same second.
        saved = path.with_name(path.name + f'.invalid-{time.time_ns()}')
        suffix = 1
        while saved.exists():
            saved = path.with_name(path.name + f'.invalid-{time.time_ns()}-{suffix}')
            suffix += 1
        path.rename(saved)

    if target.exists():
        try:
            return verify_sha256(target, expected)
        except ValueError:
            preserve_invalid(target)
    partial = target.with_name(target.name + '.part')
    for attempt in range(4):
        try:
            # The process may have stopped after the last byte, before rename.
            # Validate first so that a complete cache works offline and never
            # requests an invalid range starting at the resource's exact EOF.
            if partial.exists():
                try:
                    digest = verify_sha256(partial, expected)
                except ValueError:
                    pass  # A genuine prefix is expected to have a different hash.
                else:
                    partial.replace(target)
                    return digest
            offset = partial.stat().st_size if partial.exists() else 0
            headers = {'User-Agent': USER_AGENT}
            if offset:
                headers['Range'] = f'bytes={offset}-'
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=120) as response:
                append = offset > 0 and response.status == 206
                with partial.open('ab' if append else 'wb') as out:
                    received = offset if append else 0
                    total = size or (int(response.headers.get('Content-Length', 0)) + received)
                    last_percent = -10
                    while chunk := response.read(4 * 1024 * 1024):
                        out.write(chunk)
                        received += len(chunk)
                        percent = min(100, int(received * 100 / total)) if total else 0
                        if percent >= last_percent + 10:
                            print(f'다운로드 {target.name}: {percent}% · {received // 1048576} MiB', flush=True)
                            last_percent = percent
            if size and partial.stat().st_size != size:
                if partial.stat().st_size > size:
                    preserve_invalid(partial)
                raise ValueError(f'incomplete download: {target.name}')
            try:
                digest = verify_sha256(partial, expected)
            except ValueError:
                preserve_invalid(partial)
                raise
            partial.replace(target)
            print(f'OK {target.name} ({target.stat().st_size // 1048576} MiB)', flush=True)
            return digest
        except Exception as error:
            if isinstance(error, urllib.error.HTTPError) and error.code == 416 and partial.exists():
                # This prefix cannot be resumed. Preserve it, then use a fresh
                # request within the same four-attempt budget.
                preserve_invalid(partial)
            if attempt == 3:
                raise
            time.sleep(1 + attempt)


def release_asset(repo: str, tag: str, suffix: str):
    assets = RUNTIME_RELEASES.get((repo, tag), {})
    matches = [(name, values) for name, values in assets.items() if name.endswith(suffix)]
    if len(matches) != 1:
        raise ValueError(f'Exactly one pinned official runtime is required: {repo} {tag} {suffix}')
    name, (sha256, size) = matches[0]
    return {'name': name, 'url': f'https://github.com/{repo}/releases/download/{tag}/{name}',
            'sha256': sha256, 'size': size}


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
    else:
        raise RuntimeError('Windows 11 x64 only. This operating system is not supported.')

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
    from maintenance.vc_runtime import ensure as ensure_vc
    ensure_vc(ROOT)
    manifest = {'installed_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'platform': platform.platform(),
                'backend': 'cpu' if cpu else 'cuda-12.4',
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
