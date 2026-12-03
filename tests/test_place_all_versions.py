"""0.9.4: 화면에 넣은 문서의 원래 자리 찾기 · 확인 필요 문서 옆에 두기 · HWPML 1.x 독립 대조 · 규격 밖 HML 고치기."""
import os
import shutil
import time

import pytest

from hwpai.hml1check import scan
from hwpai.hml_repair import repair
from hwpai.locate import Locator
from hwpai.settle import Settler, _sha

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = os.path.join(HERE, "..", "sample_data", "sample_plan.hwp")


def _mk(tmp, rel, data=b"x" * 100):
    p = os.path.join(tmp, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


def _files(root, rels):
    return {r: (os.path.getsize(os.path.join(root, *r.split("/"))), int(os.stat(os.path.join(root, *r.split("/"))).st_mtime * 1000)) for r in rels}


def test_locate_single_file_and_folder(tmp_path, monkeypatch):
    u = str(tmp_path / "u"); stage = str(tmp_path / "stage")
    a = _mk(u, "다운로드/계획.hwp", b"A" * 300)
    _mk(u, "바탕/함/하위/b.hml", b"B" * 500); _mk(u, "바탕/함/c.hwp", b"C" * 200)
    _mk(u, "다른곳/계획.hwp", b"Z" * 301)                       # 이름만 같은 다른 파일
    monkeypatch.setenv("HWPAI_LOCATE_ROOTS", u)
    loc = Locator(_files(u + "/다운로드", ["계획.hwp"]), None, [stage])
    assert loc.wait(20) == "찾음"
    st = _mk(stage, "계획.hwp", b"A" * 300)
    assert os.path.samefile(loc.confirm(st), u + "/다운로드")
    loc = Locator(_files(u + "/바탕/함", ["하위/b.hml", "c.hwp"]), "함", [stage])
    assert loc.wait(20) == "찾음" and os.path.samefile(loc.roots[0], u + "/바탕/함")


def test_locate_duplicates_and_wrong_content(tmp_path, monkeypatch):
    u = str(tmp_path / "u"); stage = str(tmp_path / "stage")
    a = _mk(u, "하나/같은.hwp", b"S" * 400)
    os.makedirs(u + "/둘"); shutil.copy2(a, u + "/둘/같은.hwp")
    monkeypatch.setenv("HWPAI_LOCATE_ROOTS", u)
    loc = Locator(_files(u + "/하나", ["같은.hwp"]), None, [stage])
    assert loc.wait(20) == "여러 곳" and len(loc.roots) == 2
    assert loc.confirm(_mk(stage, "같은.hwp", b"S" * 400)) is None and loc.state == "여러 곳" and len(loc.roots) == 2
    loc = Locator(_files(u + "/하나", ["같은.hwp"]), None, [stage]); loc.wait(20)
    assert loc.confirm(_mk(stage, "다름.hwp", b"T" * 400)) is None and loc.state == "못 찾음"     # 크기·시각은 같아도 내용이 다르면 고르지 않는다


def test_settle_beside_keeps_original(tmp_path):
    root, out = str(tmp_path / "r"), str(tmp_path / "o")
    src = _mk(root, "a.hwp", b"orig")
    import zipfile
    os.makedirs(out)
    with zipfile.ZipFile(out + "/a.hwpx", "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
    row = {"상태": "변환완료", "판정": "WARN", "변환본": "a.hwpx", "원본_SHA256": _sha(src), "변환본_SHA256": _sha(out + "/a.hwpx")}
    assert Settler(root + "/_원본보관").settle(root, "a.hwp", out, row)["제자리교체"].startswith("안 함")
    r = Settler(root + "/_원본보관", beside=("WARN",)).settle(root, "a.hwp", out, row)
    assert r["제자리교체"].startswith("옆에 둠") and os.path.exists(root + "/a.hwpx") and os.path.exists(src)
    assert not os.path.exists(root + "/_원본보관/a.hwp")


HML1 = ('<!DOCTYPE HWPML SYSTEM "hwpml.dtd">\n<HWPML VER="HWPML1.1" CODE="KS">\n<HEAD><SUMMATION><TITLE>머리 제목</TITLE></SUMMATION></HEAD>\n<BODY>\n'
        '<P><PSTYLE ALIGN="3"><TEXT><CHAR SIZE="250">첫 문단 &lt;시험&gt;</CHAR></TEXT></P>\n'
        '<P><TEXT><CHAR><CTRLCODE><BOX><CELL HPOSX="0" HPOSY="0" HWIDTH="1000" HHEIGHT="300"><P><TEXT><CHAR>칸 하나</CHAR></TEXT></P></CELL>'
        '<CELL HPOSX="1000" HPOSY="0" HWIDTH="1000" HHEIGHT="300"><P><TEXT><CHAR>칸 둘</CHAR></TEXT></P></CELL></CTRLCODE></CHAR></TEXT></P>\n'
        '</BODY>\n</HWPML>\n').encode("cp949")


def test_hml1_independent_scan_matches_reader(tmp_path):
    s = scan(HML1)
    assert s["tables"] == 1 and s["cells"] == 2 and s["unsupported"] == 0 and sum(s["chars"].values()) == len("첫문단<시험>칸하나칸둘")
    p = tmp_path / "a.hml"; p.write_bytes(HML1)
    from hwpai import read
    d = read(str(p))
    assert d.meta.get("hml1_independent") is True and not d.warnings
    q = tmp_path / "b.hml"; q.write_bytes(HML1.replace("칸 둘".encode("cp949"), "칸 둘".encode("cp949") + b"<CTRLCODE><DATA><DRAWOBJECT><DRAWPOLYGON></DRAWPOLYGON></DRAWOBJECT></CTRLCODE>"))
    d = read(str(q))
    assert any("옮기지 못함" in w for w in d.warnings)        # 글상자·선이 아닌 개체는 알린다


@pytest.mark.parametrize("xml,word", [
    ('<HWPML Version="2.9"><BODY><SECTION Id="0"><P ParaShape="3"><TEXT CharShape="2"><CHAR>머리 없음</CHAR></TEXT></P></SECTION></BODY></HWPML>', "HEAD"),
    ('<HWPML Version="2.9"><HEAD SecCnt="1"><MAPPINGTABLE/></HEAD><BODY><SECTION Id="0"><P><TEXT><CHAR>앞&nbsp;뒤</CHAR></TEXT></P></SECTION></BODY></HWPML>', "글자 개체"),
    ('<HWPML Version="2.9"><HEAD SecCnt="1"><MAPPINGTABLE/></HEAD><BODY><SECTION Id="0"><P><TEXT><CHAR>끝까지</CHAR></TEXT></P><P><TEXT><CHAR>끊', "끊겨"),
])
def test_hml_repair(xml, word):
    fixed, notes = repair(xml.encode("utf-8"))
    assert fixed and any(word in n for n in notes)
    import xml.etree.ElementTree as ET
    root = ET.fromstring(fixed)
    assert root.find("HEAD") is not None and root.find("BODY/SECTION/P") is not None


def test_hml_repair_leaves_good_document_alone():
    ok = '<HWPML Version="2.9"><HEAD SecCnt="1"><MAPPINGTABLE/></HEAD><BODY><SECTION Id="0"><P><TEXT><CHAR>멀쩡</CHAR></TEXT></P></SECTION></BODY></HWPML>'
    assert repair(ok.encode("utf-8")) == (None, [])


def test_locate_falls_back_when_mtime_differs(tmp_path, monkeypatch):
    u = str(tmp_path / "u"); stage = str(tmp_path / "stage")
    _mk(u, "곳/문서.hwp", b"M" * 321)
    monkeypatch.setenv("HWPAI_LOCATE_ROOTS", u)
    loc = Locator({"문서.hwp": (321, 1000)}, None, [stage])            # 브라우저가 알려 준 시각이 디스크와 다른 경우
    assert loc.wait(20) == "찾음" and loc.use_mtime is False
    assert os.path.samefile(loc.confirm(_mk(stage, "문서.hwp", b"M" * 321)), u + "/곳")


def test_open_explorer_window_decides_between_duplicates(tmp_path, monkeypatch):
    u = str(tmp_path / "u"); stage = str(tmp_path / "stage")
    a = _mk(u, "아주/깊은/곳/같은.hwp", b"D" * 777)
    os.makedirs(u + "/다른"); shutil.copy2(a, u + "/다른/같은.hwp")
    monkeypatch.setenv("HWPAI_LOCATE_ROOTS", u)
    monkeypatch.setenv("HWPAI_EXPLORER_FOLDERS", u + "/아주/깊은/곳")      # 탐색기에 열려 있는 폴더
    loc = Locator(_files(u + "/다른", ["같은.hwp"]), None, [stage])
    assert loc.wait(20) == "찾음" and loc.via == "탐색기 창" and loc.scanned == 0
    assert os.path.samefile(loc.roots[0], u + "/아주/깊은/곳")
    # 폴더를 넣은 경우: 창 폴더 안의 같은 이름 폴더
    _mk(u, "창/보고함/x.hwp", b"X" * 55)
    monkeypatch.setenv("HWPAI_EXPLORER_FOLDERS", u + "/창")
    loc = Locator(_files(u + "/창/보고함", ["x.hwp"]), "보고함", [stage])
    assert loc.wait(20) == "찾음" and os.path.samefile(loc.roots[0], u + "/창/보고함")
    # 브라우저 시각이 디스크와 달라도 열린 창의 폴더면 찾는다
    loc = Locator({"x.hwp": (55, 1000)}, "보고함", [stage])
    assert loc.wait(20) == "찾음" and loc.via == "탐색기 창" and loc.use_mtime is False


def test_cut_hml_with_relabelled_version_is_repaired(tmp_path):
    """0.9.4: 판 표기(2.8)를 바꿔 넘기는 HML 이 끊겨 있어도 고쳐서 변환한다(종전: 실패)."""
    from hwpai import engines
    body = "".join(f"<P><TEXT><CHAR>줄 {i}</CHAR></TEXT></P>" for i in range(40))
    xml = ('<?xml version="1.0" encoding="UTF-8"?><HWPML Version="2.8" SubVersion="8.0.0.0" Style="embed">'
           '<HEAD SecCnt="1"></HEAD><BODY><SECTION Id="0">' + body + "</SECTION></BODY></HWPML>").encode("utf-8")
    src = tmp_path / "cut.hml"
    src.write_bytes(xml[: len(xml) * 7 // 10])
    assert engines._is_hml2(str(src))
    up, note = engines._repair_hml(str(src))
    assert up and "끊겨" in note
    try:
        assert b'Version="2.9"' in open(up, "rb").read()[:400]
    finally:
        engines._rm(up)
