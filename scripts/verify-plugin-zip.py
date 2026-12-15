"""Inspect a plugin ZIP without importing code or extracting it.

Works for a package built by scripts/package.py and for an artifact built by the
official Decky CLI, because both contain the same set: the fixed root files,
dist/ and the staged contents of defaults/ moved to the plugin root.

This is the GitHub release variant, which keeps the built-in updater.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import stat
import zipfile

REQUIRED = ('main.py', 'plugin.json', 'package.json', 'LICENSE', 'README.md', 'dist/index.js',
            'fileexplorer/service.py', 'fileexplorer/worker.py', 'fileexplorer/dispatcher.py',
            'fileexplorer/media.py', 'fileexplorer/media_types.json', 'fileexplorer/transfer_paths.py',
            'fileexplorer/updates.py', 'THIRD_PARTY_NOTICES.md', 'vendor-manifest.json', 'STAGING.json',
            'licenses/decky-api-1.1.2.LGPL-2.1.txt')


def verify(path, source, version):
    if not __debug__:
        raise RuntimeError('Artifact verification requires Python without -O or PYTHONOPTIMIZE')
    source = Path(source)
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        assert len(names) == len(set(names)), 'Duplicate ZIP entries'
        for entry in entries:
            parts = PurePosixPath(entry.filename).parts
            assert parts and parts[0] == 'FileExplorer', 'Wrong installation folder'
            assert '..' not in parts and '\\' not in entry.filename, 'Unsafe ZIP path'
            assert not stat.S_ISLNK(entry.external_attr >> 16), 'Symlink in ZIP'
            assert not any(p in ('.git', 'node_modules', '__pycache__', 'defaults') for p in parts), entry.filename
            assert len(parts) < 2 or parts[1] not in ('tests', 'src', 'docs', 'images', 'scripts'), 'Project sources in artifact'
            assert not entry.filename.endswith(('.pyc', '.pyd', '.so', '.dll', '.exe')), entry.filename
        files = {name.removeprefix('FileExplorer/'): archive.read(name) for name in names if not name.endswith('/')}
        assert archive.testzip() is None, 'Corrupt ZIP member'
        for required in REQUIRED:
            assert required in files, 'Missing ' + required
        assert json.loads(files['package.json'])['version'] == version, 'Wrong version'
        metadata = json.loads(files['plugin.json'])
        assert metadata['name'] == 'FileExplorer' and metadata['flags'] == [], 'Plugin identity or privileges changed'
        assert len(files['dist/index.js']) > 50000 and b'fe-setup' in files['dist/index.js'], 'Missing compiled frontend'
        assert ('var version = "%s"' % version).encode() in files['dist/index.js'], 'Frontend version label does not match'
        manifest = json.loads(files['vendor-manifest.json'])
        vendor = {key.removeprefix('vendor/'): value for key, value in files.items() if key.startswith('vendor/')}
        assert set(vendor) == set(manifest['files']), 'Vendor manifest/file set differs'
        for name, digest in manifest['files'].items():
            assert hashlib.sha256(vendor[name]).hexdigest() == digest, 'Vendor hash mismatch: ' + name
        for package in manifest['packages']:
            assert package['pure_python'] and package['license_files'], 'Missing license or native vendor'
            for license_path in package['license_files']:
                assert license_path in vendor, 'Missing vendor license: ' + license_path
        staging = json.loads(files['STAGING.json'])
        assert staging['vendor'] == len(vendor), 'STAGING.json disagrees with the vendor file count'
        # Compare the committed runtime, including JSON resources and all notices.
        for folder in ('fileexplorer', 'vendor', 'licenses'):
            for item in (source / folder).rglob('*'):
                if not item.is_file() or '__pycache__' in item.parts or item.suffix in ('.pyc', '.pyo'):
                    continue
                relative = item.relative_to(source).as_posix()
                assert relative in files, 'Source file absent from ZIP: ' + relative
                assert files[relative] == item.read_bytes(), 'ZIP/source mismatch: ' + relative
        for name in ('main.py', 'plugin.json', 'package.json', 'LICENSE', 'README.md',
                     'THIRD_PARTY_NOTICES.md', 'vendor-manifest.json'):
            assert files[name] == (source / name).read_bytes(), 'ZIP/source mismatch: ' + name
        return dict(status='passed', version=version, root='FileExplorer', files=len(files),
                    vendor_files=len(vendor), backend_files=staging['fileexplorer'],
                    sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('zip', type=Path)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--version', required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.zip, args.source, args.version), indent=2))
