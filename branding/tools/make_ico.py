"""Pack PNG files into a Windows .ico (PNG-compressed entries, Vista+).

    python -I tools/make_ico.py out.ico a-16.png a-24.png a-32.png a-48.png a-256.png

Each PNG is stored byte-for-byte; the directory gives its size, read from the IHDR chunk.
"""
import struct
import sys


def png_size(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("not a PNG")
    return struct.unpack(">II", data[16:24])


def pack(out_path, png_paths):
    images = []
    for p in png_paths:
        with open(p, "rb") as fh:
            data = fh.read()
        w, h = png_size(data)
        if w > 256 or h > 256:
            raise ValueError(f"{p}: {w}x{h} is larger than 256")
        images.append((w, h, data))
    images.sort(key=lambda t: t[0])
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for w, h, data in images:
        # width/height 256 are written as 0; colour count 0; planes 1; 32 bits per pixel
        entries += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    with open(out_path, "wb") as fh:
        fh.write(header + entries + blobs)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    pack(sys.argv[1], sys.argv[2:])
