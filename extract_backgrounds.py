#!/usr/bin/env python3
"""Extract SaGa Frontier (PSX) map backgrounds to PNG.

Usage:
    python extract_backgrounds.py <disc.bin|disc.cue> [<output_folder>] [--only 010,020] [--no-sprites]
    python extract_backgrounds.py          (no arguments: file dialogs pick the disc + output folder)
                                           (one argument: extracts to backgrounds/ next to the disc)

Reads MIMF/IMFxxx.IMG (section 9 = 10th subfile) + MIMF/IMFxxx.TEX directly
from the PSX disc image and composites each map's background.

Format notes (reverse-engineered from SaGa Frontier USA, SCUS-94230):
  IMFxxx.TEX: 4-byte header (08 40, u16 (size-4)/16) + 8bpp pixels stored as
      sequential 16x16 tiles (256 bytes each, 16 bytes per row, tile t at t*256).
  IMFxxx.IMG: 10 u32 offsets to subfiles. Subfile 10 (section 9):
      12-byte header: 6 u16 [0x0c, p1, p2, p3, p4, 0]
      0x0c..p1: object list: 20-byte entries (tint r,g,b, palette id,
          u16 X, s16 negY, u16 Y, u16 data_off, 8 bytes trailing).
          "Header" entries have trailing bytes (0, 0, N, 0) instead of
          (4096, 4096, 4112, 0): entry 0 is the map header (map_w, map_h, N =
          object count), later headers mark alternate-scene groups (N = entry
          count). Headers consume no tile record.
      p1..p2:   unknown table
      p2..p3:   tile records: 12-byte header (u32 flags, s16 X, s16 Y, u16 W, u16 H)
          + (W/16)*(H/16) u16 tile IDs, column-major, 0xffff = empty
      p3..p4:   4-byte header (00 01 npal 00) + npal * 512-byte palettes
          (256 x PSX 15-bit colours, little-endian: R bits 0-4, G 5-9, B 10-14)
  Non-header objects take the tile records in order (records after the last
  object are alternate animation frames and are skipped for the still image).
  An object's tile record is placed at:
      x = record.X + obj.X
      y = record.Y + map_height - obj.Y + s16(obj.negY)
  (the record's X,Y are offsets from the object's anchor; obj.X and obj.Y are
  the anchor's X and height above the map's bottom edge; negY is ignored for
  map layers whose obj.Y equals the map height).
  Objects are drawn back to front, i.e. in reverse object order (the list is
  front to back). Group 0 is the main scene. Later groups are alternate
  scenes: groups sized like the whole map are skipped, smaller ones only fill
  transparent pixels left by group 0.
  Palette id = object palette & 0x1f (0xa0 flags mark special palette states).
  Palette index 0 is transparent while compositing; unpainted canvas pixels are
  written as opaque black, so the output RGBA is fully opaque.
"""
import os
import struct
import sys

import numpy as np
from PIL import Image

RAW_SECTOR = 2352
RAW_DATA_OFF = 24
SECTOR = 2048
DIR_MIMF = "MIMF"
MAP_COUNT = 0x400
SENTINEL = (255, 0, 255)


class Disc:
    def __init__(self, path):
        path = self._resolve_cue(path)
        self._f = open(path, "rb")
        self._ss, self._off = self._layout()
        self._dirs = {}
        pvd = self._sector(16)
        root = pvd[156:156 + 34]
        self._root = (struct.unpack_from("<I", root, 2)[0], struct.unpack_from("<I", root, 10)[0])

    @staticmethod
    def _resolve_cue(path):
        if not path.lower().endswith(".cue"):
            return path
        base = os.path.dirname(path)
        with open(path, "r", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.upper().startswith("FILE "):
                    rest = line[5:].lstrip()
                    name = rest.split('"')[1] if rest.startswith('"') else rest.split()[0]
                    cand = os.path.join(base, name)
                    if not os.path.isfile(cand):
                        # Windows-authored cues may use backslashes or different case
                        alt = os.path.join(base, name.replace("\\", "/"))
                        cand = alt if os.path.isfile(alt) else os.path.join(
                            base, next((fn for fn in os.listdir(base)
                                        if fn.lower() == os.path.basename(alt).lower()), ""))
                    if os.path.isfile(cand):
                        return cand
        raise ValueError("no disc image referenced by %s" % os.path.basename(path))

    def _layout(self):
        for ss, off in ((RAW_SECTOR, RAW_DATA_OFF), (SECTOR, 0)):
            self._f.seek(16 * ss + off + 1)
            if self._f.read(5) == b"CD001":
                return ss, off
        raise ValueError("not an ISO9660 disc image")

    def _sector(self, lba):
        self._f.seek(lba * self._ss + self._off)
        return self._f.read(SECTOR)

    def read(self, lba, size):
        out = bytearray()
        for i in range((size + SECTOR - 1) // SECTOR):
            out += self._sector(lba + i)
        return bytes(out[:size])

    def _entries(self, lba, size):
        data = self.read(lba, size)
        pos, out = 0, []
        while pos + 33 <= len(data):
            rl = data[pos]
            if rl == 0:
                pos = (pos // SECTOR + 1) * SECTOR
                continue
            rec = data[pos:pos + rl]
            if len(rec) < 33:
                break
            lba_e, size_e = struct.unpack_from("<I", rec, 2)[0], struct.unpack_from("<I", rec, 10)[0]
            flags, nl = rec[25], rec[32]
            name = rec[33:33 + nl]
            if name not in (b"\x00", b"\x01"):
                out.append((name.decode("ascii", "replace").split(";")[0], lba_e, size_e, flags))
            pos += rl
        return out

    def list_dir(self, name):
        if name not in self._dirs:
            for n, lba, size, flags in self._entries(*self._root):
                if flags & 2 and n.upper() == name.upper():
                    self._dirs[name] = {fn: (l, s) for fn, l, s, f in self._entries(lba, size) if not f & 2}
                    break
            else:
                self._dirs[name] = {}
        return self._dirs[name]

    def file(self, dirname, filename):
        info = self.list_dir(dirname).get(filename)
        return self.read(*info) if info else None


def pal_lut(raw):
    out = np.zeros((256, 3), dtype=np.uint8)
    for i in range(256):
        w = raw[2 * i] | (raw[2 * i + 1] << 8)
        out[i] = ((w & 31) * 255 // 31, ((w >> 5) & 31) * 255 // 31, ((w >> 10) & 31) * 255 // 31)
    return out


def parse_imf(img):
    offs = struct.unpack_from("<10I", img, 0)
    sec = img[offs[9]:]
    hdr = struct.unpack_from("<6H", sec, 0)
    p1, p2, p3, p4 = hdr[1], hdr[2], hdr[3], hdr[4]
    # objects: find the 20-byte aligned start (some maps have a short prefix)
    start, objs = None, []
    for s in range(0x10, min(p1, 0x40)):
        if (p1 - s) % 20:
            continue
        r, g, b, pal = sec[s], sec[s + 1], sec[s + 2], sec[s + 3]
        if (r, g, b) not in ((0x80, 0x80, 0x80), (0x00, 0x00, 0x00)):
            continue
        f = struct.unpack_from("<8H", sec, s + 4)
        if 16 <= f[0] <= 2048 and 16 <= f[1] <= 2048:
            start = s
            break
    if start is not None:
        for i in range((p1 - start) // 20):
            rec = sec[start + 20 * i:start + 20 * (i + 1)]
            objs.append(dict(pal=rec[3], f=struct.unpack_from("<8H", rec, 4)))
    recs = []
    pos = p2
    while pos + 12 <= p3:
        flags, x, y, w, h = struct.unpack_from("<IhhHH", sec, pos)
        n = (w // 16) * (h // 16)
        if n == 0 or w % 16 or h % 16 or pos + 12 + 2 * n > p3:
            break
        recs.append(dict(x=x, y=y, w=w, h=h, rows=h // 16, tiles=struct.unpack_from("<%dH" % n, sec, pos + 12)))
        pos += 12 + 2 * n
    npal = sec[p3 + 2] if p3 + 2 < len(sec) else 0
    pals = [sec[p3 + 4 + i * 512:p3 + 4 + (i + 1) * 512] for i in range(npal)]
    return objs, recs, pals


def _is_header(o):
    f = o["f"]
    return f[4] == 0 and f[5] == 0 and f[7] == 0


def compose(img, tex, sprites=True):
    objs, recs, pals = parse_imf(img)
    if not recs or not pals:
        return None, "no records/palettes"
    px = tex[4:]
    nt = len(px) // 256
    tiles = np.frombuffer(px[:nt * 256], dtype=np.uint8).reshape(nt, 16, 16)
    luts = [pal_lut(p) for p in pals]
    map_w = objs[0]["f"][0] if objs else 0
    map_h = objs[0]["f"][1] if objs else 0
    if not objs or map_w <= 0 or map_h <= 0 or map_w > 4096 or map_h > 4096:
        return None, "bad map size %dx%d" % (map_w, map_h)
    # group index per object (0 = main scene, 1+ = alternate-scene groups)
    gid, gsize, g = {}, {}, 0
    i = 0
    while i < len(objs):
        if _is_header(objs[i]):
            f = objs[i]["f"]
            cnt = f[6]
            gsize[g] = (f[0], f[1])
            for k in range(i + 1, min(i + 1 + cnt, len(objs))):
                gid[k] = g
            i += 1 + cnt
            g += 1
        else:
            i += 1
    pairs = []
    ri = 0
    for oi in range(1, len(objs)):
        if _is_header(objs[oi]):
            continue
        if ri >= len(recs):
            break  # objects past the last tile record are not drawn
        pairs.append((gid.get(oi, 0), objs[oi], recs[ri]))
        ri += 1
    if not pairs:
        return None, "no objects with records"
    W, H = map_w, map_h
    out = np.zeros((H, W, 4), dtype=np.uint8)  # index 0 / no tile = transparent

    def draw(r, pal, ox, oy, fill_only=False):
        lut = luts[pal % len(luts)]
        rows = r["rows"]
        for ti, tid in enumerate(r["tiles"]):
            if tid == 0xFFFF or tid >= nt:
                continue
            c, rr = ti // rows, ti % rows
            bx = ox + c * 16
            by = oy + rr * 16
            if bx + 16 <= 0 or by + 16 <= 0 or bx >= W or by >= H:
                continue
            x0, y0 = max(0, bx), max(0, by)
            x1, y1 = min(W, bx + 16), min(H, by + 16)
            if x1 <= x0 or y1 <= y0:
                continue
            ts = tiles[tid][y0 - by:y1 - by, x0 - bx:x1 - bx]
            m = ts > 0
            reg = out[y0:y1, x0:x1]
            if fill_only:
                m = m & (reg[:, :, 3] == 0)
            reg[m, :3] = lut[ts[m]]
            reg[m, 3] = 255

    def place(o, r):
        f = o["f"]
        neg_y = f[1] - 65536 if f[1] >= 32768 else f[1]
        if f[2] == H:
            neg_y = 0  # map layers are anchored to the top edge
        return r["x"] + f[0], r["y"] + H - f[2] + neg_y

    def render(group, fill_only):
        # object list is front to back: draw in reverse so front layers win
        for g, o, r in reversed(pairs):
            if g != group:
                continue
            ox, oy = place(o, r)
            draw(r, o["pal"] & 0x1F, ox, oy, fill_only)

    render(0, False)
    if sprites:
        for g in sorted(gsize):
            if g == 0 or gsize[g] == (W, H):
                continue  # full-map groups are alternate scenes, not overlays
            render(g, True)
    out[out[:, :, 3] == 0] = (0, 0, 0, 255)  # unpainted pixels = opaque black
    return Image.fromarray(out, "RGBA"), None


def _ask_paths():
    """File dialogs for the disc image and output folder; (None, None) if cancelled."""
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    try:
        disc = filedialog.askopenfilename(
            title="Select the SaGa Frontier disc image",
            filetypes=[("PSX disc image", "*.cue *.bin *.iso"), ("All files", "*.*")])
        if not disc:
            return None, None
        out = filedialog.askdirectory(title="Select the output folder for the backgrounds")
        return disc, out or None
    finally:
        root.destroy()


def _message(text, error=False):
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        try:
            (messagebox.showerror if error else messagebox.showinfo)(
                "SaGa Frontier background extractor", text)
        finally:
            root.destroy()
    except Exception:
        print(text)


def _progress_ui():
    """Progress window for the GUI run; returns (root, progress callback)."""
    import tkinter as tk
    from tkinter import ttk
    root = tk.Tk()
    root.title("SaGa Frontier background extractor")
    root.resizable(False, False)
    label = ttk.Label(root, text="Extracting...", padding=(14, 10))
    label.pack()
    bar = ttk.Progressbar(root, maximum=1, length=360, mode="determinate")
    bar.pack(padx=14, pady=(0, 14))

    def progress(done, total, idx):
        bar["maximum"] = max(total, 1)
        bar["value"] = done
        label.config(text="Extracting %d / %d  (IMF%03X)" % (done, total, idx))
        try:
            root.update()
        except Exception:
            pass

    return root, progress


def extract(disc_path, out_dir, only=None, sprites=True, progress=None, quiet=False):
    """Extract maps to `out_dir`; writes extract_log.txt, returns (ok, skipped, log_path)."""
    os.makedirs(out_dir, exist_ok=True)
    disc = Disc(disc_path)
    total = MAP_COUNT if only is None else sum(1 for i in only if 0 <= i < MAP_COUNT)
    ok = skipped = done = 0
    log = []
    for idx in range(MAP_COUNT):
        if only is not None and idx not in only:
            continue
        img = disc.file(DIR_MIMF, "IMF%03X.IMG" % idx)
        tex = disc.file(DIR_MIMF, "IMF%03X.TEX" % idx)
        line = None
        if img is None or tex is None:
            skipped += 1
            line = "IMF%03X skipped: missing IMG/TEX" % idx
        else:
            try:
                im, err = compose(img, tex, sprites=sprites)
            except Exception as e:
                im, err = None, repr(e)
            if im is None:
                skipped += 1
                line = "IMF%03X skipped: %s" % (idx, err)
            else:
                im.save(os.path.join(out_dir, "IMF%03X.png" % idx))
                ok += 1
        if line is not None:
            log.append(line)
            if not quiet:
                print(line)
        done += 1
        if progress is not None:
            progress(done, total, idx)
    summary = "extracted %d maps (%d skipped) -> %s" % (ok, skipped, out_dir)
    log.append(summary)
    log_path = os.path.join(out_dir, "extract_log.txt")
    with open(log_path, "w", encoding="utf-8") as f:
        f.write("\n".join(log) + "\n")
    return ok, skipped, log_path


def main(argv):
    args, only, sprites = [], None, True
    i = 1
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            print(__doc__)
            return 0
        if a == "--only" and i + 1 < len(argv):
            only = {int(x, 16) for x in argv[i + 1].split(",")}
            i += 2
            continue
        if a.startswith("--only="):
            only = {int(x, 16) for x in a.split("=", 1)[1].split(",")}
        elif a == "--no-sprites":
            sprites = False
        elif not a.startswith("--"):
            args.append(a)
        i += 1
    gui = False
    if not args:
        if len(argv) > 1:
            print(__doc__)
            return 1
        try:
            disc_path, out_dir = _ask_paths()
        except Exception as e:
            print("Cannot open file dialogs (%s); pass <disc> [<output_folder>]." % e)
            print(__doc__)
            return 1
        if not disc_path or not out_dir:
            return 0
        gui = True
    elif len(args) == 1:
        disc_path = args[0]
        out_dir = os.path.join(os.path.dirname(os.path.abspath(disc_path)), "backgrounds")
        gui = True
    else:
        disc_path, out_dir = args[0], args[1]
    if gui:
        try:
            root, progress = _progress_ui()
        except Exception:
            root, progress = None, None
        try:
            ok, skipped, log_path = extract(disc_path, out_dir, only, sprites,
                                            progress=progress, quiet=True)
        except Exception as e:
            if root is not None:
                root.destroy()
            _message("Extraction failed:\n%s" % e, error=True)
            return 1
        if root is not None:
            root.destroy()
        _message("Extracted %d maps (%d skipped)\nLog: %s" % (ok, skipped, log_path))
        return 0
    ok, skipped, log_path = extract(disc_path, out_dir, only, sprites)
    print("extracted %d maps (%d skipped) -> %s" % (ok, skipped, out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
