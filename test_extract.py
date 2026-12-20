"""Self-check for extract_backgrounds.compose on a synthetic IMF/TEX pair."""
import struct

import numpy as np

import extract_backgrounds as eb


def tile(val, zero_at=None):
    t = bytearray([val] * 256)
    if zero_at is not None:
        t[zero_at] = 0  # palette index 0 -> transparent
    return bytes(t)


def pal(color1, color2):
    words = [0] * 256
    words[1] = color1
    words[2] = color2
    return b"".join(struct.pack("<H", w) for w in words)


def obj(a, neg_y, c, pal_id=0, trail=(4096, 4096, 4112, 0)):
    return bytes([0x80, 0x80, 0x80, pal_id]) + struct.pack("<4H4H", a, neg_y & 0xFFFF, c, 0, *trail)


def header(a, b, count):
    return obj(a, b, 0, 0, (0, 0, count, 0))


def record(x, y, w, h, tile_ids):
    return struct.pack("<IhhHH", 0, x, y, w, h) + struct.pack("<%dH" % len(tile_ids), *tile_ids)


def build():
    W, H = 48, 32
    objects = [
        header(W, H, 3),                       # 0: map header, group 0 = objects 1..3
        obj(0, 5, H),                          # 1: base at (0,0), 16x16 (negY ignored for C == H)
        obj(0, 0, 16),                         # 2: anchor (0, 32-16=16), green
        obj(8, -4, 8, pal_id=0x22),            # 3: anchor (8, 32-8-4=20), palette 0x22 & 0x1f = 2, blue
        header(W, H, 1),                       # 4: group 1 (map-sized: alternate scene, skipped)
        obj(0, 0, H),                          # 5
        header(16, 16, 2),                     # 6: group 2 (sub-region: fills holes only)
        obj(16, 0, H),                         # 7: 16x16 at (16,0) -> fills hole
        obj(0, 0, 24),                         # 8: 16x16 at (0,8) -> overlaps base, must not overwrite
        header(0, 0, 0),                       # 9: zero terminator header
    ]
    recs = [
        record(0, 0, 16, 16, [0]),             # obj1: tile 0 (red, pixel (2,2) = index 0)
        record(0, 0, 16, 16, [1]),             # obj2: tile 1
        record(0, 0, 16, 16, [1]),             # obj3: tile 1
        record(0, 0, 32, 16, [1, 1]),          # obj5: skipped full-map group
        record(0, 0, 16, 16, [1]),             # obj7
        record(0, 0, 16, 16, [1]),             # obj8
    ]
    p1 = 0x10 + 20 * len(objects)
    rec_blob = b"".join(recs)
    p2 = p1 + 4
    p3 = p2 + len(rec_blob)
    pal_blob = bytes([0, 1, 3, 0]) + pal(0x001F, 0x03E0) + pal(0x7FFF, 0x7FFF) + pal(0x7C00, 0x7C00)
    p4 = p3 + len(pal_blob)
    sec = struct.pack("<6H", 0x0C, p1, p2, p3, p4, 0) + b"\x04\x00\x00\x00"
    sec += b"".join(objects) + b"\x00\x00\x00\x00" + rec_blob + pal_blob
    img = struct.pack("<10I", *([0] * 9 + [44])) + b"\x00" * 4 + sec
    tex = b"\x08\x40" + struct.pack("<H", 3) + tile(1, zero_at=2 * 16 + 2) + tile(2) + tile(2)
    return img, tex


def main():
    img, tex = build()
    objs, recs, pals = eb.parse_imf(img)
    assert len(objs) == 10 and len(recs) == 6 and len(pals) == 3, (len(objs), len(recs), len(pals))
    im, err = eb.compose(img, tex)
    assert err is None, err
    a = np.asarray(im)
    assert a.shape == (32, 48, 4), a.shape
    # base layer: negY ignored when C == map_h, palette index 0 -> black fill
    assert tuple(a[0, 5]) == (255, 0, 0, 255), a[0, 5]
    assert tuple(a[2, 2]) == (0, 0, 0, 255), a[2, 2]
    # obj2 anchored at (0, 16), tile 1 -> green; obj3 anchored at (8, 20) (negY=-4)
    assert tuple(a[20, 5]) == (0, 255, 0, 255), a[20, 5]
    # reverse draw order: obj2 (earlier in list) wins over obj3 where they overlap
    assert tuple(a[21, 10]) == (0, 255, 0, 255), a[21, 10]
    # obj3 visible outside obj2, palette 0x22 & 0x1f = 2 -> blue
    assert tuple(a[21, 18]) == (0, 0, 255, 255), a[21, 18]
    assert tuple(a[18, 18]) == (0, 0, 0, 255), a[18, 18]  # above obj3 -> black fill
    # group 2 fills the hole (16..32, 0..16) with palette 0 green, but never overwrites
    assert tuple(a[5, 20]) == (0, 255, 0, 255), a[5, 20]
    assert tuple(a[10, 5]) == (255, 0, 0, 255), a[10, 5]
    # group 1 (map-sized alternate scene) is skipped -> untouched hole stays transparent
    assert tuple(a[25, 40]) == (0, 0, 0, 255), a[25, 40]
    # sprites=False: main scene only, no hole filling
    im2, err = eb.compose(img, tex, sprites=False)
    assert err is None
    a2 = np.asarray(im2)
    assert tuple(a2[5, 20]) == (0, 0, 0, 255), a2[5, 20]
    assert tuple(a2[10, 5]) == (255, 0, 0, 255), a2[10, 5]
    print("test_extract OK")


if __name__ == "__main__":
    main()
