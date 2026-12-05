"""Package tracked source only; no models, user media or development dependencies."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(['git', '-C', str(ROOT), *args])


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh-manifest', action='store_true')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    version = tomllib.loads((ROOT / 'pyproject.toml').read_text('utf-8'))['project']['version']
    files = sorted(p.decode('utf-8') for p in git('ls-files', '-z').split(b'\0') if p)
    forbidden = {'.git', 'node_modules', '__pycache__', 'input', 'output', 'runtime', '.venv', '.local', 'media', 'backups'}
    if any(forbidden.intersection(Path(p).parts) for p in files):
        raise RuntimeError('Tracked release contains a development or user-data directory')
    hashes = {p: digest((ROOT / p).read_bytes()) for p in files if p != 'BUILD_MANIFEST.json'}
    manifest = {'version': version, 'files': hashes}
    manifest_path = ROOT / 'BUILD_MANIFEST.json'
    if args.refresh_manifest:
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(f'Manifest refreshed: {len(hashes)} files')
        return
    if args.output is None:
        parser.error('--output is required for packaging')
    if json.loads(manifest_path.read_text('utf-8')) != manifest:
        raise RuntimeError('Release manifest is stale; refresh and commit first')
    if git('status', '--porcelain').strip():
        raise RuntimeError('Commit source and manifest before packaging')
    output = args.output.resolve()
    if output == ROOT or ROOT in output.parents:
        raise RuntimeError('Release output must be outside the source project')
    output.mkdir(parents=True, exist_ok=True)
    target = output / f'MiniMax-H3-Video-Workshop-{version}.zip'
    if target.exists():
        raise FileExistsError(target)
    prefix = 'ComfyUI-H3-Director-Workbench/'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in files:
            archive.write(ROOT / name, prefix + name)
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() is not None:
            raise RuntimeError('ZIP integrity check failed')
        for name, expected in hashes.items():
            if digest(archive.read(prefix + name)) != expected:
                raise RuntimeError(f'ZIP differs from source: {name}')
    record = {'version': version, 'commit': git('rev-parse', 'HEAD').decode().strip(),
              'archive': target.name, 'sha256': digest(target.read_bytes()),
              'files_verified': len(hashes), 'manifest_included': True}
    (output / 'RELEASE.json').write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (output / 'SHA256SUMS.txt').write_text(f"{record['sha256']}  {target.name}\n", encoding='utf-8')
    print(json.dumps(record, ensure_ascii=False))


if __name__ == '__main__':
    main()
