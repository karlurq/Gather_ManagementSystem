"""A small QR code encoder that writes PNG images, using only the standard library.

Why this exists: the email needs the same QR code the web app shows, and the project promises "no
new packages". A ticket's QR code only ever carries a short text (`GATHER:` + 8 characters = 15
bytes), so this supports exactly what that needs and nothing more:

* byte mode (any UTF-8 text), error correction level M (same as the web app's `qrcode` library),
* versions 1 to 6 (up to 106 bytes), picked automatically. Longer text raises ValueError.

The encoder follows ISO/IEC 18004: Reed-Solomon over GF(256), the 8 mask patterns scored with the
standard penalty rules, and BCH-protected format bits. Any phone camera and the in-app scanner read
the result. tests/test_qrpng.py checks the building blocks against published values.

    png_bytes = qr_png("GATHER:ABCD2345")
"""
import struct
import zlib

# Error correction level M. version -> (total codewords, error-correction codewords per block, blocks).
# Every block of these versions holds the same number of data codewords, which keeps splitting simple.
_LEVEL_M = {1: (26, 10, 1), 2: (44, 16, 1), 3: (70, 26, 1), 4: (100, 18, 2), 5: (134, 24, 2), 6: (172, 16, 4)}
# Where the alignment patterns sit (row/column centres). Version 1 has none.
_ALIGNMENT = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34]}
_FORMAT_LEVEL_M = 0b00  # the two format bits that mean "level M"
_PAD = (0xEC, 0x11)  # filler bytes that fill unused data space, alternating

MAX_BYTES = max((total - ec * blocks) * 8 - 12 for total, ec, blocks in _LEVEL_M.values()) // 8


# ---------- Reed-Solomon over GF(256), polynomial 0x11D ----------

_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _generator(degree: int) -> list[int]:
    """(x - a^0)(x - a^1)...(x - a^(degree-1)), highest power first."""
    poly = [1]
    for i in range(degree):
        grown = [0] * (len(poly) + 1)
        for j, c in enumerate(poly):
            grown[j] ^= c
            grown[j + 1] ^= _mul(c, _EXP[i])
        poly = grown
    return poly


def reed_solomon(data: list[int] | bytes, degree: int) -> list[int]:
    """The `degree` error-correction codewords for `data`."""
    gen = _generator(degree)
    rem = [0] * degree
    for byte in data:
        factor = byte ^ rem[0]
        rem = rem[1:] + [0]
        for i in range(degree):
            rem[i] ^= _mul(gen[i + 1], factor)
    return rem


# ---------- turning text into codewords ----------

def _pick_version(size: int) -> int:
    for version, (total, ec, blocks) in _LEVEL_M.items():
        if size <= ((total - ec * blocks) * 8 - 12) // 8:  # 4 mode bits + 8 length bits
            return version
    raise ValueError(f"Text is too long for this QR encoder ({size} bytes, the limit is {MAX_BYTES}).")


def _codewords(data: bytes, version: int) -> list[int]:
    """Data + padding, split into blocks, each with its error correction, interleaved as the standard says."""
    total, ec, blocks = _LEVEL_M[version]
    capacity = total - ec * blocks
    bits: list[int] = []

    def put(value: int, count: int) -> None:
        bits.extend((value >> i) & 1 for i in range(count - 1, -1, -1))

    put(0b0100, 4)          # byte mode
    put(len(data), 8)       # character count (8 bits for versions 1 to 9)
    for byte in data:
        put(byte, 8)
    put(0, min(4, capacity * 8 - len(bits)))  # terminator
    while len(bits) % 8:
        bits.append(0)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    while len(words) < capacity:
        words.append(_PAD[(len(words) - len(bits) // 8) % 2])

    per_block = capacity // blocks
    data_blocks = [words[i * per_block:(i + 1) * per_block] for i in range(blocks)]
    ec_blocks = [reed_solomon(block, ec) for block in data_blocks]
    out = [block[i] for i in range(per_block) for block in data_blocks]
    out += [block[i] for i in range(ec) for block in ec_blocks]
    return out


# ---------- drawing the symbol ----------

def _format_bits(mask: int) -> int:
    """15 format bits: level + mask, protected by a BCH code, then XORed with a fixed pattern."""
    data = (_FORMAT_LEVEL_M << 3) | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


_MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


def _penalty(m: list[list[bool]]) -> int:
    """The standard's four rules: long runs, 2x2 blocks, finder-like patterns, dark/light balance."""
    n = len(m)
    score = 0
    finder_a, finder_b = "10111010000", "00001011101"
    for lines in (m, [list(col) for col in zip(*m)]):
        for row in lines:
            run = 1
            for i in range(1, n):
                if row[i] == row[i - 1]:
                    run += 1
                else:
                    score += 3 + run - 5 if run >= 5 else 0
                    run = 1
            score += 3 + run - 5 if run >= 5 else 0
            text = "".join("1" if v else "0" for v in row)
            for pattern in (finder_a, finder_b):
                start = text.find(pattern)
                while start != -1:
                    score += 40
                    start = text.find(pattern, start + 1)
    for y in range(n - 1):
        for x in range(n - 1):
            if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                score += 3
    dark = sum(map(sum, m))
    total = n * n
    score += ((abs(dark * 20 - total * 10) + total - 1) // total - 1) * 10
    return score


def encode(text: str) -> list[list[bool]]:
    """The QR symbol for `text` as rows of modules (True = dark), without any quiet zone."""
    data = text.encode("utf-8")
    version = _pick_version(len(data))
    size = 17 + 4 * version
    modules = [[False] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]  # function patterns: never masked, never data

    def fixed(x: int, y: int, dark: bool) -> None:
        modules[y][x] = dark
        reserved[y][x] = True

    for i in range(size):  # timing patterns
        fixed(6, i, i % 2 == 0)
        fixed(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):  # finder patterns with their white border
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if 0 <= x < size and 0 <= y < size:
                    fixed(x, y, max(abs(dx), abs(dy)) not in (2, 4))
    centres = _ALIGNMENT[version]
    for cy in centres:
        for cx in centres:
            if (cx, cy) in ((centres[0], centres[0]), (centres[0], centres[-1]), (centres[-1], centres[0])):
                continue  # those spots belong to the finder patterns
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    fixed(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)

    def draw_format(mask: int) -> None:
        bits = _format_bits(mask)
        bit = lambda i: (bits >> i) & 1 == 1
        for i in range(6):
            fixed(8, i, bit(i))
        fixed(8, 7, bit(6))
        fixed(8, 8, bit(7))
        fixed(7, 8, bit(8))
        for i in range(9, 15):
            fixed(14 - i, 8, bit(i))
        for i in range(8):
            fixed(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            fixed(8, size - 15 + i, bit(i))
        fixed(8, size - 8, True)  # the always-dark module

    draw_format(0)  # reserves the format areas; redrawn below once the mask is chosen

    words = _codewords(data, version)
    total_bits = len(words) * 8
    i = 0
    for right in range(size - 1, 0, -2):  # zig-zag over column pairs, right to left
        if right <= 6:
            right -= 1  # skip the vertical timing column
        for vert in range(size):
            for j in range(2):
                x = right - j
                y = size - 1 - vert if ((right + 1) & 2) == 0 else vert
                if not reserved[y][x] and i < total_bits:
                    modules[y][x] = (words[i >> 3] >> (7 - (i & 7))) & 1 == 1
                    i += 1  # leftover modules after the data (the "remainder bits") stay light

    def apply(mask: int) -> None:
        test = _MASKS[mask]
        for y in range(size):
            for x in range(size):
                if not reserved[y][x] and test(x, y):
                    modules[y][x] = not modules[y][x]

    best_mask, best_score = 0, None
    for mask in range(8):
        apply(mask)
        draw_format(mask)
        score = _penalty(modules)
        apply(mask)  # XOR again: back to the unmasked data
        if best_score is None or score < best_score:
            best_mask, best_score = mask, score
    apply(best_mask)
    draw_format(best_mask)
    return modules


# ---------- PNG ----------

def _chunk(kind: bytes, payload: bytes) -> bytes:
    body = kind + payload
    return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def to_png(modules: list[list[bool]], scale: int = 12, border: int = 4) -> bytes:
    """Black modules on a white background. `border` is the quiet zone in modules (the standard asks for 4)."""
    side = (len(modules) + 2 * border) * scale
    blank = b"\x00" + b"\xff" * side  # filter byte 0, then a row of white pixels
    raw = bytearray(blank * (border * scale))
    for row in modules:
        pixels = b"".join((b"\x00" if dark else b"\xff") * scale for dark in [False] * border + row + [False] * border)
        raw += (b"\x00" + pixels) * scale
    raw += blank * (border * scale)
    header = struct.pack(">IIBBBBB", side, side, 8, 0, 0, 0, 0)  # 8-bit greyscale
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + _chunk(b"IEND", b"")


def qr_png(text: str, scale: int = 12, border: int = 4) -> bytes:
    """A PNG of the QR code for `text`. Raises ValueError if the text is too long."""
    return to_png(encode(text), scale=scale, border=border)
