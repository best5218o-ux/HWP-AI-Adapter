from hwpai.audit import _looks_like_media
import zlib


def test_media_heads():
    assert _looks_like_media(b"\xff\xd8\xff\xe1" + b"0" * 60)
    assert _looks_like_media(b"\x89PNG\r\n\x1a\n" + b"0" * 60)
    assert _looks_like_media(b"BM" + b"0" * 60)
    assert _looks_like_media(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 60)


def test_corrupt_stream_is_not_media():
    # 압축이 풀리지 않은 채 남은 날 바이트(00482 꼴) — 그림 형식이 아니다
    raw = zlib.compress(b"\xff\xd8\xff\xe0" + b"x" * 500)[2:][::-1]
    assert not _looks_like_media(raw[:512])
    assert not _looks_like_media(b"")
