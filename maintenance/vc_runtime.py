"""Prepare app-local Microsoft runtimes without executing an installer or changing Windows."""

import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from maintenance.install_local_ai import download, verify_sha256

ROOT = Path(__file__).resolve().parents[1]


def cabinet(data, offset, size):
    result = data[offset:offset + size]
    if len(result) != size or size < 36 or result[:4] != b'MSCF':
        raise ValueError('Invalid pinned cabinet')
    if struct.unpack_from('<I', result, 8)[0] != size:
        raise ValueError('Invalid pinned cabinet size')
    return result


def expand(cab, destination, members):
    """Extract only fixed, reviewed members using Windows' inbox expand utility."""
    destination.mkdir(parents=True, exist_ok=True)
    tool = Path(os.environ['SystemRoot']) / 'System32/expand.exe'
    for member in members:
        if not member or any(c in member for c in '/\\:*?') or member in {'.', '..'}:
            raise ValueError('Unsafe cabinet member')
        subprocess.run([str(tool), '-F:' + member, str(cab), str(destination)],
                       check=True, capture_output=True, timeout=60,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def prepare(root, lock):
    archive = root / 'runtime/downloads/VC_redist.x64.exe'
    print('실행 구성요소를 준비합니다. Windows에 별도 설치하지 않습니다.', flush=True)
    download(lock['url'], archive, lock['sha256'], lock['size'])
    # Read a pinned Microsoft package as an archive. Never execute EXE/MSI, accept
    # installer options, invoke msiexec, or write to System32/the system registry.
    data = archive.read_bytes()
    with tempfile.TemporaryDirectory(prefix='vc-', dir=archive.parent) as scratch:
        work = Path(scratch)
        for index, (offset, size) in enumerate(lock['cabinets']):
            (work / f'{index}.cab').write_bytes(cabinet(data, offset, size))
        expand(work / '0.cab', work / 'ux', ['u4', 'u18'])
        expand(work / '1.cab', work / 'payload', ['a12'])
        expand(work / 'payload/a12', work / 'dlls', [name + '_amd64' for name in lock['files']])
        sources = {name: work / 'dlls' / (name + '_amd64') for name in lock['files']}
        sources.update({'license.rtf': work / 'ux/u4', 'license-ko.rtf': work / 'ux/u18'})
        for name, digest in {**lock['files'], **lock['licenses']}.items():
            verify_sha256(sources[name], digest)
        vendor = root / 'runtime/vc'
        vendor.mkdir(parents=True, exist_ok=True)
        for name, source in sources.items():
            temporary = vendor / (name + '.part')
            shutil.copyfile(source, temporary)
            os.replace(temporary, vendor / name)


def valid(folder, records):
    try:
        for name, digest in records.items():
            verify_sha256(folder / name, digest)
        return True
    except (OSError, ValueError):
        return False


def ensure(root=ROOT):
    lock = json.loads((root / 'maintenance/vc-runtime.json').read_text(encoding='utf-8'))
    vendor = root / 'runtime/vc'
    records = {**lock['files'], **lock['licenses']}
    if not valid(vendor, records):
        prepare(root, lock)
    # Never promote an incomplete or corrupted extraction into a tool directory.
    for name, digest in records.items():
        verify_sha256(vendor / name, digest)
    folders = {exe.parent for kind in ['whisper', 'llama']
               for exe in (root / 'runtime' / kind).rglob('*.exe')}
    for folder in folders:
        for name, digest in lock['files'].items():
            if not valid(folder, {name: digest}):
                temporary = folder / (name + '.part')
                shutil.copyfile(vendor / name, temporary)
                os.replace(temporary, folder / name)
    return lock['version'] if 'version' in lock else None
