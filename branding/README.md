# EO Verity branding

The logo, the wordmarks and the program icons. **[brand.md](brand.md) is the rule book**: the palette, which file
goes where, minimum sizes, clear space, the do's and don'ts, and the product icon family. Read it before using or
changing any of these files.

## Licence

The artwork here is EO Verity's own work, drawn for the project from the geometry in `tools/geo.py`. It does not
reuse the original Endless Online logo. It is under the repository's licence ([LICENSE](../LICENSE), MIT). Every SVG
is plain shapes and paths: no embedded fonts, images or external references. The tagline on `social-1280x640.png`
is rendered from the system's UI font at build time and is stored only as pixels.

## Where the project uses it

| Use | Files |
|---|---|
| README banner | `readme-banner.svg` (top of the repository's README.md) |
| Browser page | `client/web/icons/` (copies of `favicon*`, `apple-touch-icon-180.png`, `icon-192.png`, `icon-512.png`, `icon-maskable-512.png`) and `client/web/verity.webmanifest` |
| Windows programs | `icons/<program>/<program>.ico`, embedded by `verity_add_icon()` (`cmake/VerityIcon.cmake`) |
| Native client | `icons/verity-client/`: the main navy tile with no badge, built from `favicon.svg` (16-32 px) and `mark-on-navy.svg` (48 and 256 px) |

A program that is not in `icons/` yet takes a new tile and accent from brand.md's "Product icon family" table:
add it to `TOOLS` in `tools/build.py`, then rebuild.

## Rebuilding

The files are generated; edit `tools/geo.py` or `tools/build.py`, never an SVG by hand.

```sh
python -I branding/tools/build.py          # every SVG
bash branding/tools/render_all.sh          # the PNGs and ICOs (headless Chrome; Windows paths in tools/shot.sh)
bash branding/tools/render_all.sh client   # only the client's icon
```

Then copy the changed web icons into `client/web/icons/`. `tools/release_header.py <version>` writes a release-notes
header from `release/release-header-template.svg`; `tools/frame.py` frames a screenshot (`render_all.sh frames`,
with `SHOTS` naming the screenshots' folder).
