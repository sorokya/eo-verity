"""The original's numbers in its files: base 253, each digit + 1, the unused digits 254 (EO_EncodeNumber), read back
as DecodeNumber reads them (a 254, or a 0, ends the number)."""

BASE = 253
EMPTY = 254

# The largest value a field of each width holds: every digit 252.
MAX = {width: BASE ** width - 1 for width in (1, 2, 3, 4)}


def encode(value: int, width: int) -> bytes:
    """EO_EncodeNumber(value, width); the caller keeps value within MAX[width] (and 0 or more)."""
    if value < 0 or value > MAX[width]:
        raise ValueError(f"{value} does not fit {width} byte(s)")
    out = bytearray()
    for i in range(width):
        if value > 0 or i == 0:
            out.append(value % BASE + 1)
            value //= BASE
        else:
            out.append(EMPTY)
    return bytes(out)


def decode(data: bytes) -> int:
    """DecodeNumber: the digits in order; a 254 (or a 0) ends the number."""
    value = 0
    scale = 1
    for digit in data:
        if digit in (EMPTY, 0):
            break
        value += (digit - 1) * scale
        scale *= BASE
    return value
