"""검증서·요약 HTML — 판정·비교 항목·다른 부분이 화면에 그대로 나오고, 바깥 자원을 부르지 않는다."""
import os, re
from hwpai import audit as A
from hwpai.report_html import audit_html, summary_html

HERE = os.path.dirname(__file__)
SAMPLE = os.path.join(HERE, "..", "sample_data", "sample_plan.hwp")


def test_audit_html_pass_and_no_external(tmp_path):
    from hwpai.engines import get_engine
    dst = str(tmp_path / "p.hwpx")
    r = get_engine().convert(SAMPLE, dst)
    if not r.get("ok"):
        import pytest; pytest.skip("엔진 없음")
    a = A.audit(SAMPLE, dst)
    jp, mp = A.write_audit(a, str(tmp_path / "rep"))
    h = open(str(tmp_path / "rep.html"), encoding="utf-8").read()
    assert a.verdict in h and "무엇을 비교했나" in h
    assert not re.search(r'(src|href)="https?://', h)       # 인터넷 없이 열림


def test_audit_html_shows_diff_escaped():
    d = {"original": "a.hwp", "converted": "a.hwpx", "verdict": "FAIL", "score": 80.0, "audit_version": "1.2",
         "reasons": [{"level": "FAIL", "code": "TEXT_LOSS", "msg": "x"}],
         "checks": {"text_chars": 10, "conv_chars": 5, "text_exact": False, "text_diff_spots": 1, "text_lost_spots": 1},
         "details": {"text_diffs": [{"op": "바뀜", "where_orig": "본문 1번째 문단", "orig": "<원본>", "conv": "변환", "lost": True}], "tables": []}}
    h = audit_html(d)
    assert "&lt;원본&gt;" in h and "<원본>" not in h and "내용 손실" in h and "FAIL" in h


def test_summary_html_counts():
    rows = [{"원본": "a.hwp", "상태": "변환완료", "판정": "PASS", "검증서": "_검증서/a.hwp.md"},
            {"원본": "b.hwp", "상태": "변환완료", "판정": "WARN", "판정_이유": "SPACING_DIFF", "검증서": "_검증서/b.hwp.md"}]
    h = summary_html({"verdict": {"PASS": 1, "WARN": 1}, "wall_seconds": 1}, rows)
    assert "사람이 볼 문서는 <b>1건</b>" in h and "_검증서/b.hwp.html" in h
