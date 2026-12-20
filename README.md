# SaGa Frontier (PSX) background extractor

Extracts the pre-rendered field backgrounds from the SaGa Frontier PSX disc to PNG.

No game data is included: you need your own copy of SaGa Frontier (PSX, USA) to
use the extractor.

```
python extract_backgrounds.py          # file dialogs: pick the disc + output folder
python extract_backgrounds.py "SaGa Frontier (USA).cue"          # -> backgrounds/ next to the disc
python extract_backgrounds.py "SaGa Frontier (USA).cue" backgrounds
python extract_backgrounds.py <disc.cue|bin> backgrounds --only 010,020,1B8   # hex map ids
python extract_backgrounds.py <disc.cue|bin> backgrounds --no-sprites
python test_extract.py                                                       # synthetic self-check
```

Needs Python 3 with `numpy` and `Pillow`. Accepts `.bin` (2352-byte raw sectors), `.cue`
or `.iso`. Output: `backgrounds/IMFxxx.png` (hex map id, 000..3FF), at native resolution
(maps are larger than the 320x224 screen; the game scrolls them). `--no-sprites` draws
only the main scene (skips alternate-scene overlay groups).

Run with no arguments for a small GUI: file dialogs pick the disc image and the output
folder, a progress bar shows the extraction, and skipped slots are written to
`extract_log.txt` in the output folder instead of the console.

## Quick start

Get the files (clone the repo or download the zip from the Releases page) and keep the
launchers next to `extract_backgrounds.py`.

### Windows

1. Install Python 3 from [python.org](https://www.python.org/downloads/) (tick **Add
   python.exe to PATH**), then install the two packages it needs:
   ```
   pip install numpy pillow
   ```
2. Double-click **`Extract SaGa Backgrounds.bat`** (or run `python extract_backgrounds.py`).
3. Pick your SaGa Frontier disc image (`.cue`, `.bin` or `.iso`), then the output folder.
4. Wait for the progress bar. The maps are saved as `IMFxxx.png`; any skipped slots are
   listed in `extract_log.txt` in the output folder.

You can also drag the disc image (`.cue` / `.bin`) onto the `.bat`: it extracts straight
to a `backgrounds` folder next to the disc. The `.bat` starts the script with `pythonw`
so no console window stays open; if Python is not found it prints a message instead.

### macOS

1. Install Python 3 from [python.org](https://www.python.org/downloads/) (includes Tk),
   then run `python3 -m pip install numpy pillow`.
2. Double-click **`Extract SaGa Backgrounds.command`** (or run
   `python3 extract_backgrounds.py`). If macOS blocks the unsigned script the first time,
   right-click it and choose **Open**.
3. Pick the disc image and output folder. Dragging a `.cue` / `.bin` onto the `.command`
   extracts straight to `backgrounds/` next to the disc.

### Linux

```
python3 -m pip install numpy pillow      # once
./"Extract SaGa Backgrounds.sh"          # or: python3 extract_backgrounds.py
python3 extract_backgrounds.py "SaGa Frontier (USA).cue" backgrounds   # or CLI args
```

The `.sh` launcher opens the same file dialogs + progress window; make it executable if
needed (`chmod +x`). Dragging a `.cue` / `.bin` onto it (or passing it as an argument)
extracts to `backgrounds/` next to the disc.

The dialog/progress mode uses Tk. On Linux it is usually a separate package (e.g.
`sudo apt install python3-tk` or `sudo dnf install python3-tkinter`); on macOS,
python.org's Python includes Tk (with Homebrew: `brew install python-tk`). Without Tk,
pass the disc and output folder as arguments.

## Disc layout

- `MIMF/IMFxxx.IMG` + `MIMF/IMFxxx.TEX` (xxx = 000..3FF hex) = one map each (1024 slots).
  `IMFxxx.IMG` is the field script/music/sprites/collision/background definition
  (10 subfiles, u32 offset table at 0), `IMFxxx.TEX` is the background graphics.
- No 3D cameras: maps are 2D tile composites with fixed (scrolling) view.

## Formats (reverse-engineered from SCUS-94230)

`IMFxxx.TEX`: 4-byte header (`08 40`, u16 `(size-4)/16`), then 8bpp pixels stored as
sequential 16x16 tiles, 256 bytes each, 16 bytes per row (tile `t` at `t*256`).

`IMFxxx.IMG` subfile 10 (section 9, background):

| region | contents |
|---|---|
| 0x00..0x0c | 6 u16: `0x0c, p1, p2, p3, p4, 0` (sub-region offsets) |
| 0x0c..p1 | object list: 20-byte entries (`tint r,g,b`, `palette id`, u16 `X`, s16 `negY`, u16 `Y`, u16 `data_off`, 8 bytes trailing). "Header" entries have trailing bytes `(0, 0, N, 0)` instead of `(4096, 4096, 4112, 0)` and consume no tile record: entry 0 is the map header (`map_w, map_h, N` = object count); later headers start alternate-scene groups (`N` = entry count, fields 0/1 = group width/height). Some maps have a short prefix before the entries. |
| p1..p2 | unknown table |
| p2..p3 | tile records: 12-byte header (`u32 flags, s16 X, s16 Y, u16 W, u16 H`) + `(W/16)*(H/16)` u16 tile ids, **column-major**, `0xffff` = empty |
| p3..p4 | palettes: 4-byte header (`00 01 npal 00`) + `npal` x 512 bytes (256 PSX 15-bit colours, little-endian: R bits 0-4, G 5-9, B 10-14) |

- Non-header objects take the tile records in order; records past the last object are
  alternate animation frames and are skipped for the still image.
- A tile record's `(X, Y)` is an offset from its object's anchor; the anchor is
  `(obj.X, map_h - obj.Y + s16(obj.negY))`. The record is drawn at
  `(record.X + obj.X, record.Y + map_h - obj.Y + s16(obj.negY))`. Map layers have
  `obj.Y == map_h` (anchor at the top edge, `negY` ignored); overlays/chandeliers/stairs
  have smaller `obj.Y` (height above the map's bottom edge).
- Objects are drawn back to front, i.e. in reverse object order (the list is front to
  back). Group 0 is the main scene; later groups are alternate scenes (cutscene
  frames/states): groups sized like the whole map are skipped, smaller groups only fill
  pixels still transparent after group 0.
- Palette used = `object.palette & 0x1f` (0xa0 flag marks special palette states).
- Palette index 0 is transparent while compositing; unpainted canvas pixels are
  written as opaque black, so the output PNGs are opaque (canvas = map rect
  `map_w x map_h`).

## Known limits

- Unpainted pixels (outside the room's art, unfilled holes, transparent pixels inside a
  layer) are filled with opaque black.
- Alternate-scene groups: only group 0 is drawn as the main scene (plus hole-filling from
  smaller groups); cutscene frames that replace the whole map are not exported.
- Objects' palette ids with the 0xa0 flag are treated as plain palette index.
- `data_off` (offset into subfile 9, the sprite/animation data) is not parsed; only the
  first frame of each object is drawn.
- 147 of 1024 slots are skipped: 136 contain placeholder text instead of map data and 11
  have no records/palettes. Skipped slots are listed in `extract_log.txt` in the output
  folder (the CLI also prints them).

## License

GPL-3.0 — see [LICENSE](LICENSE).

Formats were reverse-engineered from the USA release (SCUS-94230).

SaGa Frontier is a trademark of Square Enix. This project is not affiliated
with or endorsed by Square Enix and ships no game data.
