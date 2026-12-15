#!/usr/bin/env node
// Stage the Python backend and its vendored dependencies for the Decky CLI.
//
// The official CLI runs `pnpm run build` in a Node-only container and then packs
// a fixed set: main.py, plugin.json, package.json, LICENSE, README.md, dist/ and
// everything inside defaults/, which it moves to the plugin root of the ZIP. A
// top-level directory such as fileexplorer/ or vendor/ is never packed, so
// without this step the installed plugin would have no backend at all.
//
// This script fills defaults/ deterministically from the committed sources:
//
//   defaults/fileexplorer/        <- fileexplorer/ (no bytecode)
//   defaults/vendor/              <- vendor/ (checked against vendor-manifest.json)
//   defaults/licenses/            <- licenses/ (texts for bundled frontend code)
//   defaults/THIRD_PARTY_NOTICES.md, defaults/vendor-manifest.json
//
// It fails instead of producing an incomplete or unexpected package: missing
// runtime files, vendored files that differ from the manifest, extra or binary
// files in vendor/, or symlinks anywhere in the staged tree.
//
// This is the GitHub release variant, which keeps the built-in updater. The
// store variant removes it and has its own stricter script.
import { createHash } from 'node:crypto';
import { cpSync, existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, posix, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const REQUIRED = [
  'main.py', 'plugin.json', 'package.json', 'LICENSE', 'README.md', 'requirements.txt',
  'fileexplorer', 'vendor', 'licenses',
  'fileexplorer/__init__.py', 'fileexplorer/service.py', 'fileexplorer/jobs.py', 'fileexplorer/worker.py',
  'fileexplorer/dispatcher.py', 'fileexplorer/media.py', 'fileexplorer/media_types.json',
  'fileexplorer/credentials.py', 'fileexplorer/transfer_paths.py',
  // The release variant must keep its own updater; shipping without it would
  // quietly turn this into the store build.
  'fileexplorer/updates.py',
  'vendor/smb/SMBConnection.py', 'vendor/nmb/NetBIOS.py', 'vendor/pyasn1/__init__.py',
  'vendor/tqdm/__init__.py', 'vendor/colorama/__init__.py', 'vendor/tinytag/__init__.py',
  'vendor-manifest.json', 'THIRD_PARTY_NOTICES.md', 'licenses/decky-api-1.1.2.LGPL-2.1.txt',
];
const SKIP_DIRS = new Set(['__pycache__', 'bin', 'share']);
const SKIP_SUFFIXES = ['.pyc', '.pyo'];
const BINARY_SUFFIXES = ['.so', '.pyd', '.dll', '.dylib', '.exe', '.o', '.a'];
const STAGED_FOLDERS = ['fileexplorer', 'vendor', 'licenses'];
const STAGED_FILES = ['THIRD_PARTY_NOTICES.md', 'vendor-manifest.json'];

export function sha256(path) { return createHash('sha256').update(readFileSync(path)).digest('hex'); }

function* walk(dir, base = dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    const path = join(dir, entry.name);
    if (entry.isSymbolicLink() || lstatSync(path).isSymbolicLink()) throw new Error(`symlink is not allowed: ${relative(base, path)}`);
    if (entry.isDirectory()) { if (!SKIP_DIRS.has(entry.name)) yield* walk(path, base); continue; }
    if (SKIP_SUFFIXES.some(s => entry.name.endsWith(s))) continue;
    yield posix.join(...relative(base, path).split(/[\\/]/));
  }
}

function isBinary(path) {
  if (BINARY_SUFFIXES.some(s => path.toLowerCase().endsWith(s))) return true;
  const head = readFileSync(path).subarray(0, 4);
  return (head.length >= 4 && head[0] === 0x7f && head[1] === 0x45 && head[2] === 0x4c && head[3] === 0x46) || (head[0] === 0x4d && head[1] === 0x5a);
}

export function stage(root) {
  root = resolve(root);
  const problems = [];
  for (const file of REQUIRED) {
    // lstat: a required path must be a real file or directory, never a link.
    const info = lstatSync(join(root, file), { throwIfNoEntry: false });
    if (!info) problems.push(`missing: ${file}`);
    else if (info.isSymbolicLink()) problems.push(`symlink is not allowed: ${file}`);
  }
  if (problems.length) throw new Error(problems.join('\n'));

  const manifest = JSON.parse(readFileSync(join(root, 'vendor-manifest.json'), 'utf8'));
  const requirements = readFileSync(join(root, 'requirements.txt'), 'utf8').split(/\r?\n/).map(l => l.trim()).filter(l => l && !l.startsWith('#'));
  if (JSON.stringify(requirements) !== JSON.stringify(manifest.requirements)) problems.push('requirements.txt differs from vendor-manifest.json; run scripts/prepare-vendor.sh');
  const vendorFiles = [...walk(join(root, 'vendor'))];
  const expected = new Set(Object.keys(manifest.files));
  for (const file of vendorFiles) {
    const path = join(root, 'vendor', file);
    if (!expected.has(file)) problems.push(`vendor file not in manifest: ${file}`);
    else if (sha256(path) !== manifest.files[file]) problems.push(`vendor file differs from manifest: ${file}`);
    if (isBinary(path)) problems.push(`binary file in vendor: ${file}`);
  }
  for (const file of expected) if (!vendorFiles.includes(file)) problems.push(`manifest file missing from vendor: ${file}`);
  for (const pkg of manifest.packages) for (const file of pkg.license_files) if (!expected.has(file)) problems.push(`license file missing: ${file}`);
  if (problems.length) throw new Error(problems.join('\n'));

  const defaults = join(root, 'defaults');
  // Only ever remove a real directory that this script owns; never follow a
  // link to somewhere else in the file system.
  if (existsSync(defaults) || lstatSync(defaults, { throwIfNoEntry: false })) {
    const info = lstatSync(defaults);
    if (info.isSymbolicLink() || !info.isDirectory()) throw new Error('defaults must be a plain directory created by this script');
  }
  rmSync(defaults, { recursive: true, force: true });
  mkdirSync(defaults, { recursive: true });
  const staged = [];
  for (const folder of STAGED_FOLDERS) {
    for (const file of walk(join(root, folder))) {
      const target = join(defaults, folder, file);
      mkdirSync(dirname(target), { recursive: true });
      cpSync(join(root, folder, file), target, { dereference: false });
      staged.push(posix.join(folder, file));
    }
  }
  for (const file of STAGED_FILES) { cpSync(join(root, file), join(defaults, file)); staged.push(file); }
  const summary = {
    fileexplorer: staged.filter(f => f.startsWith('fileexplorer/')).length,
    vendor: staged.filter(f => f.startsWith('vendor/')).length,
    packages: manifest.packages.map(p => `${p.name}==${p.version}`),
  };
  writeFileSync(join(defaults, 'STAGING.json'), JSON.stringify({ ...summary, files: staged }, null, 2) + '\n');
  return summary;
}

const invokedDirectly = process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (invokedDirectly) {
  const rootIndex = process.argv.indexOf('--root');
  const root = rootIndex > 0 ? process.argv[rootIndex + 1] : resolve(dirname(fileURLToPath(import.meta.url)), '..');
  try {
    const summary = stage(root);
    console.log(`stage-plugin: defaults/ ready (${summary.fileexplorer} backend files, ${summary.vendor} vendor files: ${summary.packages.join(', ')})`);
  } catch (error) {
    console.error(`stage-plugin: ${error.message}`);
    process.exit(1);
  }
}
