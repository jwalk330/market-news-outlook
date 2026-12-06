"""Generate the PWA icons (PNG) with the standard library only: python scripts/make_icons.py"""
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "icons"
BG = (15, 23, 42)
UP = (60, 207, 142)
DOWN = (255, 122, 107)


def png(path: Path, size: int, pixels) -> None:
    raw = b"".join(b"\x00" + bytes(c for px in row for c in px) for row in pixels)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.write_bytes(data)


def icon(size: int, safe: float = 1.0):
    """Dark square with a green up-triangle and a coral down-triangle."""
    s = size * safe
    off = (size - s) / 2
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            u, v = (x - off) / s, (y - off) / s
            c = BG
            # up triangle: apex (0.36, 0.22), base y=0.58, half-width 0.2
            if 0.22 <= v <= 0.58 and abs(u - 0.36) <= (v - 0.22) / 0.36 * 0.2:
                c = UP
            # down triangle: apex (0.64, 0.78), top y=0.42
            if 0.42 <= v <= 0.78 and abs(u - 0.64) <= (0.78 - v) / 0.36 * 0.2:
                c = DOWN
            row.append(c)
        rows.append(row)
    return rows


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    png(OUT / "icon-192.png", 192, icon(192))
    png(OUT / "icon-512.png", 512, icon(512))
    png(OUT / "apple-touch-icon.png", 180, icon(180))
    png(OUT / "icon-maskable-512.png", 512, icon(512, safe=0.7))
    print("icons written to", OUT)
