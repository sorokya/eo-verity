# EO Verity asset tools: quick start

These tools turn your own copy of the 0.0.28 client's data into the `assets/` folder your site serves beside the web
package's page. They run on Windows, Linux and macOS and need only Python 3.10 or later (`brotli`, installed with
`pip install brotli`, is optional: with it the site can also send brotli copies, which are smaller).

## What is here

- `assets.py`, `soundfont.py`, `startup-assets.json`: the asset step. `egfpatch.py` and
  `startup-assets-0.3.29k.json`: the same step for the 0.3.29K client (below).
- `verity_worldtool.py` and `worldimport/`: the world tool. `import` moves an EOSERV, etheos or REOSERV server's
  world (pubs, maps, shops, skill masters, drops, homes, news, NPC speech, quests) into a new copy of your 0.0.28
  GameServer folder, and `verify` checks a server folder as the original reads it. Each quest the original's engine
  can run is translated into its `quests/`; the rest are copied to `quests-source/`, each with its reason in the
  report (`--quests skip` keeps your folder's own quests). REOSERV's JSON pubs (`generate_pub = true`) are read as
  REOSERV builds them. The new folder's `client-overlay/` goes on your site with `assets.py --overlay`, and
  `verify --site` checks the site matches the server.
  `--source reoserv` needs Python 3.11 or later (REOSERV's Config.toml is read with Python's own TOML reader);
  everything else here runs on 3.10. `python3 verity_worldtool.py --help` lists the options.
- `MIGRATING_FROM_EOSERV.md`: moving a whole server from EOSERV, etheos or REOSERV, step by step: the world tool,
  the database import (`verity-dbtool`, in the server package) and the site.
- `fonts/`: the client's two faces, MS Sans Serif and Arial, drawn from freely licensed fonts (Wine's MS Sans Serif
  replacement, LGPL 2.1 or later, and Liberation Sans, SIL Open Font License 1.1; `fonts/README.txt`, which says what
  was changed, and the licence files beside it; `fonts/source/` holds the MS Sans Serif face's source and the
  programs that drew it). The original fonts may not be redistributed, so the page draws its text with these. The
  text keeps the original's layout: every line has the original's height and baseline, and every character the
  original's width (but for a few accented capitals and ì-ï, ý, ÿ at the smallest Arial, one pixel each); the
  letter shapes differ a little.

## Make the assets

```
python3 assets.py --from <0.0.28 client folder> --out <site>/assets --site-server eo.example.org:443
```

- `--from`: the folder holding the client's `gfx/`, `sfx/`, `mfx/`, `jbox/`, `data/`, `pub/`, `maps/`, `help/`,
  `screen/` and `config/`. The files are copied unchanged.
- `--out`: the `assets/` folder beside the web package's `index.html` (`site/assets`).
- `--site-server HOST:PORT`: writes your server's address into `config/setup.ini` (only its `Host=` and `Port=`
  lines): the public host name, and 443 behind an https proxy or the server's own WebSocket port (8079 by default).
- `--map-index <GameServer folder>/maps` (optional): lets the page fetch the graphics of the maps a player can warp
  to before the warp.

The music bank (GeneralUser GS, its own free licence: `LICENSE-GeneralUser-GS.txt`, written beside it) is
downloaded once, pinned by its SHA-256; a failed download is tried again three times. Without a working connection to
GitHub, download `GeneralUser-GS.sf2` yourself from the address the step prints (any browser) and pass it with
`--music-bank FILE`; it is checked by the same SHA-256, and the step then needs no network at all.

Run the step again when your data changes; `--manifest-only` rewrites only the manifest and the compressed copies.

## The 0.3.29K client

No 0.3 release shipped the graphics libraries; each updated the player's 0.0.28 ones. The step does that update
itself (`egfpatch.py`; it never runs a program of the release), so it takes both folders:

```
python3 assets.py --version 0.3.29k --from <0.0.28 client folder> --update <0.3.29K release folder> \
  --out <site>/assets-0.3.29k
```

`--update` is the folder holding the release's `gfx/`, `gfx-update/`, `data/` and `sfx/`. The 0.3.29K page reads
its data from `assets-0.3.29k/` beside `index.html`, and `startup-assets-0.3.29k.json` gives it its start-up packs.
Then copy the web package's `presets/0.3.29k/setup.ini` over `<site>/assets-0.3.29k/config/setup.ini`, set its
`Host=` and `Port=`, and run `python3 assets.py --version 0.3.29k --out <site>/assets-0.3.29k --manifest-only`
(it writes the compressed copies of the new file). The repository's docs/OPERATING.md, "Choosing a game version", has
the server's side.

On Windows with the source repository, the asset step can draw the fonts from the machine's own MS Sans Serif and
Arial instead (the original's exact pixels); those files are then yours to serve, not ours to ship.
