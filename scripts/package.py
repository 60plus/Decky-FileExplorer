"""Create a Decky install ZIP with the same contents the official CLI produces.

The Decky CLI packs a fixed set: main.py, plugin.json, package.json, LICENSE,
README.md, dist/ and everything inside defaults/, which it moves to the plugin
root. scripts/stage-plugin.mjs fills defaults/ with the backend, the vendored
libraries and the notices, and `pnpm run build` runs it before rollup.

This script packs that same set so a local package and a CLI build contain the
same files. Run the frontend build first.
"""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT_FILES = ('main.py', 'plugin.json', 'package.json', 'LICENSE', 'README.md')
SKIP_SUFFIXES = ('.pyc', '.pyo')

root = Path(__file__).resolve().parents[1]
version = json.loads((root / 'package.json').read_text(encoding='utf-8'))['version']
out = root / 'out'
out.mkdir(exist_ok=True)
artifact = out / f'FileExplorer-{version}.zip'

if not (root / 'dist/index.js').exists(): raise SystemExit('Build the frontend first')
if not (root / 'defaults').is_dir(): raise SystemExit('Run pnpm run build first; it stages defaults/')
if not (root / 'defaults/vendor/smb/SMBConnection.py').exists(): raise SystemExit('Install requirements into vendor, then run pnpm run build')


def collect(folder, prefix):
    """Every regular file under folder, as (source path, name inside the ZIP)."""
    for path in sorted((root / folder).rglob('*')):
        if path.is_symlink(): raise SystemExit('Symlink in the package: ' + path.as_posix())
        if not path.is_file() or '__pycache__' in path.parts or path.suffix in SKIP_SUFFIXES: continue
        yield path, prefix + path.relative_to(root / folder).as_posix()


members = [(root / name, name) for name in ROOT_FILES]
members += list(collect('dist', 'dist/'))
# defaults/ is flattened to the plugin root, exactly as the Decky CLI does.
members += list(collect('defaults', ''))
names = [name for _, name in members]
if len(names) != len(set(names)): raise SystemExit('Duplicate entry in the package')
for path, _ in members:
    if not path.exists(): raise SystemExit('Missing packaged file: ' + path.as_posix())

with zipfile.ZipFile(artifact, 'w', zipfile.ZIP_DEFLATED) as archive:
    for path, name in sorted(members, key=lambda item: item[1]):
        archive.write(path, 'FileExplorer/' + name)
digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
(out / (artifact.name + '.sha256')).write_text(digest + '  ' + artifact.name + '\n')
print(json.dumps(dict(path=str(artifact), sha256=digest, size=artifact.stat().st_size, files=len(members))))
