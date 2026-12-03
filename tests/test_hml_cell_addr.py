"""C124(C131 부터 기본 끔, HWPAI_HMLADDR=1 로 켬): HML 표 칸 주소의 빈 번호(행 0·2·3·4, RowCount 4)를 원래 주소 그대로 적는다.
한글은 원래 주소를 두었고, 엔진이 접은 주소(0·1·2·3)로 저장하면 한글 쪽 수가 1~2쪽 적었다.
입력: 공개 표본 rhwp samples/hml/formatting_table.hml 의 1×1 표를 같은 꼴(행 0·2·3·4)로 늘린 사본."""
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))
from hwpai import postfix as P


def _make_hwpx(path, addrs):
    cells = "".join(f'<hp:tc><hp:subList/><hp:cellAddr colAddr="0" rowAddr="{r}"/></hp:tc>' for r in addrs)
    sec = f'<hs:sec><hp:p><hp:run><hp:tbl rowCnt="4" colCnt="1">{cells}</hp:tbl></hp:run></hp:p></hs:sec>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Contents/section0.xml", sec)


def test_axis_map_restores_gap():
    cells = [(0, 0, 1, 1), (2, 0, 1, 1), (3, 0, 1, 1), (4, 0, 1, 1)]
    assert P._axis_map(cells, 0, 2) == {0: 0, 1: 2, 2: 3, 3: 4}
    assert P._axis_map(cells, 1, 3) is None


def test_fix_writes_original_addresses(tmp_path):
    src = os.path.join(HERE, "data", "hml_gap_rows.hml")
    dst = str(tmp_path / "o.hwpx")
    _make_hwpx(dst, [0, 1, 2, 3])          # 엔진이 접어 낸 주소
    assert P._fix_hml_cell_addr(src, dst) == 3
    x = zipfile.ZipFile(dst).read("Contents/section0.xml").decode()
    assert re.findall(r'rowAddr="(\d+)"', x) == ["0", "2", "3", "4"]
