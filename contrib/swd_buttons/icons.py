"""Reads emWin bitmaps from a firmware image (the one the device and the emulator run).

A record is {u16 width, height, bytes per line, bits per pixel; data, palette, methods}; with the
RLE4 methods the bits per pixel are 0. Palette = {count, has transparency, colours 0x00BBGGRR};
with transparency colour 0 is the background.
"""
import os
import re
import struct
import sys
import zlib

BASE = 0x08000000
RLE4 = 0x080FC4AC
# icons that aren't reached through a pointer in a row or tile
BACK, NEXT, TILE_ARROW, UNLOCKED = 0x080F5230, 0x080F5280, 0x080F1B48, 0x080F1C24
RADIO_RING, RADIO_DOT = 0x080F309C, 0x080F3018


def _unpack(d, at, count):
    """RLE4: {n, colour} is a run, {0, n} is followed by n packed pixels."""
    out = []
    while len(out) < count:
        n, v = d[at], d[at + 1]
        at += 2
        if n:
            out += [v] * n
        else:
            for i in range(v):
                out.append(d[at + i // 2] >> (0 if i & 1 else 4) & 15)
            at += (v + 1) // 2
    return out[:count]


def decode(d, addr):
    """(width, height, rows of "#rrggbb" or None for transparent), or None if there is no bitmap."""
    o = addr - BASE
    if not 0 <= o <= len(d) - 20:
        return None
    w, h, line, bpp, data, pal, methods = struct.unpack_from("<4H3I", d, o)
    packed = methods == RLE4 and bpp == 0
    if not (0 < w <= 240 and 0 < h <= 320 and (packed or methods == 0 and bpp in (1, 2, 4))):
        return None
    data, pal = data - BASE, pal - BASE
    if not (0 <= data < len(d) and 0 <= pal <= len(d) - 12):
        return None
    n, trans, colours = struct.unpack_from("<III", d, pal)
    if n > 16 or not 0 <= colours - BASE <= len(d) - 4 * n:
        return None
    rgb = [f"#{c & 0xFF:02x}{c >> 8 & 0xFF:02x}{c >> 16 & 0xFF:02x}"
           for c in struct.unpack_from(f"<{n}I", d, colours - BASE)]
    if trans:
        rgb[0] = None
    if packed:
        px = _unpack(d, data, w * h)
    else:
        mask = (1 << bpp) - 1
        px = [d[data + y * line + x * bpp // 8] >> (8 - bpp - x * bpp % 8) & mask
              for y in range(h) for x in range(w)]
    return w, h, [[rgb[i] for i in px[y * w:y * w + w]] for y in range(h)]


# what the bitmaps of SX567-0401 show; used in the file names only
NAMES = {
    0x0809BE10: "dial-humidity", 0x080C7100: "dial-ring", 0x080CB788: "dial-green", 0x080CD9A8: "logo",
    0x080D515C: "cool-down", 0x080D6D00: "warm-up", 0x080D74D4: "mask-fit-good", 0x080D7CA0: "mask-fit-bad",
    0x080D99F8: "lungs", 0x080DB644: "settings", 0x080DD058: "dial-empty", 0x080DD628: "startup-dots",
    0x080DDBEC: "my-options", 0x080E1268: "sleep-report", 0x080E1B04: "smiley-bad", 0x080E236C: "smiley-good",
    0x080E3A94: "humidity-auto-wide", 0x080E41E0: "heat", 0x080E487C: "myair", 0x080E4BB0: "humidity-auto",
    0x080E5208: "ramp-auto", 0x080E7898: "auto", 0x080E7B20: "auto-off", 0x080E7DA4: "humidity",
    0x080E95D8: "question", 0x080E9C60: "calendar", 0x080E9E78: "info", 0x080EA088: "attention",
    0x080EA71C: "done", 0x080ECAD0: "warning", 0x080EDE3C: "hourglass", 0x080EDFC8: "tent-done",
    0x080EF444: "ramp", 0x080EFFE8: "tent", 0x080F0A00: "header-humidity", 0x080F0B04: "header-tube",
    0x080F0FF8: "header-airplane", 0x080F10F0: "header-cool-down", 0x080F1B48: "tile-arrow",
    0x080F1C24: "header-unlocked", 0x080F1EDC: "header-warm-up", 0x080F2060: "bar-left",
    0x080F2120: "bar-right", 0x080F229C: "bar-left-dark", 0x080F2358: "bar-right-dark",
    0x080F3018: "radio-dot", 0x080F309C: "radio-ring", 0x080F3E54: "next-dim", 0x080F5230: "back",
    0x080F5280: "next", 0x080F54C4: "mark-green", 0x080F550C: "mark-orange",
}
FILE = re.compile(r"^([0-9a-f]{8})-[a-z-]+\.png$")


def find(d):
    """Addresses of all bitmap records in the image."""
    for o in range(0, len(d) - 20, 4):
        w, h, line, bpp = struct.unpack_from("<4H", d, o)
        methods, = struct.unpack_from("<I", d, o + 16)
        if w < 4 or h < 4 or methods not in (0, RLE4):
            continue
        if line != (w * (bpp or 4) + 7) // 8:
            continue
        try:
            if decode(d, BASE + o):
                yield BASE + o
        except IndexError:
            pass


def png(w, h, rgba_rows):
    """PNG file contents; rows are bytes with 4 bytes per pixel."""
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    raw = b"".join(b"\0" + r for r in rgba_rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def export(d, folder):
    """Write every bitmap as ADDRESS-name.png, replacing the ones written before; returns the number."""
    os.makedirs(folder, exist_ok=True)
    for f in os.listdir(folder):
        if FILE.match(f):
            os.remove(os.path.join(folder, f))
    n = 0
    for addr in find(d):
        w, h, rows = decode(d, addr)
        data = [b"".join(bytes.fromhex(c[1:]) + b"\xff" if c else bytes(4) for c in r) for r in rows]
        with open(os.path.join(folder, f"{addr:08x}-{NAMES.get(addr, 'bitmap')}.png"), "wb") as f:
            f.write(png(w, h, data))
        n += 1
    return n


def files(folder):
    """{address: path} of the exported icons."""
    try:
        names = os.listdir(folder)
    except OSError:
        return {}
    return {int(m[1], 16): os.path.join(folder, m[0]) for m in map(FILE.match, names) if m}


def overview(d, width=640, ground=b"\x3c\x5a\xa0\xff"):
    """One PNG with all bitmaps on a blue ground (many are white), in address order."""
    place, x, y, high = [], 0, 0, 0
    for addr in find(d):
        w, h, rows = decode(d, addr)
        if x + w > width:
            x, y, high = 0, y + high + 8, 0
        place.append((x, y, rows))
        x, high = x + w + 8, max(high, h)
    out = [bytearray(ground * width) for _ in range(y + high)]
    for x, y, rows in place:
        for j, row in enumerate(rows):
            for i, c in enumerate(row):
                if c:
                    out[y + j][4 * (x + i):4 * (x + i) + 3] = bytes.fromhex(c[1:])
    return png(width, len(out), out)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: icons.py FLASH_IMAGE.bin OUTPUT_FOLDER   (PNG files with transparency, and overview.png)")
    with open(sys.argv[1], "rb") as f:
        image = f.read()
    print(export(image, sys.argv[2]), "icons")
    with open(os.path.join(sys.argv[2], "overview.png"), "wb") as f:
        f.write(overview(image))
