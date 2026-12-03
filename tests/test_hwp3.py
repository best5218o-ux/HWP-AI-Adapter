"""HWP 3.0 독립 판독기(hwp3.py) — 손으로 짠 최소 3.0 문서로 글·표 격자·글자 부호·압축·암호 표지를 확인한다."""
import os
import struct
import sys
import zlib

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from hwpai import api, hwp3  # noqa: E402
from hwpai.model import Paragraph, Table  # noqa: E402

CS, PS = b"\0" * 31, b"\0" * 187
END = b"\0" + struct.pack("<HH", 0, 0) + b"\0\0" + b"\0\0\0\0" + b"\0" + CS       # 글자 수 0 = 문단 목록 끝


def para(units: bytes, nch: int) -> bytes:
    return b"\0" + struct.pack("<HH", nch, 0) + b"\0\0" + b"\0\0\0\0" + b"\0" + CS + PS + units


def text(s) -> bytes:
    return b"".join(struct.pack("<H", c) for c in s)


def box(cells, kind=0, option=0) -> bytes:
    head = struct.pack("<H", 10) + b"\0" * 4 + struct.pack("<H", 10) + b"\0" * 8
    head += b"\0\0" + b"\0" * 4 + struct.pack("<H", option) + b"\0" * 26 + b"\0" * 32 + b"\0" * 4
    head += struct.pack("<HHH", kind, len(cells), 0)
    for x, y, w, h, _ in cells:
        head += b"\0" * 4 + struct.pack("<4H", x, y, w, h) + b"\0" * 15
    for *_, t in cells:
        head += (para(text(t) + struct.pack("<H", 13), len(t) + 1) if t else b"") + END
    return head + END                                                               # 캡션 없음


def build(body: bytes, compressed=False, encrypted=False) -> bytes:
    info = bytearray(128)
    struct.pack_into("<H", info, 96, 1 if encrypted else 0)
    info[124] = 1 if compressed else 0
    rest = b"".join(struct.pack("<H", 1) + b"\0" * 40 for _ in range(7)) + struct.pack("<H", 0) + body + END
    rest += struct.pack("<II", 0, 0)
    if compressed:
        c = zlib.compressobj(9, zlib.DEFLATED, -15)
        rest = c.compress(rest) + c.flush()
    return b"HWP Document File V3.00 \x1a\x01\x02\x03\x04\x05" + bytes(info) + b"\0" * 1008 + rest


GA, NA = 0x8861, 0x9061          # 가, 나 (조합형)


def write(tmp_path, data, name="a.hwp"):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


def test_text_and_compression(tmp_path):
    body = para(text([GA, NA, 0x20, ord("A")]) + struct.pack("<H", 13), 5)
    for comp in (False, True):
        d = api.read(write(tmp_path, build(body, compressed=comp)))
        assert d.meta["format"] == "hwp3" and d.meta["compressed"] is comp
        assert [b.text for b in d.blocks] == ["가나 A"]


def test_table_grid_uses_cell_starts(tmp_path):
    # 윗줄: 0·1000 에서 시작 / 아랫줄: 0·1008 에서 시작 — 8 단위 어긋난 세로선은 서로 다른 열이다(한글 2024 와 같게)
    cells = [(0, 0, 1000, 500, [GA]), (1000, 0, 2000, 500, [NA]), (0, 500, 1008, 500, [GA]), (1008, 500, 1992, 500, [NA])]
    body = para(box(cells) + struct.pack("<H", 13), 5)
    t = next(b for b in api.read(write(tmp_path, build(body))).blocks if isinstance(b, Table))
    assert (t.nrows, t.ncols) == (2, 3)
    assert sorted((c.row, c.col, c.rowspan, c.colspan) for c in t.cells) == [(0, 0, 1, 1), (0, 1, 1, 2), (1, 0, 1, 2), (1, 2, 1, 1)]


def test_empty_sliver_cell_dropped_and_gap_filled(tmp_path):
    # 윗줄 큰 칸이 오른쪽 끝의 빈 실금 칸(너비 30)과 겹친다 — 실금 칸은 빠지고 큰 칸이 끝까지 덮는다.
    # 아랫줄은 왼쪽 칸 하나뿐이라 오른쪽 자리가 비는데, 그 자리는 빈 칸으로 채워진다.
    cells = [(0, 0, 1030, 500, [GA]), (1000, 0, 30, 500, []), (0, 500, 500, 500, [NA])]
    body = para(box(cells) + struct.pack("<H", 13), 5)
    t = next(b for b in api.read(write(tmp_path, build(body))).blocks if isinstance(b, Table))
    assert sorted((c.row, c.col, c.rowspan, c.colspan) for c in t.cells) == [(0, 0, 1, 2), (1, 0, 1, 1), (1, 1, 1, 1)]


def test_empty_hypertext_box_is_not_a_table(tmp_path):
    body = para(box([(0, 0, 1000, 500, [])], kind=3, option=0x10) + struct.pack("<H", 13), 5)
    assert not [b for b in api.read(write(tmp_path, build(body))).blocks if isinstance(b, Table)]


def test_char_codes():
    # 기대값은 한글 2024 가 같은 부호를 읽어 HWPX 로 저장한 값이다(부호 전수 표본, 2026-11-28).
    assert hwp3.hchar(0x8861) == "가" and hwp3.hchar(0x9061) == "나"
    assert hwp3.hchar(0xD3C5) == "\u1112\u119e\u11ab"   # 아래아 「ᄒᆞᆫ」 — 옛한글은 자모 여러 글자
    assert hwp3.hchar(0x3062) == "“" and hwp3.hchar(0x21B3) == "↳"
    assert hwp3.hchar(0x301C) == "\U000f080f" and hwp3.hchar(0x3041) == "\U000f082b"   # 선 그리기 → 한컴 사용자 영역
    assert hwp3.hchar(0x340D) == "～"
    assert hwp3.hchar(0xB441) == "ㅇ"                # 자음만 있는 글자는 호환 자모
    assert hwp3.hchar(0x7FFF) == "\u3000"            # 뜻 없는 부호 — 한글은 전각 빈칸으로 둔다
    assert len(hwp3._hangul_table()) == 0x10000 - 0x80


def test_encrypted_and_v2(tmp_path):
    from hwpai.hwp5 import EncryptedDocument, HwpError
    with pytest.raises(EncryptedDocument):
        api.read(write(tmp_path, build(b"", encrypted=True)))
    v2 = b"HWP Document File V2.50 \x1a\x01\x02\x03\x04\x05" + b"\0" * 2000      # 모르는 판 번호는 거절한다
    with pytest.raises(HwpError):
        api.read(write(tmp_path, v2, "b.hwp"))


def test_truncated_is_warning_not_crash(tmp_path):
    """C132: 첫 문단부터 끊긴 3.0 문서는 실패가 아니라 「확인 필요」 — 빈 본문과 끊김 알림을 돌려준다."""
    body = para(text([GA, NA]) + struct.pack("<H", 13), 3)
    doc = api.read(write(tmp_path, build(body)[:-60]))
    assert any("끊겨" in w and "문단 0개" in w for w in doc.warnings)


def test_salvage_v3_cuts_at_last_whole_paragraph(tmp_path):
    """C132: 두 번째 문단 중간에서 끊긴 문서 → 첫 문단까지 + 끝 표지로 다시 짠 3.0 바이트와 알림."""
    from hwpai.hwp3 import salvage_v3, read_hwp3
    p1 = para(text([GA, NA]) + struct.pack("<H", 13), 3)
    p2 = para(text([GA, NA, GA, NA]) + struct.pack("<H", 13), 5)
    whole = build(p1 + p2)
    cut = write(tmp_path, whole[:len(whole) - 8 - len(END) - 3])          # 둘째 문단 글자 중간
    data, note, info = salvage_v3(cut)
    assert data and info["paras"] == 1 and "문단 1개" in note
    fixed = tmp_path / "fixed.hwp"
    fixed.write_bytes(data)
    assert read_hwp3(str(fixed)).warnings == []           # 다시 짠 파일은 온전한 3.0


# ---- 0.9.2: HWP 2.1 · 2.0 · 1.x (3.0 이전) — 판독과 3.0 올림
def _pic_v2(name: bytes, plen: int) -> bytes:
    """2.x 그림 개체: 머리 8 + 주소 8 + 공통 48 + 16 + 번호 2 + 파일 이름 + 2, 이어서 캡션 문단 목록."""
    return (struct.pack("<H", 11) + b"\0" * 4 + struct.pack("<H", 11) + b"\x11" * 8 + b"\0" * 48 + b"\0" * 16
            + struct.pack("<H", 1) + name.ljust(plen, b"\0") + b"\0" * 2)


def build_v21(body: bytes) -> bytes:
    return b"HWP Document File V2.10" + build(body)[23:]


def build_v20(paras: bytes) -> bytes:
    rest = b"".join(struct.pack("<H", 1) + b"\0" * 40 for _ in range(5)) + struct.pack("<H", 0) + paras
    return b"HWP Document File V2.00 \x1a\x01\x02\x03\x04\x05" + bytes(128) + b"\0" * 1008 + rest


def para20(units: bytes, nch: int) -> bytes:
    return b"\0" + struct.pack("<HH", nch, 0) + b"\0\0" + b"\0\0\0\0" + b"\0" + b"\0" * 25 + PS + units


END20 = b"\0" + struct.pack("<HH", 0, 0) + b"\0\0" + b"\0\0\0\0" + b"\0" + b"\0" * 25


def test_v21_picture_and_upconvert(tmp_path):
    pic = _pic_v2(b"C:\\A\\B.PCX", 80) + END                      # 캡션 없음
    body = para(text([GA]) + pic + text([NA]) + struct.pack("<H", 13), 1 + 4 + 1 + 1)
    p = write(tmp_path, build_v21(body))
    d = api.read(p)
    assert d.meta["version"] == "2.10"
    assert [type(b).__name__ for b in d.blocks] == ["Paragraph", "Image", "Paragraph"]
    assert d.blocks[1].name == "B.PCX"
    up = hwp3.upconvert_v2(p)
    assert up.startswith(b"HWP Document File V3.00") and len(up) == len(build_v21(body)) - 8 + (356 - 164) + 8
    d3 = api.read(write(tmp_path, up, "up.hwp"))
    assert d3.meta["version"] == "3.00" and [getattr(b, "text", getattr(b, "name", "")) for b in d3.blocks] == ["가", "B.PCX", "나"]


def test_v20_five_languages_and_upconvert(tmp_path):
    pic = _pic_v2(b"A:\\M.PCX", 48) + END20
    paras = para20(text([GA, NA]) + pic + struct.pack("<H", 13), 2 + 4 + 1) + END20
    p = write(tmp_path, build_v20(paras))
    d = api.read(p)
    assert d.meta["version"] == "2.00" and d.blocks[0].text == "가나" and d.blocks[1].name == "M.PCX"
    d3 = api.read(write(tmp_path, hwp3.upconvert_v2(p), "up.hwp"))
    assert d3.meta["version"] == "3.00" and d3.blocks[0].text == "가나" and d3.blocks[1].name == "M.PCX"


def test_v1_text_and_upconvert(tmp_path):
    def p1(codes):
        return b"\0" * 20 + b"".join(struct.pack("<HH", c, 0) for c in codes) + struct.pack("<HH", 13, 0x8000)
    data = b"HWP Document File V1.10 \x1a\x01\x02\x03\x04\x05" + bytes(128) + p1([0, 0, GA, 0x20, NA]) + p1([]) + p1([NA]) + b"\0" * 20
    p = write(tmp_path, data)
    d = api.read(p)
    assert d.meta["version"] == "1.10" and [b.text for b in d.blocks] == ["가 나", "나"]
    d3 = api.read(write(tmp_path, hwp3.upconvert_v2(p), "up.hwp"))
    assert d3.meta["version"] == "3.00" and [b.text for b in d3.blocks] == ["가 나", "나"]


def test_old_signature_sniff(tmp_path):
    from hwpai.audit import sniff
    assert sniff(write(tmp_path, build_v20(END20)))["format"] == "hwp2"
    assert hwp3.is_hwp3(write(tmp_path, b"HWP Document File V1.10 \x1a\x01\x02\x03\x04\x05" + bytes(200), "v1.hwp"))


def test_v120_run_length_paragraphs(tmp_path):
    # 1.20: 문단 머리 20 + (글자 수 1, 속성 2)… 0 + 글자 2바이트 × 글자 수 합
    def p120(runs):
        head = b"\0" * 20 + b"".join(bytes([len(r)]) + b"\0\0" for r in runs) + b"\0"
        return head + b"".join(struct.pack("<H", c) for r in runs for c in r)
    data = (b"HWP Document File V1.20 \x1a\x01\x02\x03\x04\x05" + bytes(128)
            + p120([[GA, 0x20], [NA, 13]]) + p120([[NA, 13]]) + b"\0" * 21)
    p = write(tmp_path, data, "v120.hwp")
    d = api.read(p)
    assert d.meta["version"] == "1.20" and [b.text for b in d.blocks] == ["가 나", "나"]
    d3 = api.read(write(tmp_path, hwp3.upconvert_v2(p), "up120.hwp"))
    assert d3.meta["version"] == "3.00" and [b.text for b in d3.blocks] == ["가 나", "나"]


def test_v120_shapes_follow_hangul_truth(tmp_path):
    # 한글 2024 자동 저장 정답지로 확정한 1.20 → 3.0 규칙(쪽·문단·글자 모양)
    info = bytearray(128)
    info[7], info[9], info[11], info[13], info[15] = 10, 15, 15, 15, 20      # 위·아래·머리말·꼬리말·왼쪽(mm)
    struct.pack_into("<HH", info, 17, 2971, 2032)                              # 용지 길이 297.1mm → A4
    def p120(head, runs):
        return (bytes(head) + b"".join(bytes([len(c)]) + bytes(a) for c, a in runs) + b"\0"
                + b"".join(struct.pack("<H", x) for c, _a in runs for x in c))
    h1 = bytearray(20); h1[2], h1[3], h1[9] = 6, 4, 79                         # 양쪽, 줄 간격 덧값 4, 80칸
    h2 = bytearray(20); h2[2], h2[3], h2[5], h2[7], h2[9] = 1, 0, 0xFD, 3, 79  # 왼쪽, 들여쓰기 -3칸, 여백 3칸
    data = (b"HWP Document File V1.20 \x1a\x01\x02\x03\x04\x05" + bytes(info)
            + p120(h1, [([GA, 0xBC, 0x41], (0x20, 0x01)), ([NA], (0x40, 0x04)), ([13], (0, 0x80))])
            + p120(h2, [([NA, 13], (0, 0))]) + b"\0" * 21)
    p = write(tmp_path, data, "v120s.hwp")
    up = hwp3.upconvert_v2(p)
    v3 = up[hwp3.ID_LEN:hwp3.ID_LEN + 128]
    # 쪽: A4, 위 10mm·아래 15mm, 왼쪽 20+6mm, 오른쪽은 왼쪽과 같음(80칸이 들어감), 머리말·꼬리말 15mm
    assert struct.unpack_from("<9H", v3, 6) == (21047, 14882, 709, 1063, 1843, 1843, 1063, 1063, 0) and v3[5] == 0
    d3 = api.read(write(tmp_path, up, "up120s.hwp"))
    assert [b.text for b in d3.blocks] == ["가 A나", "나"]                      # 특수 글자 0xBC 는 한글 2024 와 같이 빈칸
    # 문단·글자 모양: 3.0 바이트를 다시 읽어 확인
    ver, info3, body, _start = hwp3._open_old(up)
    r = hwp3._R(body)
    for _ in range(7):
        r.skip(r.u16() * 40)
    assert r.u16() == 1
    r.skip(20 + hwp3.CSHAPE + hwp3.PSHAPE)
    st = {"table_no": 0, "fn_no": 0, "en_no": 0, "autonum_mark": False, "visible": False, "fn_bracket": 0,
          "ver": ver, "cshape": hwp3.CSHAPE, "salvage": True, "pshapes": []}
    hwp3._Parser(r, st).para_list()
    left, right, indent, ls = struct.unpack_from("<HHhH", st["pshapes"][0], 0)
    # 줄 폭 ⌊81×126.25⌋=10226, 본문 폭 14882-1843×2=11196 → 오른쪽 여백 970. 세로 2배 글자가 있어 500+50+18×4
    assert (left, right, indent, ls, st["pshapes"][0][11]) == (0, 970, 0, 0x8000 | 622, 6)
    left, right, indent, ls = struct.unpack_from("<HHhH", st["pshapes"][1], 0)
    assert (left, right, indent, ls, st["pshapes"][1][11]) == (378, 970, -378, 0x8000 | 300, 1)
    cs = hwp3._v1_cshape(0x20, 1, 0)                                           # 진하게: 장평 102·91, 자간 -5, 속성 2
    assert cs[2:4] == bytes([1, 0]) and cs[9:11] == bytes([102, 91]) and cs[16] == 0xFB and cs[26] == 2
    cs = hwp3._v1_cshape(0x40, 0, 0, True)                                     # 세로 2배 + 기울임: 20pt, 장평 50
    assert struct.unpack_from("<H", cs)[0] == 500 and cs[9] == 50 and cs[26] == 1
    cs = hwp3._v1_cshape(0x08, 0, 0)                                           # 역상: 흰 글자, 음영 100%
    assert cs[24] == 7 and cs[25] == 100


def test_v20_fifth_language_is_other():
    # 2.0 의 다섯째 언어는 「기타」다(한글 2024 정답지). 기호·사용자는 첫 글꼴·장평 100·자간 0
    raw = struct.pack("<H", 250) + bytes([1, 2, 3, 4, 5]) + bytes([50, 60, 70, 80, 90]) + bytes([1, 2, 3, 4, 5]) + bytes(8)
    out = hwp3._cshape_v20(raw)
    assert len(out) == hwp3.CSHAPE
    assert out[2:9] == bytes([1, 2, 3, 4, 5, 0, 0]) and out[9:16] == bytes([50, 60, 70, 80, 90, 100, 100])
    assert out[16:23] == bytes([1, 2, 3, 4, 5, 0, 0])


def test_hml_reader_and_utf16_declaration(tmp_path):
    from hwpai import hml
    body = ('<HWPML Version="2.8"><HEAD/><BODY><SECTION><P><TEXT><CHAR>가나<TAB/>다</CHAR>'
            '<TABLE RowCount="1" ColCount="2"><ROW><CELL ColAddr="0" RowAddr="0"><PARALIST><P><TEXT><CHAR>칸1</CHAR></TEXT></P></PARALIST></CELL>'
            '<CELL ColAddr="1" RowAddr="0"><PARALIST><P><TEXT><CHAR>칸2</CHAR></TEXT></P></PARALIST></CELL></ROW></TABLE>'
            '</TEXT></P></SECTION></BODY></HWPML>')
    for decl in ('<?xml version="1.0" encoding="UTF-8"?>', '<?xml version="1.0" encoding="UTF-16" standalone="no" ?>'):
        p = write(tmp_path, (decl + body).encode("utf-8"), "a.hml")
        assert hml.is_hml(p)
        d = api.read(p)
        assert d.meta["format"] == "hml" and d.blocks[0].text == "가나\t다"
        t = d.blocks[1]
        assert (t.nrows, t.ncols) == (1, 2) and [c.blocks[0].text for c in t.cells] == ["칸1", "칸2"]


def test_hml_version_relabel_for_engine(tmp_path):
    from hwpai.engines import _upconvert_old
    p = write(tmp_path, '<?xml version="1.0" encoding="UTF-8"?><HWPML Version="2.8"><HEAD/><BODY/></HWPML>'.encode(), "v28.hml")
    tmp, note = _upconvert_old(p)
    assert tmp and "2.8" in note and b'Version="2.9"' in open(tmp, "rb").read()
    os.remove(tmp)
    p = write(tmp_path, '<?xml version="1.0" encoding="UTF-8"?><HWPML Version="2.91"><HEAD/><BODY/></HWPML>'.encode(), "v291.hml")
    assert _upconvert_old(p) == (None, None)


def test_hml_doctype_entities(tmp_path):
    from hwpai import hml
    body = '<HWPML Version="2.1"><HEAD/><BODY><SECTION><P><TEXT><CHAR>가&nbsp;나&amp;다</CHAR></TEXT></P></SECTION></BODY></HWPML>'
    ok = ['<!DOCTYPE HWPML SYSTEM "Hwpml.dtd">', '<!DOCTYPE HWPML [<!ENTITY nbsp "&#160;"> <!ENTITY sp \' \'>]>']
    for i, dt in enumerate(ok):
        src = body if i else body.replace("&nbsp;", " ")
        d = api.read(write(tmp_path, ('<?xml version="1.0" encoding="UTF-8"?>' + dt + src).encode(), "d.hml"))
        assert d.blocks[0].text.replace("\xa0", " ") == "가 나&다"
    assert hml.is_hml(write(tmp_path, (ok[0] + body.replace("&nbsp;", " ")).encode(), "n.hml"))
    for bad in ('<!DOCTYPE HWPML [<!ENTITY a "&b;"><!ENTITY b "x">]>', '<!DOCTYPE HWPML [<!ENTITY x SYSTEM "file:///c:/a">]>',
                '<!DOCTYPE HWPML [<!ENTITY % p "q">]>'):
        with pytest.raises(Exception):
            api.read(write(tmp_path, ('<?xml version="1.0"?>' + bad + body.replace("&nbsp;", " ")).encode(), "b.hml"))


def test_old_summary_author_is_read_as_doc_property(tmp_path):
    """옛 형식(2.x·3.0)의 문서 요약(제목·지은이)도 문서 속성으로 읽는다 — 종전에는 「읽기 오류」로 남고 지은이를 놓쳤다."""
    from hwpai.meta import read_meta
    data = bytearray(build(para(text([GA, NA]) + struct.pack("<H", 13), 3)))
    base = 30 + 128
    def put(line, codes):
        raw = b"".join(struct.pack("<H", c) for c in codes)
        data[base + line * 112: base + line * 112 + len(raw)] = raw
    put(0, [GA, NA])                       # 제목
    put(2, [ord("K"), ord("i"), ord("m")])  # 지은이
    m = read_meta(write(tmp_path, bytes(data)))
    assert m.get("제목") == "가나" and m.get("작성자") == "Kim"
    assert "_읽기 오류" not in m
    h = tmp_path / "a.hml"
    h.write_text('<?xml version="1.0" encoding="utf-8"?><HWPML><HEAD><DOCSUMMARY><TITLE>제목</TITLE><AUTHOR>홍 길동</AUTHOR></DOCSUMMARY></HEAD><BODY/></HWPML>', encoding="utf-8")
    m2 = read_meta(str(h))
    assert m2 == {"제목": "제목", "작성자": "홍 길동"}
