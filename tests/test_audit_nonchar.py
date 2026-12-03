"""C119: 유니코드 비문자 U+FFFE·U+FFFF 는 HWPX(XML 1.0)에 적을 수 없으므로 글 비교에서 뺀다."""
from hwpai import audit


def test_norm_drops_noncharacters():
    assert audit.norm("가￿나￾다") == audit.norm("가나다")


def test_symbol_count_ignores_noncharacters():
    assert audit._nsym("가￿￿나") == audit._nsym("가나")


def test_other_symbols_still_counted():
    assert audit._nsym("가□나") == 1
