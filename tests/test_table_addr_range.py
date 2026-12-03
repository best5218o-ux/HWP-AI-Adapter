"""C131: 칸 주소가 표의 rowCnt·colCnt 를 넘는 표(행 0·2·3·4, rowCnt 4)는 주소를 0~3 으로 접는다.
한글 2024 는 범위 밖 주소 표의 높이를 열 때마다 다른 값으로 잡아 쪽 수가 흔들렸다.
주소가 선언 수 안이면(빈 행이 있어도) 건드리지 않는다. 합성 표본만 쓴다."""
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))
from hwpai import postfix as P


def _tbl(rowcnt, addrs, inner=""):
    cells = "".join(f'<hp:tc><hp:subList>{inner if i == 0 else ""}</hp:subList><hp:cellAddr colAddr="0" rowAddr="{r}"/>'
                    f'<hp:cellSpan colSpan="1" rowSpan="{s}"/></hp:tc>' for i, (r, s) in enumerate(addrs))
    return f'<hp:tbl rowCnt="{rowcnt}" colCnt="1">{cells}</hp:tbl>'


def test_out_of_range_rows_are_compacted():
    x = _tbl(4, [(0, 1), (2, 2), (4, 1)])
    y, n = P._compact_table_axes(x)
    assert n == 1
    assert re.findall(r'rowAddr="(\d+)"', y) == ["0", "1", "3"]
    assert 'rowCnt="4"' in y


def test_in_range_gap_is_kept():
    x = _tbl(5, [(0, 1), (2, 1), (3, 1), (4, 1)])
    assert P._compact_table_axes(x) == (x, 0)


def test_nested_table_cells_stay_with_their_table():
    inner = _tbl(1, [(0, 1)])
    x = _tbl(3, [(0, 1), (3, 1)], inner=inner)
    y, n = P._compact_table_axes(x)
    assert n == 1
    assert re.findall(r'rowAddr="(\d+)"', y) == ["0", "0", "1"]   # 안쪽 표 0, 바깥 0·1
    assert 'rowCnt="2"' in y and 'rowCnt="1"' in y


def test_fix_rewrites_package(tmp_path):
    dst = str(tmp_path / "o.hwpx")
    with zipfile.ZipFile(dst, "w") as z:
        z.writestr("Contents/section0.xml", "<hs:sec><hp:p><hp:run>" + _tbl(4, [(0, 1), (2, 1), (3, 1), (4, 1)]) + "</hp:run></hp:p></hs:sec>")
    assert P._fix_table_addr_range(dst) == 1
    x = zipfile.ZipFile(dst).read("Contents/section0.xml").decode()
    assert re.findall(r'rowAddr="(\d+)"', x) == ["0", "1", "2", "3"]
