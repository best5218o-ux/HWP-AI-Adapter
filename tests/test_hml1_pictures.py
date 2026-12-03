"""0.9.5: 한글 97 HML(HWPML 1.x)의 그림을 실제 그림으로 옮긴다.

- 문서 꼬리 <INFOBLOCK CODE="1" SIZE="n"> (HWP 3.0 추가 정보 블록 #1 꼴: 이름 16 + 예약 16 + 그림 바이트)
  — 바이트 그대로 · Base64 · 16진 세 꼴
- 특허청 전자출원 HML 꼴: <data name="x.jpg" width=.. height=.. w2=.. h2=..> + 같은 폴더의 그림 파일
- PCX 는 BMP 로 풀어 넣는다(그림 내용 그대로)
- 그림 자료를 못 찾으면 자리만 두고 「확인 필요」 + 찾을 이름을 알린다
"""
import base64
import binascii
import os
import struct
import zipfile

import pytest

from hwpai import hml as H
from hwpai.hml1 import to_hml29
from hwpai.hml1pic import kind, pcx_to_bmp, pixel_size

JPG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9PDkzODdASFxOQERXRTc4UG1RV19iZ2hnPk1xeXBkeFxlZ2P/2wBDARESEhgVGC8aGi9jQjhCY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2P/wAARCAAGAAgDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDFoooryz7w/9k=")


def _pcx(w=6, h=4):
    """8비트 팔레트 PCX(RLE): 칸마다 색 번호 1, 팔레트 1 = 파랑."""
    hdr = bytearray(128)
    hdr[0], hdr[1], hdr[2], hdr[3] = 0x0A, 5, 1, 8
    hdr[4:12] = struct.pack("<HHHH", 0, 0, w - 1, h - 1)
    hdr[65] = 1
    hdr[66:68] = struct.pack("<H", w)
    body = b"".join(bytes([0xC0 | w, 1]) for _ in range(h))
    pal = bytearray(768)
    pal[3:6] = b"\x00\x00\xff"
    return bytes(hdr) + body + b"\x0c" + bytes(pal)


HEAD = ('<!DOCTYPE HWPML SYSTEM "hwpml.dtd">\n<HWPML VER="HWPML1.1" CODE="KS">\n<HEAD><INFORMATION PAPER="A4">'
        '<FONTLIST><KORFONT N="1"><FONT ID="0">명조</FONT></KORFONT></FONTLIST></HEAD>\n<BODY>\n'
        '<P><PSTYLE ALIGN="6"><TEXT><CHAR SIZE="250"><FONTID KOR="0">앞 문단</FONTID></CHAR></TEXT></P>\n'
        '<P><PSTYLE ALIGN="6"><TEXT><CTRLCODE ID="IMAGE"><DATA TYPE="2" ANCHOR="PARA" TXTFLOW="OCCUPY" XPOS="0" YPOS="0"'
        ' WIDTH="1800" HEIGHT="1350" NAME="E$$00000.jpg"><CAPTION></CAPTION></CTRLCODE></TEXT></P>\n'
        '<P><PSTYLE ALIGN="6"><TEXT><CTRLCODE ID="IMAGE"><DATA TYPE="2" ANCHOR="CHAR" WIDTH="900" HEIGHT="600"'
        ' NAME="E$$00001.pcx"><CAPTION></CAPTION></CTRLCODE><CHAR SIZE="250"><FONTID KOR="0">뒤 글</FONTID></CHAR></TEXT></P>\n'
        '</BODY>\n')


def _block(name, img):
    return name.encode("cp949").ljust(16, b"\0") + b"\0" * 16 + img


def _write_h97(path, enc):
    out = HEAD.encode("cp949") + b"<TAIL>"
    for bl in (_block("E$$00000.jpg", JPG), _block("E$$00001.pcx", _pcx())):
        p = {"raw": bl, "b64": base64.b64encode(bl), "hex": binascii.hexlify(bl)}[enc]
        out += b'<INFOBLOCK CODE="1" SIZE="%d">' % len(bl) + p + b"</INFOBLOCK>\n"
    path.write_bytes(out + b"</TAIL></HWPML>\n")


def test_kinds_and_sizes():
    assert kind(JPG) == "jpg" and pixel_size(JPG, "jpg") == (8, 6)
    pcx = _pcx()
    assert kind(pcx) == "pcx" and pixel_size(pcx, "pcx") == (6, 4)
    bmp = pcx_to_bmp(pcx)
    assert kind(bmp) == "bmp" and pixel_size(bmp, "bmp") == (6, 4)
    assert bmp[54:57] == b"\xff\x00\x00"               # BMP 는 BGR — 파랑


@pytest.mark.parametrize("enc", ["raw", "b64", "hex"])
def test_embedded_pictures_all_encodings(tmp_path, enc):
    src = tmp_path / f"h97_{enc}.hml"
    _write_h97(src, enc)
    xml = to_hml29(src.read_bytes(), str(src))[0].decode("utf-8")
    assert xml.count("<PICTURE ") == 2 and 'Format="jpg"' in xml and 'Format="bmp"' in xml
    assert 'TreatAsChar="false"' in xml and 'TreatAsChar="true"' in xml       # ANCHOR PARA / CHAR
    assert '<SIZE Height="5400" HeightRelTo="Absolute" Protect="false" Width="7200"' in xml   # hunit ×4
    doc = H.read_hml(str(src))
    assert doc.meta.get("hml1_independent") is True, doc.warnings
    assert not [w for w in doc.warnings if "그림" in w]
    jpgs = [doc.image_bytes(n) for n in doc.images]
    assert JPG in jpgs                                   # 바이트 그대로


def test_kipo_side_files(tmp_path):
    """특허청 전자출원 HML: 그림은 같은 폴더의 파일, width/height=점(96dpi), w2/h2=포인트."""
    src = tmp_path / "kipo.hml"
    src.write_bytes(('<!DOCTYPE HWPML SYSTEM>\n<HWPML VER="HWPML1.1" CODE=KS>\n<HEAD><information><fontlist><korfont n=1>'
                     '<font id=0>신명조</font></korfont></fontlist></information></HEAD>\n<BODY>\n'
                     '<p styleid=0><pstyle indent=0 lspace=160 align=justified><text>앞 </text><ctrlcode id=image>'
                     '<data name="pat00001.jpg" type=2 width=8 height=6 w2=6 h2=5 align=bottom></ctrlcode><text> 뒤</text></p>\n'
                     '<p styleid=0><pstyle align=justified><ctrlcode id=box><box type=table maxcol=2><tr>'
                     '<CELL CSTART=0 CWIDTH=4000 COLBEGIN=1 COLSPAN=1 ROWBEGIN=1 ROWSPAN=2 ALIGN="LEFT"><p styleid=0><text>가</text></P></cell>'
                     '<CELL CSTART=4000 CWIDTH=4000 COLBEGIN=2 COLSPAN=1 ROWBEGIN=1 ROWSPAN=1><p styleid=0><text>나</text></P></cell>'
                     '</tr><tr><CELL CSTART=0 CWIDTH=4000 COLBEGIN=1 COLSPAN=1 ROWBEGIN=2 ROWSPAN=1 MERGECONT=1><p styleid=0><text></text></P></cell>'
                     '<CELL CSTART=4000 CWIDTH=4000 COLBEGIN=2 COLSPAN=1 ROWBEGIN=2 ROWSPAN=1><p styleid=0><text>다</text></P></cell>'
                     '</tr></box></ctrlcode><tail align=justified><text>표 뒤</text></tail></p>\n</BODY></HWPML>').encode("cp949"))
    (tmp_path / "PAT00001.JPG").write_bytes(JPG)          # 이름 대소문자가 달라도 찾는다
    xml = to_hml29(src.read_bytes(), str(src))[0].decode("utf-8")
    assert xml.count("<PICTURE ") == 1 and 'TreatAsChar="true"' in xml
    assert '<SIZE Height="500" HeightRelTo="Absolute" Protect="false" Width="600"' in xml      # 포인트 ×100
    assert 'RowCount="2" ColCount="2"' in xml and 'RowSpan="2" Width="20000"' in xml           # 1/1440인치 ×5
    assert "표 뒤" in xml
    doc = H.read_hml(str(src))
    assert doc.meta.get("hml1_independent") is True, doc.warnings
    assert [doc.image_bytes(n) for n in doc.images] == [JPG]


def test_missing_picture_is_reported(tmp_path):
    src = tmp_path / "nopic.hml"
    src.write_bytes(HEAD.encode("cp949") + b"</HWPML>\n")
    xml = to_hml29(src.read_bytes(), str(src))[0].decode("utf-8")
    assert "<PICTURE " not in xml and xml.count("<RECTANGLE ") == 2
    doc = H.read_hml(str(src))
    msg = " ".join(doc.warnings)
    assert "그림 자료를 찾지 못해" in msg and "E$$00000.jpg" in msg and "같은 폴더" in msg
    assert doc.meta.get("hml1_independent") is True


def test_convert_end_to_end(tmp_path):
    """엔진까지 통과: HWPX 에 그림 두 개(jpg·bmp)가 들고 판정은 PASS."""
    from hwpai.batch import BatchConverter
    d = tmp_path / "in"
    d.mkdir()
    _write_h97(d / "a.hml", "raw")
    out = tmp_path / "out"
    s = BatchConverter(str(d), str(out), log=lambda *a, **k: None).run()
    assert s["verdict"] == {"PASS": 1}, s
    z = zipfile.ZipFile(out / "a.hwpx")
    bins = sorted(n for n in z.namelist() if n.startswith("BinData/"))
    assert sorted(os.path.splitext(n)[1] for n in bins) == [".bmp", ".jpg"]
    assert z.read([n for n in bins if n.endswith(".jpg")][0]) == JPG


def test_kipo_end_to_end_side_files(tmp_path):
    """엔진까지: 옆 파일 그림도 HWPX 에 든다(경량판 엔진 경로가 원본 위치를 넘기지 않던 것 회귀 시험)."""
    from hwpai.batch import BatchConverter
    d = tmp_path / "in"
    d.mkdir()
    (d / "k.hml").write_bytes(('<!DOCTYPE HWPML SYSTEM>\n<HWPML VER="HWPML1.1" CODE=KS>\n<HEAD><information><fontlist><korfont n=1>'
                               '<font id=0>신명조</font></korfont></fontlist></information></HEAD>\n<BODY>\n'
                               '<p styleid=0><pstyle align=justified><text>앞 </text><ctrlcode id=image>'
                               '<data name="pct00001.jpg" type=2 width=8 height=6 w2=6 h2=5></ctrlcode><text> 뒤</text></p>\n'
                               '</BODY></HWPML>').encode("cp949"))
    (d / "pct00001.jpg").write_bytes(JPG)
    out = tmp_path / "out"
    s = BatchConverter(str(d), str(out), log=lambda *a, **k: None).run()
    assert s["verdict"] == {"PASS": 1}, s
    z = zipfile.ZipFile(out / "k.hwpx")
    assert [z.read(n) for n in z.namelist() if n.startswith("BinData/")] == [JPG]
