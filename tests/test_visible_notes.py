"""C127: 원본 판독 경고 중 「가시 글:」(변경 추적 숨김 구간 처리 기록)은 판정을 바꾸지 않는 참고로 둔다."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
from hwpai import audit


def test_visible_notes_do_not_warn():
    src = open(audit.__file__, encoding="utf-8").read()
    i = src.index('_vis = [w for w in orig.warnings if str(w).startswith("가시 글:")]')
    j = src.index('warn("ORIG_READ_WARN"', i)
    assert "_real" in src[i:j + 80]
