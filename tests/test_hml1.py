"""HWPML 1.x(한글 97 HML) → 2.9 옮김 시험. 합성 표본(tests/data/hml1_sample.hml)만 쓴다."""
import os
import xml.etree.ElementTree as ET

from hwpai.hml1 import is_hml1, to_hml29

HERE = os.path.dirname(__file__)
SAMPLE = os.path.join(HERE, "data", "hml1_sample.hml")


def _data():
    with open(SAMPLE, "rb") as f:
        return f.read()


def test_detect():
    d = _data()
    assert is_hml1(d[:4096])
    assert not is_hml1(b'<?xml version="1.0"?><HWPML Version="2.9">')


def test_convert_is_wellformed_29():
    out, lost = to_hml29(_data())
    root = ET.fromstring(out)
    assert root.tag == "HWPML" and root.get("Version") == "2.9"
    text = "".join(t.text or "" for t in root.iter("CHAR"))
    assert "제목 문단 <시험>" in text
    assert "본문 첫 줄" in text
    assert lost >= 0


def test_drawing_textbox_and_line_become_shapes():
    """C131: 한글 97 HML 의 그리기 개체(글상자·선)를 2.9 RECTANGLE(DRAWTEXT)·LINE 으로 옮긴다.
    값은 HWP 3.0 표 44(기준 위치·피함·위치)·표 69(선 색 무색 표식 0x10000000) 규칙과 같다. 합성 표본만 쓴다."""
    from hwpai.hml1 import to_hml29
    with open(os.path.join(HERE, "data", "hml1_draw.hml"), "rb") as f:
        x, lost = to_hml29(f.read())
    t = x.decode("utf-8")
    assert lost == 0
    assert t.count("<RECTANGLE ") == 1 and t.count("<LINE ") == 1
    rect = t[t.index("<RECTANGLE "):t.index("</RECTANGLE>")]
    assert 'Width="55524"' in rect and 'Height="6976"' in rect                 # 13881·1744 hunit ×4
    assert 'HorzRelTo="Paper"' in rect and 'HorzOffset="2004"' in rect and 'VertOffset="3000"' in rect
    assert 'TextWrap="Square"' in rect                                         # ARRANGED = 어울림
    assert "<LINESHAPE" not in rect                                            # 무색 선 = 선 없음
    assert 'FaceColor="16777215"' in rect and 'VertAlign="Top"' in rect
    assert "시험 제목 글상자" in rect
    line = t[t.index("<LINE "):t.index("</LINE>")]
    assert 'EndX="5104"' in line and 'EndY="4140"' in line and 'Width="100"' in line
