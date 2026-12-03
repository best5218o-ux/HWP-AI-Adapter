"""0.9.5: 한글 97 HML(HWPML 1.x)의 그리기 개체를 모양 그대로 옮긴다.

근거
- 요소·속성 이름과 차례: 한컴 오피스 2024 의 HML 1.x 필터(EtcDocGroup.DFT)의 쓰기 서식과 판독기 속성 표
  (DRAWCOMMONINFO 의 SLINEKIND = 선 종류, MLINEKIND = 끝 화살표, ELINEKIND = 시작 화살표 … ROUNDEDGE·PANEDGE·
  HALFCIRCLEEDGE·AUTOSIZEBITMAP·ETC·VERALIGN·LINKINFO), 점 덤프 <DUMPCODE SIZE=n>(x,y int32 차례),
  포함 그림 <IMAGEDUMP SIZE=n>16진</IMAGEDUMP>.
- 값의 뜻: HWP 3.0 그리기 개체(표 68~79) = 엔진 3.0 판독기와 같은 규칙.
- 호: 한글 2024 가 HWP 3.0 호(호 정보 0~3, 부채꼴)를 HWPX 로 옮긴 결과 — 기하는 늘 중심 (0,0)·제1축 (0,h)·제2축 (w,0),
  호 정보 bit0·bit1 은 좌우·상하 뒤집기, 부채꼴 테두리는 PIE (2026-12-03 실측).
- 묶음 안 개체·회전: 한글 2024 가 HWP 3.0 원본(공개 표본, 묶음 개체 1,390개)을 HWPX 로 옮긴 결과 — 묶음 안 개체의 자리는
  그림 틀 기준 절대 위치(offset = transMatrix 이동), 묶음 자신은 (0,0), 회전·기울임은 모양의 점에 굳히고 행렬은 단위.
- 변형된 타원(종류 8)·변형된 호(종류 9)·회전 정보가 붙은 보통 호: 한글 2024 가 HWP 3.0 원본을 옮긴 결과(2026-12-03 실측) —
  종류 8 은 자르기 점과 무관하게 온 타원(HasArcProperty 0), 종류 9 는 제1축 P0·제2축 P2·중심 P0+P2−P1,
  보통 호(종류 4)에 붙은 평행사변형은 기하에 쓰지 않는다.
- 무색 표식 0x10000000: 한글이 HWP 3.0 타원·호를 옮긴 결과에 면이 없다(실측). 글상자는 흰 면.
"""
import re
import struct
import zipfile

import pytest

from hwpai.batch import BatchConverter
from hwpai.hml1 import to_hml29

HEAD = ('<!DOCTYPE HWPML SYSTEM "hwpml.dtd">\n<HWPML VER="HWPML1.1" CODE="KS">\n<HEAD><INFORMATION PAPER="A4">'
        '<FONTLIST><KORFONT N="1"><FONT ID="0">명조</FONT></KORFONT></FONTLIST></HEAD>\n<BODY>\n')
W, H = 3600, 1800


def common(w=W, h=H, extra="", **kv):
    a = {"WIDTH": w, "HEIGHT": h, "XSIZE": w, "YSIZE": h, "SLINEKIND": 1, "LINECOLOR": 0, "LINETHICK": 20,
         "FACECOLOR": 0xFFFFFF, "LINKINFO": 0}
    a.update(kv)
    return "<DRAWCOMMONINFO " + " ".join(f"{k}={v}" for k, v in a.items()) + ">\n" + extra + "</DRAWCOMMONINFO>\n"


def draw(body, w=W, h=H):
    return ('<P><PSTYLE ALIGN="6"><TEXT><CTRLCODE ID=IMAGE>\n<DRAWOBJECT>\n'
            f'<DRAWHEADER OBJECTNUM=1 ZORDER=0 SX=0 SY=0 EX={w} EY={h}>\n{body}</DRAWOBJECT>\n'
            f'<DATA TYPE=3 ANCHOR=CHAR TXTFLOW=OCCUPIED XPOS=0 YPOS=0 WIDTH={w} HEIGHT={h}>\n'
            '<CAPTION><P></P></CAPTION></CTRLCODE>\n</TEXT></P>\n')


def dump(pts, kinds=None):
    b = b"".join(struct.pack("<ii", x, y) for x, y in pts) + (bytes(kinds) if kinds else b"")
    return f'<DUMPCODE SIZE={len(b)}>\n' + " ".join("%02x" % c for c in b) + '\n</DUMPCODE>\n'


def convert(tmp_path, body, name="a.hml"):
    d = tmp_path / "in"
    d.mkdir(exist_ok=True)
    (d / name).write_bytes((HEAD + body + "</BODY></HWPML>\n").encode("cp949"))
    out = tmp_path / "out"
    s = BatchConverter(str(d), str(out), log=lambda *a, **k: None).run()
    z = zipfile.ZipFile(out / name.replace(".hml", ".hwpx"))
    return s, z.read("Contents/section0.xml").decode("utf-8"), z


def test_kinds_geometry(tmp_path):
    tri = [(0, H), (W // 2, 0), (W, H)]
    wave = [(0, H), (W // 2, 0), (W, H)]
    body = (draw(f'<DRAWQUADRANGLE>\n{common(ETC=1)}</DRAWQUADRANGLE>\n')
            + draw(f'<DRAWQUADRANGLE>\n{common(HALFCIRCLEEDGE=1)}</DRAWQUADRANGLE>\n')
            + draw(f'<DRAWELLIPSE>\n{common()}</DRAWELLIPSE>\n')
            + draw(f'<DRAWARC ARCINFO=3>\n{common(PANEDGE=1)}</DRAWARC>\n')
            + draw(f'<DRAWPOLYGON POINTNUM=3>\n{common()}{dump(tri)}</DRAWPOLYGON>\n')
            + draw(f'<DRAWCURVE2 POINTNUM=3>\n{common()}{dump(wave, [1, 0, 1])}</DRAWCURVE2>\n')
            + draw(f'<DRAWLINE LINEINFO=1>\n{common()}</DRAWLINE>\n'))
    s, x, _z = convert(tmp_path, body)
    assert s["verdict"] == {"PASS": 1}, s
    assert re.findall(r'<hp:rect\b[^>]*ratio="(\d+)"', x) == ["10", "50"]                 # 둥근 10% · 반원 50%
    e = re.search(r"<hp:ellipse\b.*?</hp:ellipse>", x, re.S).group(0)
    assert '<hc:center x="7200" y="3600"/>' in e and '<hc:ax1 x="7200" y="0"/>' in e and '<hc:ax2 x="14400" y="3600"/>' in e
    a = re.search(r"<hp:arc\b.*?</hp:arc>", x, re.S).group(0)
    assert 'type="PIE"' in a and '<hc:center x="0" y="0"/>' in a and '<hc:ax1 x="0" y="7200"/>' in a
    assert '<hc:ax2 x="14400" y="0"/>' in a and '<hp:flip horizontal="1" vertical="1"/>' in a
    p = re.search(r"<hp:polygon\b.*?</hp:polygon>", x, re.S).group(0)
    assert re.findall(r'<hc:pt x="(\d+)" y="(\d+)"/>', p) == [("0", "7200"), ("7200", "0"), ("14400", "7200")]
    c = re.search(r"<hp:curve\b.*?</hp:curve>", x, re.S).group(0)
    assert re.findall(r'<hp:seg type="(\w+)"', c) == ["CURVE", "LINE"]                    # 곡선2: 점마다 1=곡선 0=직선
    ln = re.search(r"<hp:line\b.*?</hp:line>", x, re.S).group(0)
    assert '<hc:startPt x="14400" y="0"/>' in ln and '<hc:endPt x="0" y="7200"/>' in ln     # 좌우 뒤집기


def test_hex_dumps_are_not_text(tmp_path):
    body = draw(f'<DRAWPOLYGON POINTNUM=3>\n{common()}{dump([(0, 0), (W, 0), (0, H)])}</DRAWPOLYGON>\n')
    from hwpai import hml as Hm
    p = tmp_path / "p.hml"
    p.write_bytes((HEAD + body + "</BODY></HWPML>\n").encode("cp949"))
    doc = Hm.read_hml(str(p))
    assert doc.meta.get("hml1_independent") is True, doc.warnings
    assert not doc.warnings


def test_fill_marker_and_line_meaning(tmp_path):
    body = (draw(f'<DRAWELLIPSE>\n{common(FACECOLOR=0x10000000, SLINEKIND=0, LINETHICK=25)}</DRAWELLIPSE>\n')
            + draw(f'<DRAWLINE LINEINFO=0>\n{common(MLINEKIND=5, ELINEKIND=1)}</DRAWLINE>\n'))
    s, x, _z = convert(tmp_path, body)
    e = re.search(r"<hp:ellipse\b.*?</hp:ellipse>", x, re.S).group(0)
    assert "fillBrush" not in e                                       # 무색 표식 = 채우기 없음
    assert re.search(r'<hp:lineShape\b[^>]*width="100"[^>]*style="SOLID"', e)   # 선 종류 0 + 굵기 → 실선, 25×4
    ls = re.search(r"<hp:line\b.*?<hp:lineShape\b[^>]*/>", x, re.S).group(0)
    assert 'headStyle="ARROW"' in ls and 'tailStyle="FILLED_CIRCLE"' in ls  # 시작 1 · 끝 5 (엔진 3.0 판독기와 같은 짝)


def test_group_rotation_gradient(tmp_path):
    kid = lambda tag, x: (f'<{tag}>\n<DRAWCOMMONINFO POSX={x} POSY=0 WIDTH={W // 2} HEIGHT={H} ABSX={x} ABSY=0'
                          f' SLINEKIND=1 LINECOLOR=0 LINETHICK=20 FACECOLOR=16777215>\n</DRAWCOMMONINFO>\n</{tag}>\n')
    grp = f'<DRAWCONTAINER>\n{common()}' + kid("DRAWELLIPSE", 0) + kid("DRAWQUADRANGLE", W // 2) + '</DRAWCONTAINER>\n'
    rot = f'<DRAWROTATION CENTERX={W // 2} CENTERY={H // 2} PARALL1=0 PARALL2={H} PARALL3=0 PARALL4=0 PARALL5={W} PARALL6=0>\n'
    grad = '<DRAWGRADATION FROMCOLOR=255 TOCOLOR=16711680 STYLE=2 ANGLE=45 CETERX=10 CENTERY=20 FRAME=30>\n'
    body = (draw(grp) + draw(f'<DRAWELLIPSE>\n{common(ETC=(1 << 16) | (1 << 17), extra=rot + grad)}</DRAWELLIPSE>\n'))
    s, x, _z = convert(tmp_path, body)
    assert s["verdict"] == {"PASS": 1}, s
    g = re.search(r"<hp:container\b.*?</hp:container>", x, re.S).group(0)
    kids = re.findall(r'<hp:(ellipse|rect)\b[^>]*groupLevel="(\d)".*?<hc:transMatrix [^>]*e3="(\d+)"', g, re.S)
    assert kids == [("ellipse", "1", "0"), ("rect", "1", "7200")]                      # 그림 틀 기준 절대 자리 ×4
    e = re.findall(r"<hp:ellipse\b.*?</hp:ellipse>", x, re.S)[-1]
    # 회전: 한글이 HWP 3.0 을 옮길 때처럼 점을 평행사변형으로 옮겨 굳힌다(행렬은 단위)
    assert '<hc:center x="7200" y="3600"/>' in e and '<hc:ax1 x="0" y="3600"/>' in e and '<hc:ax2 x="7200" y="0"/>' in e
    assert '<hc:scaMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>' in e
    gr = re.search(r"<hc:gradation\b[^>]*>", e).group(0)
    assert 'type="RADIAL"' in gr and 'angle="45"' in gr and 'centerX="10"' in gr and 'step="30"' in gr
    assert re.findall(r'<hc:color value="(#\w+)"', e) == ["#FF0000", "#0000FF"]


def test_imagedump_picture(tmp_path):
    from test_hml1_pictures import JPG
    pic = ('<P><PSTYLE ALIGN="6"><TEXT><CTRLCODE ID=IMAGE>\n<DATA NAME="E$$00000.jpg" TYPE=2 ANCHOR=CHAR TXTFLOW=OCCUPIED'
           ' XPOS=0 YPOS=0 WIDTH=2400 HEIGHT=1600>\n'
           f'<IMAGEDUMP SIZE={len(JPG)}>\n' + JPG.hex() + '\n</IMAGEDUMP>\n<CAPTION><P></P></CAPTION></CTRLCODE>\n</TEXT></P>\n')
    s, x, z = convert(tmp_path, pic)
    assert s["verdict"] == {"PASS": 1}, s
    bins = [n for n in z.namelist() if n.startswith("BinData/")]
    assert len(bins) == 1 and z.read(bins[0]) == JPG


def test_modified_ellipse_and_arc(tmp_path):
    rot = f'<DRAWROTATION CENTERX={W // 2} CENTERY={H // 2} PARALL1=0 PARALL2={H} PARALL3={W // 2} PARALL4=0 PARALL5={W} PARALL6=0>\n'
    body = (draw(f'<DRAWELLIPSE2 SX={W} SY={H // 2} EX={W // 2} EY=0>\n{common()}</DRAWELLIPSE2>\n')
            + draw(f'<DRAWARC2>\n{common()}</DRAWARC2>\n')
            + draw(f'<DRAWARC2>\n{common(ETC=1 << 17, extra=rot)}</DRAWARC2>\n')
            + draw(f'<DRAWARC ARCINFO=1>\n{common(ETC=1 << 17, extra=rot)}</DRAWARC>\n'))
    s, x, _z = convert(tmp_path, body)
    assert s["verdict"] == {"PASS": 1}, s
    e = re.search(r"<hp:ellipse\b.*?</hp:ellipse>", x, re.S).group(0)
    assert not re.search(r'hasArcPr="1"', e) and '<hc:center x="7200" y="3600"/>' in e and '<hc:ax2 x="14400" y="3600"/>' in e
    a = re.findall(r"<hp:arc\b.*?</hp:arc>", x, re.S)
    pts = lambda t: re.findall(r'<hc:(center|ax1|ax2) x="(\d+)" y="(\d+)"/>', t)
    assert pts(a[0]) == [("center", "0", "7200"), ("ax1", "0", "0"), ("ax2", "14400", "7200")]      # 종류 9 단위
    assert pts(a[1]) == [("center", "7200", "7200"), ("ax1", "0", "7200"), ("ax2", "14400", "0")]   # 종류 9 기울임
    assert 'horizontal="0" vertical="0"' in a[1]
    assert pts(a[2]) == [("center", "0", "0"), ("ax1", "0", "7200"), ("ax2", "14400", "0")]         # 종류 4: 회전 안 씀
    assert 'horizontal="1" vertical="0"' in a[2]


def test_bitmap_pattern_fill(tmp_path):
    from test_hml1_pictures import JPG
    bm = (f'<DRAWBITMAP LEFT=0 RIGHT={W} TOP=0 BOTTOM={H} NAME="a.jpg" TYPE=1>\n'
          f'<DRAWBITMAPDUMP SIZE={len(JPG)}>\n' + " ".join("%02x" % c for c in JPG) + '\n</DRAWBITMAPDUMP>\n')
    s, x, z = convert(tmp_path, draw(f'<DRAWQUADRANGLE>\n{common(extra=bm)}</DRAWQUADRANGLE>\n'))
    assert s["verdict"] == {"PASS": 1}, s
    bins = [n for n in z.namelist() if n.startswith("BinData/")]
    assert len(bins) == 1 and z.read(bins[0]) == JPG
    r = re.search(r"<hp:rect\b.*?</hp:rect>", x, re.S).group(0)
    assert re.search(r'<hc:imgBrush mode="TOTAL"><hc:img binaryItemIDRef="image1"[^>]*effect="GRAY_SCALE"', r)
