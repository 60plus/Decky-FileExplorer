# Third-party notices

FileExplorer itself is released under the MIT License (see `LICENSE`).
The plugin package bundles the Python libraries below, unmodified, in `vendor/`.
Their license texts ship inside the package next to each library's metadata;
`vendor-manifest.json` records every bundled file with its SHA-256 and the
SHA-256 of the wheel it was installed from.

| Library | Version | License | License text in the package |
| --- | --- | --- | --- |
| pysmb | 1.2.14 | zlib/libpng | `vendor/pysmb-1.2.14.dist-info/licenses/LICENSE` |
| pyasn1 | 0.6.1 | BSD-2-Clause | `vendor/pyasn1-0.6.1.dist-info/LICENSE.rst` |
| tqdm | 4.70.1 | MPL-2.0 AND MIT | `vendor/tqdm-4.70.1.dist-info/licenses/LICENCE` |
| colorama | 0.4.6 | BSD-3-Clause | `vendor/colorama-0.4.6.dist-info/licenses/LICENSE.txt` |
| tinytag | 2.2.0 | MIT | `vendor/tinytag-2.2.0.dist-info/licenses/LICENSE` |

The wheels come from PyPI; `scripts/prepare-vendor.sh` rebuilds `vendor/` and the
manifest from the pinned versions in `requirements.txt`.

## Frontend dependencies

The compiled `dist/index.js` bundles `@decky/api` 1.1.2 by the SteamDeckHomebrew
Team, licensed under the GNU Lesser General Public License v2.1. The full license
text ships in the package as `licenses/decky-api-1.1.2.LGPL-2.1.txt`; the library's
source is at https://github.com/SteamDeckHomebrew/loader-api. `@decky/api` has no
runtime dependencies of its own, so nothing else from it is bundled.
`@decky/ui` 4.10.4 (LGPL-2.1) and React are not bundled: the build marks them as
externals that Decky Loader provides at runtime. The bundle is produced with
`@decky/rollup` 1.0.2 (BSD-3-Clause), which is a build tool and not shipped.
No other third-party JavaScript is included.

## System components used but not bundled

FileExplorer calls software that is already part of SteamOS and ships none of it:

- `libarchive` (BSD) through `ctypes`, for reading and extracting archives;
- `systemd` user services and `systemd-creds` (LGPL-2.1+), for background
  transfers and encrypted SMB passwords;
- GIO / `gio trash` (LGPL-2.1+), for the shared Trash;
- Avahi tools, when present, for SMB discovery;
- FFmpeg and ffprobe (LGPL/GPL, when installed), for optional media compatibility
  playback and metadata.

## Trademarks

Bitcoin, Cardano and Buy Me a Coffee names and marks belong to their respective
owners. The simplified icons in the Support panel are FileExplorer's own drawings
and do not claim endorsement.
