"""Build the Windows app from tracked source, pinned official Python and wheels."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import urllib.parse
import zipfile

from maintenance.install_local_ai import download, extract_safe
from maintenance.setup_local import platform_preflight

ROOT = Path(__file__).resolve().parents[1]


def unpack_wheel(path, destination):
    """Vendor wheels without pip on the user's PC; retain package license metadata."""
    root = destination.resolve()
    with zipfile.ZipFile(path) as archive:
        for member in archive.infolist():
            name = member.filename
            if name.startswith('imageio_ffmpeg/binaries/') and name.endswith('.exe'):
                continue  # Official upstream download on first run, not redistributed.
            parts = name.split('/')
            if parts[0].endswith('.data'):
                if len(parts) < 3 or parts[1] not in {'purelib', 'platlib'}:
                    raise ValueError(f'Wheel data layout requires explicit review: {name}')
                name = '/'.join(parts[2:])
            target = (root / name).resolve()
            if not target.is_relative_to(root) or stat.S_ISLNK(member.external_attr >> 16):
                raise ValueError('Unsafe wheel path')
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, target.open('wb') as out:
                    shutil.copyfileobj(source, out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New private subdirectory for staging and ZIP')
    parser.add_argument('--cache', type=Path, default=ROOT / 'private/portable-downloads')
    args = parser.parse_args(argv)
    platform_preflight()
    subprocess.run(['git', 'diff', '--quiet', 'HEAD'], cwd=ROOT, check=True)
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'private') or output == ROOT / 'private' or output.exists():
        raise ValueError('Choose a new directory inside this checkout private folder.')
    output.mkdir(parents=True)
    stage = output / '공공영상 제작소'
    stage.mkdir()
    source = subprocess.check_output(['git', 'archive', '--format=zip', 'HEAD'], cwd=ROOT)
    with zipfile.ZipFile(io.BytesIO(source)) as archive:
        archive.extractall(stage)  # Trusted own tracked source only.
    if not (ROOT / 'app/dist/index.html').is_file():
        raise ValueError('Build app/dist before packaging.')
    shutil.copytree(ROOT / 'app/dist', stage / 'app/dist')
    lock = json.loads((stage / 'maintenance/portable-lock.json').read_text(encoding='utf-8'))
    python = stage / 'runtime/python'
    args.cache.mkdir(parents=True, exist_ok=True)
    for item in [lock['python'], *lock['wheels']]:
        host = urllib.parse.urlparse(item['url']).hostname
        if host not in {'www.python.org', 'files.pythonhosted.org'}:
            raise ValueError('Unapproved distribution host')
        path = args.cache / item['url'].rsplit('/', 1)[1]
        download(item['url'], path, item['sha256'])
        if item is lock['python']:
            extract_safe(path, python)
        else:
            unpack_wheel(path, python / 'Lib/site-packages')
    (python / 'python313._pth').write_text(
        'python313.zip\n.\n..\\..\nLib\\site-packages\nimport site\n', encoding='utf-8'
    )
    compiler = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    if not compiler.is_file():
        raise ValueError('Windows .NET Framework compiler is required on the build PC.')
    exe = stage / '공공영상 제작소.exe'
    subprocess.run([
        str(compiler), '/nologo', '/target:winexe', '/optimize+', '/platform:x64',
        '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
        '/win32icon:' + str(stage / 'assets/app.ico'), '/out:' + str(exe),
        str(stage / 'maintenance/windows_launcher.cs'),
    ], check=True)
    version = json.loads((stage / 'app/package.json').read_text(encoding='utf-8'))['version']
    (stage / '먼저 읽어주세요.txt').write_text(
        '공공영상 제작소 · 개발자 강동엽\n\n'
        '1. ZIP 압축을 모두 풉니다.\n2. 공공영상 제작소.exe 아이콘을 두 번 클릭합니다.\n'
        '3. 처음에는 AI 모델·영상 도구를 자동 준비합니다. 인터넷과 여유 공간이 필요합니다.\n'
        '4. 준비가 끝나면 내 PC의 편집 화면이 열립니다. 다음 실행부터는 바로 사용합니다.\n\n'
        'Python·Node.js·Git을 따로 설치하지 않아도 됩니다. 관리자 권한을 요구하지 않습니다.\n'
        '바탕화면 바로가기는 앱 창의 버튼으로 만듭니다. 앱 폴더를 옮겼다면 다시 만드세요.\n'
        '원본과 결과물은 이 폴더의 private 안에 보관합니다. 업데이트 시 기존 폴더를 삭제하지 마세요.\n'
        '기관 공식 서비스가 아닌 개인 개발 시험판입니다. 사실·권한과 영상·소리는 사람이 확인하세요.\n',
        encoding='utf-8-sig',
    )
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    manifest = {'version': version, 'source_commit': commit, 'python': lock['python'], 'wheels': lock['wheels'],
                'vc_runtime': json.loads((stage / 'maintenance/vc-runtime.json').read_text(encoding='utf-8'))}
    (stage / 'portable-build.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    # The user's PATH contains no Python, Node, Git, FFmpeg, or compiler during this check.
    env = {**os.environ, 'PATH': str(Path(os.environ['SystemRoot']) / 'System32')}
    result = subprocess.run([str(exe), '--check'], cwd=stage, env=env, timeout=90)
    if result.returncode:
        raise RuntimeError(f'Bundled application check failed: {result.returncode}')
    # --check may create import caches; no generated personal/model/runtime downloads enter the archive.
    archive = output / f'public-video-studio-{version}-windows-x64.zip'
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for path in sorted(stage.rglob('*')):
            relative = path.relative_to(stage)
            if not path.is_file() or any(p in {'__pycache__', '.cache', 'private', 'models'} for p in relative.parts):
                continue
            if relative.as_posix() in {'처음설치.cmd', '실행.cmd'}:
                continue  # Source checkout helpers are not the portable app entry point.
            bundle.write(path, str(Path(stage.name) / relative))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / 'SHA256SUMS.txt').write_text(f'{digest}  {archive.name}\n', encoding='utf-8')
    print(json.dumps({'archive': str(archive), 'bytes': archive.stat().st_size, 'sha256': digest,
                      'stage': str(stage), 'source_commit': commit}, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(f'Portable build failed: {error}', file=sys.stderr)
        raise SystemExit(1)
