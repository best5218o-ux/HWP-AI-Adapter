"""C130 옛 한글(2.x·3.0) 수식 크기 — 한글 2024 정답지(truth40)와 한글 2024 탐침으로 맞춘 값."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from hwpai.eqsize import measure

CASES = [  # (수식, 기준 크기, 한글 2024 폭, 높이)
    ("x", 1000, 759, 1200), ("x=y", 1000, 2580, 1200), ("1 over n", 1000, 1451, 2340),
    ("sqrt{x}", 1000, 1609, 1300), ("n atop ∑ atop i=1", 1000, 2972, 3480),
    ("X_i`^2", 1000, 1986, 1540), ("x_{y_z}", 1000, 1792, 1520), ("(x)", 1000, 1800, 1200),
    ("bigg(x bigg)", 1000, 1800, 1200), ('"a b"', 1000, 1809, 1200), ("x&y", 1000, 1926, 1200),
    ("μ_i~^2", 1000, 1476, 1540), ("x =~ y", 1000, 3280, 1200), ("n atopi=1", 1000, 2972, 2340),
    ("\U000f03e7", 1800, 3100, 2160), ('"  김"', 1800, 4000, 2160), ("rm", 1000, 350, 1200),
    ("평점 = 입찰가격평가 배점한도 TIMES LEFT ( {최저입찰가격} over {당해입찰가격}  RIGHT )", 1200, 26350, 2808),
    ('\U000f03e7_{"  김       덕        한     "_드림}^" 성균관대학교 마이크로컴퓨터 연구회"', 1800, 22983, 2988),
]

def test_eq_sizes_within_one_pixel():
    for s, S, w, h in CASES:
        mw, mh = measure(s, S)
        assert abs(mw - w) <= 75 and abs(mh - h) <= 75, (s, S, w, h, mw, mh)

# 한글 2024 정답지(옛 실물 39건) 안의 수식 13개 — 한글이 다시 잰 값
TRUTH = [
[
"분~~~ 산~;~σ^2~rm\r\n=~{(X_1~ bigg -~ m)^2~ bigg +~(X_2~ bigg -~ m)^2~ bigg +~(X_3~ BIGG -~m)^2~ bigg +~(X_n~ bigg -~ m)^2} over n\r\n\r\n\r\n\r\n\r\n\r\n\r\n\r\n\r\n\r\n \r\n\r\n\r\n\r\n\r\n",
1000,
38977,
2680
],
[
"rm\r\n& =~ 1 over n n atop∑ atop i=1 {(X_i ~ bigg - ~ m)^2}~ =  1 over n n atop∑ atop i=1 {X_ i` ^2 ~ bigg - ~ m` ^2}\r\n\r\n",
1000,
24342,
3480
],
[
"\r\n",
1000,
350,
1200
],
[
"표준편차~ ;~ σ~=~sqrt{1overn n atop∑atopi=1{(X_i~bigg~-~m)^2}}~~= ~sqrt{1overn n atop∑ atopi=1{X_i`^2~bigg-~m^2}} \r\n",
1000,
37112,
3580
],
[
"분~~~산~;~σ^2 ~ =~ 1 OVER N n atop ∑ atop i=1{(X_i ~ bigg - ~ m)^2}f``_i\r\n                    \r\n",
1000,
19970,
3480
],
[
"~~~~~~~~~~=~ 1 over N n atop ∑ atop i=1{X_i`^2 `f``_ i ~ bigg - ~ m^2}\r\n",
1000,
18131,
3480
],
[
"표준편차 ~;~~σ~=~ sqrt{1 over N n atop ∑ atop i=1{(X_i ~ bigg - ~m)^2}f``_i}\r\n",
1000,
21141,
3580
],
[
"~~~~~~~~~= ~sqrt{1 over N n atop ∑ atop i=1{X_i`^2 f``_i~ bigg - ~ m^2}}\r\n",
1000,
18126,
3580
],
[
"σ~= ~ sqrt{{{∑(X_i ~ bigg - ~ A)^2 f``_i} over N}~ bigg -  ~bigg({{∑(X_i ~ bigg - ~ A)}f``_i} over N~~bigg)}^2\r\n",
1000,
24635,
2920
],
[
"~~=C~ sqrt{{∑ μ_i~^2 f``_i}over N ~ bigg - ~ bigg({{∑μ  _i~f``_i} over N ~BIGG )}^2}\r\n",
1000,
17588,
2780
],
[
"󰏧_{\"  김       덕        한     \"_드림}^\" 성균관대학교 마이크로컴퓨터 연구회\"\r\n",
1800,
22983,
2988
],
[
"평점 = 입찰가격평가 배점한도 TIMES LEFT ( {최저입찰가격} over {당해입찰가격}  RIGHT )   \r\n",
1200,
26350,
2808
],
[
"+ LEFT [   2 TIMES LEFT ( {예정가격의 80%상당가격 - 당해입찰가격}over {예정가격의 80%상당가격 - 예정가격의 60%상당가격}  RIGHT ) RIGHT ]  \r\n",
1200,
34082,
2808
]
]

def test_truth40_equations_within_one_pixel():
    for s, S, w, h in TRUTH:
        mw, mh = measure(s, S)
        assert abs(mw - w) <= 75 and abs(mh - h) <= 75, (s[:40], S, w, h, mw, mh)
