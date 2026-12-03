"""C122: 변경 추적 정의의 숨김 값은 삽입·삭제(26바이트)의 22, 글자·문단 모양 변경(30바이트)의 26 에 있다.
모양 변경 22 자리 값은 0~218 의 바뀐 모양 ID, 한글 2024 저장본 hide 는 모두 0.
22 를 숨김으로 읽던 판은 모양 ID 가 1 인 6건을 hide="1" 로 쓰고, 그 구간의 글을 「안 보이는 글」로 뺐다."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
from hwpai import hwp5 as H


def _rec(tag, payload):
    return struct.pack("<I", tag | (0 << 10) | (len(payload) << 20)) + payload


def _track(kind, at22, tail=None):
    pl = struct.pack("<I", kind) + struct.pack("<5H", 2026, 11, 28, 9, 0) + struct.pack("<H", 1) + b"\0\0" + struct.pack("<I", 0) + struct.pack("<I", at22)
    if tail is not None:
        pl += struct.pack("<I", tail)
    return _rec(H.T_DOC_TRACK_CHANGE, pl)


def test_shape_change_id_is_not_hide():
    data = _track(0x10, 0) + _track(0x11, 1) + _track(0x12, 1, 0) + _track(0x13, 1, 0) + _track(0x12, 144, 0)
    info = H.DocInfo(data)
    assert info.track_changes == [(0x10, 0), (0x11, 1), (0x12, 0), (0x13, 0), (0x12, 0)]


def test_shape_change_never_hides_text():
    info = H.DocInfo(_track(0x12, 1, 0))
    reader = H.SectionParser.__new__(H.SectionParser)
    reader.info = info
    text = "가나다".encode("utf-16-le")
    rng = struct.pack("<III", 0, 3, (0x12 << 24) | 1)
    vis, dropped = reader._visible_text(text, rng)
    assert vis == text and not dropped
