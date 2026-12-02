import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build' / 'installer'
DIST = ROOT / 'dist'
FILES = ['pyproject.toml', 'uv.lock', 'README.md']


def payload():
    BUILD.mkdir(parents=True, exist_ok=True)
    out = BUILD / 'payload.zip'
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in FILES:
            if (ROOT / name).exists():
                archive.write(ROOT / name, name)
        for path in sorted((ROOT / 'src').rglob('*')):
            if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc':
                archive.write(path, path.relative_to(ROOT).as_posix())
    return out


def main():
    zip_path = payload()
    here = Path(__file__).resolve().parent
    cmd = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onefile', '--console', '--name', 'BibbleSetup',
           '--distpath', str(DIST), '--workpath', str(BUILD / 'work'), '--specpath', str(BUILD),
           '--add-data', f'{zip_path};.', '--add-data', f'{here / "KI-Prompts.md"};.',
           str(here / 'bibble_setup.py')]
    subprocess.run(cmd, check=True)
    print(DIST / 'BibbleSetup.exe')


if __name__ == '__main__':
    main()
