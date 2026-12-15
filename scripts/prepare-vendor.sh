#!/bin/sh
# Rebuild vendor/ for the Decky Store variant from pinned, pure-Python wheels.
#
# Development-time tool only: it is not part of the plugin build or runtime.
# Run it on Linux (for example inside python:3.12-slim) so that no platform
# scripts such as bin/tqdm.exe end up in the tree:
#
#   docker run --rm -v "$PWD:/app" -w /app python:3.12-slim sh scripts/prepare-vendor.sh
#
# Lock mode (default when vendor-requirements.txt exists): pip downloads exactly
# the wheels pinned by SHA-256 in that file and refuses anything else.
# Re-pin mode (FILEEXPLORER_REPIN=1, or no lock yet): resolve requirements.txt
# from PyPI and write a new lock. Review the manifest diff afterwards.
#
# Everything is built and validated in a private temporary directory; the
# existing vendor/, vendor-manifest.json and vendor-requirements.txt are only
# replaced after the new set passed validation.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/fileexplorer-vendor.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT INT TERM
WHEELS="$WORK/wheels"
STAGE="$WORK/vendor"
mkdir -p "$WHEELS" "$STAGE"

if [ -f "$ROOT/vendor-requirements.txt" ] && [ -z "${FILEEXPLORER_REPIN:-}" ]; then
  REQUIREMENTS="$ROOT/vendor-requirements.txt"
  HASHES="--require-hashes"
else
  echo "prepare-vendor: re-pinning from requirements.txt (no lock, or FILEEXPLORER_REPIN set)" >&2
  REQUIREMENTS="$ROOT/requirements.txt"
  HASHES=""
fi

# shellcheck disable=SC2086
python3 -m pip download --no-deps --only-binary=:all: --disable-pip-version-check $HASHES \
  --requirement "$REQUIREMENTS" --dest "$WHEELS" >/dev/null

for wheel in "$WHEELS"/*.whl; do
  case "$(basename "$wheel")" in
    *-py3-none-any.whl|*-py2.py3-none-any.whl) ;;
    *) echo "prepare-vendor: not a pure-Python wheel: $wheel" >&2; exit 1 ;;
  esac
done

# shellcheck disable=SC2086
python3 -m pip install --no-deps --no-compile --no-index --disable-pip-version-check $HASHES \
  --find-links "$WHEELS" --target "$STAGE" --requirement "$REQUIREMENTS" >/dev/null

# Console scripts and man pages are not used by the plugin.
rm -rf "$STAGE/bin" "$STAGE/share"
find "$STAGE" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$STAGE" -type f -name '*.pyc' -delete

# Validate and describe the new set before anything in the project changes.
python3 "$ROOT/scripts/vendor-manifest.py" "$STAGE" "$WHEELS" "$ROOT/requirements.txt" "$WORK"

OLD="$ROOT/vendor.previous.$$"
if [ -e "$ROOT/vendor" ]; then mv "$ROOT/vendor" "$OLD"; fi
if mv "$STAGE" "$ROOT/vendor" \
   && cp "$WORK/vendor-manifest.json" "$ROOT/vendor-manifest.json" \
   && cp "$WORK/vendor-requirements.txt" "$ROOT/vendor-requirements.txt"; then
  rm -rf "$OLD"
  echo "prepare-vendor: vendor/, vendor-manifest.json and vendor-requirements.txt are ready"
else
  rm -rf "$ROOT/vendor"
  if [ -e "$OLD" ]; then mv "$OLD" "$ROOT/vendor"; fi
  echo "prepare-vendor: publishing the new vendor failed; the previous vendor/ was restored" >&2
  exit 1
fi
