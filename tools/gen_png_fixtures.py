#!/usr/bin/env python3
"""Generate PNG decoder fixtures for packages/photon_test (stdlib only).

This is an encoder written independently of photon_test::png, so the FREAK
decoder is checked against files it did not produce. Every fixture NAME gets
  tests/fixtures/NAME.png   the PNG under test
  tests/fixtures/NAME.rgba  the expected decode: w*h*4 bytes RGBA8, straight
                            alpha, rows top to bottom
and tests/fixtures/manifest.txt lists "NAME W H" per line.

Normalisation rules (must match docs/07 §2.2 as implemented by png.fk):
  * 16-bit samples keep the high byte.
  * 1/2/4-bit gray scales to v * 255 // (2^d - 1) (exact for these depths).
  * tRNS: palette alpha per index (missing entries = 255); gray/RGB colour key
    compares the raw (unscaled, full 16-bit) sample(s) -> alpha 0, else 255.

Coverage: every legal colour type / bit depth pair, every filter type (rows
cycle 0..4 plus one single-filter file per type), zlib levels 0, 1, 9 and the
Z_FIXED strategy, multiple IDAT chunks, ancillary chunks to skip, tRNS keys,
1x1 and long back-reference images.

Usage: python3 tools/gen_png_fixtures.py   (from anywhere; writes in place)
The output is deterministic; rerunning must leave git clean.
"""
import os
import struct
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "packages", "photon_test", "tests", "fixtures")

CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


class Lcg:
    """Deterministic 32-bit LCG (Numerical Recipes constants)."""

    def __init__(self, seed):
        self.s = seed & 0xFFFFFFFF

    def next(self):
        self.s = (self.s * 1664525 + 1013904223) & 0xFFFFFFFF
        return self.s >> 8


def chunk(tag, data):
    body = tag + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def filter_rows(rows, bpp, filters):
    """rows: list of bytes (unfiltered scanlines). Returns filtered stream."""
    out = bytearray()
    prev = bytes(len(rows[0]))
    for y, row in enumerate(rows):
        f = filters[y % len(filters)]
        out.append(f)
        for i, x in enumerate(row):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if f == 0:
                v = x
            elif f == 1:
                v = x - a
            elif f == 2:
                v = x - b
            elif f == 3:
                v = x - ((a + b) >> 1)
            else:
                v = x - paeth(a, b, c)
            out.append(v & 0xFF)
        prev = row
    return bytes(out)


def pack_row(samples, depth):
    """Pack a list of raw sample values (already per channel) into bytes."""
    if depth == 8:
        return bytes(samples)
    if depth == 16:
        return b"".join(struct.pack(">H", s) for s in samples)
    out = bytearray()
    acc, nbits = 0, 0
    for s in samples:
        acc = (acc << depth) | s
        nbits += depth
        if nbits == 8:
            out.append(acc)
            acc, nbits = 0, 0
    if nbits:
        out.append(acc << (8 - nbits))
    return bytes(out)


def scale8(v, depth):
    if depth == 16:
        return v >> 8
    if depth == 8:
        return v
    return v * 255 // ((1 << depth) - 1)


def make_samples(w, h, ctype, depth, seed, pattern):
    """Raw per-pixel sample tuples (unscaled)."""
    rng = Lcg(seed)
    maxv = (1 << depth) - 1
    ch = CHANNELS[ctype]
    pix = []
    for y in range(h):
        row = []
        for x in range(w):
            if pattern == "tile":
                # 8x8 tile repeated: long back-references in deflate
                base = ((x % 8) * 37 + (y % 8) * 91)
                vals = [(base * (k + 3)) % (maxv + 1) for k in range(ch)]
            elif pattern == "noise":
                vals = [rng.next() % (maxv + 1) for _ in range(ch)]
            else:
                # smooth gradient + a little noise: exercises every filter
                vals = []
                for k in range(ch):
                    g = (x * (maxv + 1)) // max(1, w) + (y * 7 + k * 53) + (rng.next() % 3)
                    vals.append(g % (maxv + 1))
            if ctype == 3:
                vals = [vals[0] % pattern_palette_size(depth)]
            row.append(tuple(vals))
        pix.append(row)
    return pix


def pattern_palette_size(depth):
    return min(1 << depth, 200)


def palette_for(n):
    rng = Lcg(0xC0FFEE + n)
    return [((rng.next() & 0xFF), (rng.next() & 0xFF), (rng.next() & 0xFF)) for _ in range(n)]


def build(name, w, h, ctype, depth, filters=(0, 1, 2, 3, 4), level=9, strategy=None,
          idat_split=0, trns=None, pattern="grad", extra_chunks=False, seed=1):
    pix = make_samples(w, h, ctype, depth, seed, pattern)
    ch = CHANNELS[ctype]
    rows = [pack_row([s for p in row for s in p], depth) for row in pix]
    bits_pp = ch * depth
    bpp = max(1, bits_pp // 8)
    stream = filter_rows(rows, bpp, list(filters))
    if strategy is None:
        z = zlib.compress(stream, level)
    else:
        co = zlib.compressobj(level, zlib.DEFLATED, 15, 9, strategy)
        z = co.compress(stream) + co.flush()

    png = bytearray(b"\x89PNG\r\n\x1a\n")
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, ctype, 0, 0, 0))
    if extra_chunks:
        png += chunk(b"gAMA", struct.pack(">I", 45455))
        png += chunk(b"tEXt", b"Comment\x00photon_test fixture")
    palette = None
    if ctype == 3:
        palette = palette_for(pattern_palette_size(depth))
        png += chunk(b"PLTE", b"".join(bytes(c) for c in palette))
    trns_bytes = None
    if trns is not None:
        if ctype == 3:
            trns_bytes = bytes(trns)
        elif ctype == 0:
            trns_bytes = struct.pack(">H", trns)
        elif ctype == 2:
            trns_bytes = struct.pack(">HHH", *trns)
        png += chunk(b"tRNS", trns_bytes)
    if idat_split > 0:
        for i in range(0, len(z), idat_split):
            png += chunk(b"IDAT", z[i:i + idat_split])
    else:
        png += chunk(b"IDAT", z)
    # PNG requires consecutive IDAT chunks, so the extra ancillary chunk goes
    # after the IDAT run, before IEND.
    if extra_chunks:
        png += chunk(b"tIME", bytes([0x07, 0xEA, 12, 19, 12, 0, 0]))
    png += chunk(b"IEND", b"")

    rgba = bytearray()
    for row in pix:
        for p in row:
            if ctype == 3:
                idx = p[0]
                r, g, b = palette[idx]
                a = trns[idx] if (trns is not None and idx < len(trns)) else 255
            elif ctype in (0, 4):
                v = scale8(p[0], depth)
                r = g = b = v
                if ctype == 4:
                    a = scale8(p[1], depth)
                else:
                    a = 0 if (trns is not None and p[0] == trns) else 255
            else:
                r, g, b = (scale8(p[k], depth) for k in range(3))
                if ctype == 6:
                    a = scale8(p[3], depth)
                else:
                    a = 0 if (trns is not None and tuple(p[:3]) == tuple(trns)) else 255
            rgba += bytes((r, g, b, a))

    with open(os.path.join(OUT, name + ".png"), "wb") as f:
        f.write(png)
    with open(os.path.join(OUT, name + ".rgba"), "wb") as f:
        f.write(rgba)
    return (name, w, h)


def main():
    os.makedirs(OUT, exist_ok=True)
    made = []
    levels = [0, 1, 9]
    n = 0
    # every legal colour type / depth, mixed per-row filters
    for ctype, depths in ((0, (1, 2, 4, 8, 16)), (2, (8, 16)), (3, (1, 2, 4, 8)),
                          (4, (8, 16)), (6, (8, 16))):
        for depth in depths:
            lvl = levels[n % 3]
            made.append(build("ct%d_d%d_l%d" % (ctype, depth, lvl), 17, 13, ctype, depth,
                              level=lvl, seed=100 + n))
            n += 1
    # one file per filter type, RGBA8
    for f in range(5):
        made.append(build("rgba8_filter%d" % f, 17, 13, 6, 8, filters=(f,), level=9, seed=200 + f))
    # fixed-Huffman strategy, noise (many literals)
    made.append(build("rgb8_fixed_huffman", 17, 13, 2, 8, level=6, strategy=zlib.Z_FIXED,
                      seed=300))
    # multiple IDAT chunks + ancillary chunks to skip (before and after the IDAT run)
    made.append(build("rgba8_multi_idat", 17, 13, 6, 8, level=9, idat_split=37,
                      extra_chunks=True, seed=301))
    made.append(build("gray4_multi_idat_l0", 17, 13, 0, 4, level=0, idat_split=11, seed=302))
    # tRNS variants
    made.append(build("pal4_trns", 17, 13, 3, 4, trns=[0, 64, 128, 200, 255, 10], seed=303))
    made.append(build("pal8_trns", 17, 13, 3, 8, trns=[(i * 37) % 256 for i in range(150)], pattern="noise", seed=304))
    made.append(build("gray8_trns_key", 17, 13, 0, 8, trns=0, pattern="tile", seed=305))
    made.append(build("gray2_trns_key", 17, 13, 0, 2, trns=1, seed=306))
    made.append(build("rgb16_trns_key", 17, 13, 2, 16, trns=(0, 0, 0), pattern="tile", seed=307))
    made.append(build("rgb8_trns_key", 17, 13, 2, 8, trns=(111, 148, 185), pattern="tile", seed=308))
    # edge sizes and long back-references
    made.append(build("rgba8_1x1", 1, 1, 6, 8, seed=309))
    made.append(build("gray1_1x1", 1, 1, 0, 1, seed=310))
    made.append(build("rgba8_tile_64x48_l9", 64, 48, 6, 8, level=9, pattern="tile", seed=311))
    made.append(build("rgba16_grad_l1", 23, 9, 6, 16, level=1, seed=312))
    made.append(build("rgba8_noise_stored", 9, 5, 6, 8, level=1, pattern="noise", seed=313))
    with open(os.path.join(OUT, "manifest.txt"), "w", newline="\n") as f:
        for name, w, h in made:
            f.write("%s %d %d\n" % (name, w, h))
    print("wrote %d fixtures to %s" % (len(made), os.path.normpath(OUT)))


if __name__ == "__main__":
    main()
