import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';

const root = new URL('..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1');
const script = join(root, 'scripts', 'stage-plugin.mjs');

function fixture() {
  const dir = mkdtempSync(join(tmpdir(), 'fileexplorer-stage-'));
  for (const item of ['main.py', 'plugin.json', 'package.json', 'LICENSE', 'README.md', 'requirements.txt',
                      'vendor-manifest.json', 'THIRD_PARTY_NOTICES.md', 'fileexplorer', 'vendor', 'licenses'])
    cpSync(join(root, item), join(dir, item), { recursive: true, filter: p => !/__pycache__|\.pyc$/.test(p) });
  return dir;
}
const run = dir => spawnSync(process.execPath, [script, '--root', dir], { encoding: 'utf8' });

// The Decky CLI packs only dist/, defaults/ and the fixed root files, so a
// backend missing from defaults/ means a plugin installed without its backend.
test('staging puts the whole backend and the manifest-checked vendor into defaults', () => {
  const dir = fixture();
  try {
    const result = run(dir);
    assert.equal(result.status, 0, result.stderr);
    const staged = JSON.parse(readFileSync(join(dir, 'defaults', 'STAGING.json'), 'utf8'));
    for (const file of ['fileexplorer/worker.py', 'fileexplorer/service.py', 'fileexplorer/media.py',
                        'fileexplorer/media_types.json', 'fileexplorer/transfer_paths.py',
                        'vendor/smb/SMBConnection.py',
                        'licenses/decky-api-1.1.2.LGPL-2.1.txt', 'THIRD_PARTY_NOTICES.md', 'vendor-manifest.json'])
      assert.ok(staged.files.includes(file), file);
    // Every licence the manifest records must travel with the libraries. Read the
    // paths from the manifest so that bumping a library version cannot break this.
    const manifestForLicences = JSON.parse(readFileSync(join(dir, 'vendor-manifest.json'), 'utf8'));
    for (const pkg of manifestForLicences.packages)
      for (const licence of pkg.license_files)
        assert.ok(staged.files.includes('vendor/' + licence), 'licence not staged: ' + licence);
    // Every committed backend module must be staged, not just the ones listed above.
    const modules = readdirSync(join(dir, 'fileexplorer')).filter(name => name.endsWith('.py') || name.endsWith('.json'));
    for (const name of modules) assert.ok(staged.files.includes('fileexplorer/' + name), 'not staged: ' + name);
    assert.equal(staged.fileexplorer, modules.length);
    // The release variant keeps its updater; the store variant is the one without it.
    assert.ok(existsSync(join(dir, 'defaults', 'fileexplorer', 'updates.py')));
    assert.ok(!staged.files.some(f => f.includes('__pycache__') || f.endsWith('.pyc') ||
                                      f.startsWith('vendor/bin/') || f.startsWith('vendor/share/')));
    const manifest = JSON.parse(readFileSync(join(dir, 'vendor-manifest.json'), 'utf8'));
    assert.equal(staged.vendor, Object.keys(manifest.files).length);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('staging refuses a vendor file that differs from the manifest', () => {
  const dir = fixture();
  try {
    writeFileSync(join(dir, 'vendor', 'tinytag', '__init__.py'), '# tampered\n', { flag: 'a' });
    const result = run(dir);
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /differs from manifest: tinytag\/__init__\.py/);
    assert.ok(!existsSync(join(dir, 'defaults')));
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('staging refuses extra, binary or unmanifested vendor files', () => {
  const dir = fixture();
  try {
    writeFileSync(join(dir, 'vendor', 'helper.so'), Buffer.from([0x7f, 0x45, 0x4c, 0x46, 0, 0]));
    const result = run(dir);
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /not in manifest: helper\.so/);
    assert.match(result.stderr, /binary file in vendor: helper\.so/);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('staging refuses a missing backend module', () => {
  const dir = fixture();
  try {
    rmSync(join(dir, 'fileexplorer', 'worker.py'));
    const result = run(dir);
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /missing: fileexplorer\/worker\.py/);
    assert.ok(!existsSync(join(dir, 'defaults')));
  } finally { rmSync(dir, { recursive: true, force: true }); }
});

test('staging never follows a defaults symlink to another directory',
     { skip: process.platform === 'win32' && 'symlinks need privileges on Windows' }, () => {
  const dir = fixture();
  const outside = mkdtempSync(join(tmpdir(), 'fileexplorer-outside-'));
  try {
    writeFileSync(join(outside, 'canary.txt'), 'keep me\n');
    symlinkSync(outside, join(dir, 'defaults'), 'dir');
    const result = run(dir);
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /defaults must be a plain directory/);
    assert.equal(readFileSync(join(outside, 'canary.txt'), 'utf8'), 'keep me\n');
  } finally {
    rmSync(dir, { recursive: true, force: true });
    rmSync(outside, { recursive: true, force: true });
  }
});
