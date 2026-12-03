"""Zoran's icon, drawn with the standard library: a ring of twelve beads (the first one lit) around a
soft breath orb, written as PNG. build_site.py uses it when <data>/zoran/assets/ has no images of
its own (pictures stay out of the app folder; tools/check_clean.py enforces that).
"""

import math
import struct
import zlib

BG = (23, 21, 28)
BEAD = (156, 152, 149)
LIT = (227, 101, 79)
SEA = (140, 195, 209)


def _mix(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def _cover(x):
    """Pixel coverage from a signed distance in pixels (negative inside): a 1-pixel soft edge."""
    return min(1.0, max(0.0, 0.5 - x))


def render(size, scale=1.0):
    """Rows of RGB bytes for a size x size icon."""
    c = (size - 1) / 2
    R = size * 0.30 * scale
    w = size * 0.045 * scale
    orb = R * 0.62
    rim = max(1.0, size * 0.004)
    gap = math.radians(7) / 2
    step = 2 * math.pi / 12
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            dx, dy = x - c, y - c
            r = math.hypot(dx, dy)
            col = BG
            if r < orb + 1:   # orb: a faint sea glow, brighter towards the middle, with a thin rim
                t = 1 - r / orb if r < orb else 0
                col = _mix(BG, SEA, 0.05 + 0.20 * t * t)
                col = _mix(col, _mix(BG, SEA, 0.55), _cover(abs(r - orb) - rim / 2))
            band = abs(r - R) - w / 2
            if band < 1:
                a = math.atan2(dx, -dy) % (2 * math.pi)   # 0 at twelve o'clock, clockwise
                k = int(a // step)
                within = a - k * step
                edge = min(within - gap, step - gap - within) * r   # distance to the bead's ends, in pixels
                cov = _cover(band) * _cover(-edge)
                if cov > 0:
                    col = _mix(col, LIT if k == 0 else BEAD, cov)
            row += bytes(col)
        rows.append(bytes(row))
    return rows


def png(rows):
    size_y, size_x = len(rows), len(rows[0]) // 3
    raw = b"".join(b"\x00" + r for r in rows)
    chunk = lambda tag, data: struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size_x, size_y, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


# file name -> (size, scale): scale < 1 keeps the ring inside the safe zone of a maskable icon
ICONS = {"apple-touch-icon.png": (180, 1.0), "icon-192.png": (192, 1.0), "icon-512.png": (512, 1.0),
         "icon-maskable-512.png": (512, 0.78), "cover.png": (1400, 1.15)}


def write(name, path):
    size, scale = ICONS[name]
    path.write_bytes(png(render(size, scale)))
    return path
