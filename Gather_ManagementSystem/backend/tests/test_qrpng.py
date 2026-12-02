"""The QR code drawn for emails (app/qrpng.py). Pure Python, needs no database or server."""
import random
import struct
import zlib

import pytest

from app import qrpng


def test_reed_solomon_matches_the_published_example():
    # "HELLO WORLD", version 1, level M: data and error-correction codewords from the QR code tutorials.
    data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
    assert qrpng.reed_solomon(data, 10) == [196, 35, 39, 119, 235, 215, 231, 226, 93, 23]


def test_format_bits_match_the_published_table():
    assert format(qrpng._format_bits(0), "015b") == "101010000010010"  # level M, mask 0
    assert format(qrpng._format_bits(5), "015b") == "100000011001110"  # level M, mask 5


def test_a_ticket_payload_fits_version_2_and_longer_text_grows_the_symbol():
    assert len(qrpng.encode("GATHER:ABCD2345")) == 25        # version 2 (17 + 4 * 2)
    assert len(qrpng.encode("x")) == 21                      # version 1
    assert len(qrpng.encode("x" * qrpng.MAX_BYTES)) == 17 + 4 * 6
    with pytest.raises(ValueError):
        qrpng.encode("x" * (qrpng.MAX_BYTES + 1))


def test_the_three_finder_patterns_and_timing_lines_are_in_place():
    m = qrpng.encode("GATHER:ABCD2345")
    n = len(m)
    for left, top in ((0, 0), (n - 7, 0), (0, n - 7)):
        for dy in range(7):
            for dx in range(7):
                ring = max(abs(dx - 3), abs(dy - 3))
                assert m[top + dy][left + dx] == (ring != 2), (left, top, dx, dy)
    assert all(m[6][i] == (i % 2 == 0) and m[i][6] == (i % 2 == 0) for i in range(8, n - 8))
    assert m[n - 8][8] is True  # the always-dark module


def test_the_same_text_always_gives_the_same_picture():
    assert qrpng.qr_png("GATHER:ABCD2345") == qrpng.qr_png("GATHER:ABCD2345")
    assert qrpng.qr_png("GATHER:ABCD2345") != qrpng.qr_png("GATHER:ABCD2346")


def _read_png(png: bytes):
    """Minimal PNG reader for what to_png writes: returns (width, height, rows of pixel values)."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, size = 8, b"", None
    while pos < len(png):
        length, kind = struct.unpack(">I4s", png[pos:pos + 8])
        body = png[pos + 8:pos + 8 + length]
        assert zlib.crc32(kind + body) & 0xFFFFFFFF == struct.unpack(">I", png[pos + 8 + length:pos + 12 + length])[0]
        if kind == b"IHDR":
            size = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    width, height, depth, color, *_ = size
    assert (depth, color) == (8, 0)  # 8-bit greyscale
    raw = zlib.decompress(idat)
    assert len(raw) == height * (width + 1)
    rows = [list(raw[y * (width + 1) + 1:(y + 1) * (width + 1)]) for y in range(height)]
    assert all(raw[y * (width + 1)] == 0 for y in range(height))  # no PNG row filters
    return width, height, rows


def test_png_is_black_on_white_with_a_quiet_zone():
    modules = qrpng.encode("GATHER:ABCD2345")
    width, height, rows = _read_png(qrpng.to_png(modules, scale=12, border=4))
    assert width == height == (25 + 2 * 4) * 12
    assert {v for row in rows for v in row} == {0, 255}
    border = 4 * 12
    assert all(v == 255 for row in rows[:border] + rows[-border:] for v in row)          # top and bottom
    assert all(v == 255 for row in rows for v in row[:border] + row[-border:])           # left and right
    # each module is a solid scale x scale square, so reading the centre of every one gives the symbol back
    back = [[rows[border + y * 12 + 6][border + x * 12 + 6] == 0 for x in range(25)] for y in range(25)]
    assert back == modules


def test_a_real_decoder_reads_it_back():
    """Only runs where OpenCV is installed (pip install opencv-python-headless numpy); skipped otherwise."""
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    if not hasattr(cv2, "QRCodeDetectorAruco"):
        pytest.skip("this OpenCV is too old for its modern QR detector")
    detector = cv2.QRCodeDetectorAruco()
    rng = random.Random(42)
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # same alphabet as ticket codes
    for _ in range(50):
        text = "GATHER:" + "".join(rng.choice(alphabet) for _ in range(8))
        image = cv2.imdecode(np.frombuffer(qrpng.qr_png(text), np.uint8), cv2.IMREAD_GRAYSCALE)
        assert detector.detectAndDecode(image)[0] == text
