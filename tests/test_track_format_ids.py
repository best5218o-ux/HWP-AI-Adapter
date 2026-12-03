"""C122: 글자·문단 모양 변경 이력은 hp:run@charTcId·hp:p@paraTcId 로 싣는다.
정답: 공개 표본 rhwp samples/issue5169_viewtext_changetracking.hwp 를 한컴 2020 으로 변환한 HWPX(rhwp tests/fixtures, README 에 출처).
그 변환본은 paraTcId 113곳·charTcId 68곳 — 묶음에는 「묶음 구간과 겹치는 글자 모양 변경 중 가장 뒤에서 시작하는 것」이 달린다."""
import os
import re
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))
from hwpai import tracked as T


def _ids(p):
    z = zipfile.ZipFile(p)
    names = sorted((n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n)), key=lambda n: int(re.findall(r"\d+", n)[0]))
    x = "".join(z.read(n).decode("utf-8") for n in names)
    st = [m.start() for m in re.finditer(r"<hp:p\b", x)] + [len(x)]
    out = []
    for a, b in zip(st, st[1:]):
        seg = x[a:b]
        pt = re.search(r'paraTcId="(\d+)"', re.match(r"<hp:p\b[^>]*>", seg).group(0))
        out.append((pt.group(1) if pt else None, [m.group(1) for m in re.finditer(r'<hp:run charPrIDRef="\d+"(?: charTcId="(\d+)")?', seg)]))
    return out


def test_format_ids_match_hancom(tmp_path):
    truth = os.path.join(HERE, "data", "tc5169_hancom2020.hwpx")
    # 한컴 변환본에서 속성만 지운 사본에 다시 달아 본다(엔진 없이 이 단계만 시험)
    dst = str(tmp_path / "o.hwpx")
    with zipfile.ZipFile(truth) as zi, zipfile.ZipFile(dst, "w") as zo:
        for info in zi.infolist():
            data = zi.read(info.filename)
            if info.filename.startswith("Contents/section"):
                data = re.sub(rb' (charTcId|paraTcId)="\d+"', b"", data)
            zo.writestr(info, data)
    defs, authors, hp = T.read_tracked(os.path.join(HERE, "data", "tc5169.hwp"))
    n = T.apply_format_ids(dst, hp, defs, authors)
    assert n > 0
    assert _ids(dst) == _ids(truth)
