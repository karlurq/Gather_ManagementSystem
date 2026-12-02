"""Picture checks (app/media.py): what counts as an image, how big it may be. Needs no database or server.

Run from backend/:  python -m pytest tests/test_media_logic.py -q
"""
import asyncio
import struct

import pytest

from app import media
from app.errors import ServiceError

BIG = 10_000_000


# Smallest files whose headers say "I am a picture of this size". The checks only read headers.
def png(w=200, h=100) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", w, h) + b"\x08\x02\x00\x00\x00" + b"\x00" * 4


def jpeg(w=200, h=100) -> bytes:
    app0 = b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    frame = b"\xff\xc0\x00\x11\x08" + struct.pack(">HH", h, w) + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    return b"\xff\xd8" + app0 + frame + b"\xff\xd9"


def gif(w=200, h=100) -> bytes:
    return b"GIF89a" + struct.pack("<HH", w, h) + b"\x00\x00\x00;"


def webp(w=200, h=100) -> bytes:
    body = b"VP8 " + struct.pack("<I", 14) + b"\x00\x00\x00\x9d\x01\x2a" + struct.pack("<HH", w, h) + b"\x00" * 4
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body


@pytest.mark.parametrize("make, content_type", [(png, "image/png"), (jpeg, "image/jpeg"), (gif, "image/gif"), (webp, "image/webp")])
def test_each_supported_format_is_recognised_with_its_size(make, content_type):
    assert media.check(make(333, 111), BIG) == (content_type, 333, 111)


@pytest.mark.parametrize("junk", [
    b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',  # can carry scripts: refused on purpose
    b"<html><script>alert(1)</script></html>",
    b"hello world" * 50,
    b"\x89PNG\r\n\x1a\n\x00\x00",  # a signature with nothing after it
])
def test_things_that_are_not_pictures_are_refused(junk):
    with pytest.raises(ServiceError) as err:
        media.check(junk, BIG)
    assert err.value.status == 415 and "JPG, PNG, WebP or GIF" in err.value.message


def test_an_empty_upload_is_refused():
    with pytest.raises(ServiceError) as err:
        media.check(b"", BIG)
    assert err.value.status == 400


def test_the_size_limit_is_enforced_and_explained():
    with pytest.raises(ServiceError) as err:
        media.check(png() + b"0" * 2000, 1000)
    assert err.value.status == 413 and "too big" in err.value.message


def test_pictures_must_be_a_sensible_size():
    for data, words in ((png(8, 8), "too small"), (png(9000, 100), "too large"), (jpeg(100, 9000), "too large")):
        with pytest.raises(ServiceError) as err:
            media.check(data, BIG)
        assert err.value.status == 400 and words in err.value.message


def test_a_png_claiming_zero_size_is_refused():
    with pytest.raises(ServiceError):
        media.check(png(0, 0), BIG)


class FakeRequest:
    def __init__(self, chunks, declared=None):
        self._chunks = chunks
        self.headers = {} if declared is None else {"content-length": declared}

    async def stream(self):
        for chunk in self._chunks:
            yield chunk


def test_the_body_reader_stops_a_big_upload_early():
    assert asyncio.run(media.read_limited(FakeRequest([b"ab", b"cd"]), 10)) == b"abcd"
    for request in (FakeRequest([b"x"], declared="99"), FakeRequest([b"x" * 6, b"y" * 6])):
        with pytest.raises(ServiceError) as err:
            asyncio.run(media.read_limited(request, 10))
        assert err.value.status == 413
