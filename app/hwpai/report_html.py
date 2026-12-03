"""검증서·요약을 누구나 한눈에 읽는 HTML 로 쓴다(인터넷 없이 열리는 한 파일, 인쇄 가능).

판정 기준·내용은 바꾸지 않는다. audit 가 만든 검증서 사전(Audit.to_dict())과 explain.plain_report 를
그대로 읽어 보기 좋게 배치할 뿐이다. 바깥 글꼴·스크립트를 불러오지 않는다(인터넷이 막힌 PC 에서도 그대로 열림).
"""
from __future__ import annotations

import html
import os

_CSS = """
:root{--ink:#1d2433;--sub:#5b6474;--line:#dfe3ea;--bg:#f5f7fa;--card:#fff;
--pass:#1d8a4e;--passbg:#e5f4eb;--warn:#b26a00;--warnbg:#fff3dc;--fail:#c2412d;--failbg:#fde9e5;--none:#5b6474;--nonebg:#eef0f3;--blue:#1f5fbf}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 "맑은 고딕","Malgun Gothic","Apple SD Gothic Neo","Noto Sans CJK KR",sans-serif}
.wrap{max-width:980px;margin:0 auto;padding:24px 20px 48px}
.hero{border-radius:18px;padding:26px 28px;display:flex;gap:24px;align-items:center;color:#fff}
.hero.PASS{background:linear-gradient(135deg,#1d8a4e,#2aa865)}.hero.WARN{background:linear-gradient(135deg,#c27400,#e19a1e)}
.hero.FAIL{background:linear-gradient(135deg,#b3321f,#d9573f)}.hero.NONE{background:linear-gradient(135deg,#4b5563,#6b7280)}
.badge{flex:0 0 112px;height:112px;border-radius:50%;background:rgba(255,255,255,.18);display:flex;flex-direction:column;align-items:center;justify-content:center;border:3px solid rgba(255,255,255,.55)}
.badge .ic{font-size:40px;line-height:1}.badge .vd{font-weight:800;font-size:17px;letter-spacing:.06em;margin-top:2px}
.hero h1{margin:0 0 4px;font-size:27px;line-height:1.25}.hero p{margin:0;font-size:16px;opacity:.95}
.hero .score{margin-top:12px;display:flex;align-items:center;gap:10px;font-size:14px}
.bar{flex:1;max-width:320px;height:10px;border-radius:6px;background:rgba(255,255,255,.3);overflow:hidden}.bar i{display:block;height:100%;background:#fff}
.files{display:grid;grid-template-columns:1fr auto 1fr;gap:12px;align-items:stretch;margin:18px 0 8px}
.file{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;min-width:0}
.file .k{font-size:12px;color:var(--sub);font-weight:700;letter-spacing:.04em}.file .n{font-weight:700;word-break:break-all}.file .f{font-size:13px;color:var(--sub)}
.arrow{align-self:center;font-size:26px;color:var(--sub)}
h2{font-size:19px;margin:30px 0 12px;display:flex;align-items:center;gap:8px}h2 .no{background:var(--ink);color:#fff;border-radius:50%;width:26px;height:26px;font-size:14px;display:inline-flex;align-items:center;justify-content:center}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(168px,1fr));gap:12px}
.it{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;border-top:5px solid var(--pass)}
.it.bad{border-top-color:var(--fail)}.it .t{font-weight:800;font-size:16px;display:flex;justify-content:space-between}
.it .v{font-size:22px;font-weight:800;margin:6px 0 2px}.it .v small{font-size:13px;color:var(--sub);font-weight:600}
.it .s{font-size:13px;color:var(--sub)}.ok{color:var(--pass)}.ng{color:var(--fail)}
.diff{background:var(--card);border:1px solid var(--line);border-radius:14px;margin-bottom:10px;overflow:hidden}
.diff .h{padding:9px 16px;background:var(--nonebg);font-weight:700;font-size:14px;display:flex;gap:10px;flex-wrap:wrap}
.diff .h .loss{color:var(--fail)}.pair{display:grid;grid-template-columns:1fr 1fr}
.pair>div{padding:12px 16px;font-size:14px;word-break:break-all}.pair .o{background:#f0f7ff;border-right:1px solid var(--line)}.pair .c{background:#fff7f5}
.pair .lb{display:block;font-size:12px;color:var(--sub);font-weight:700;margin-bottom:2px}
.cause{background:var(--card);border:1px solid var(--line);border-left:6px solid var(--warn);border-radius:12px;padding:14px 18px;margin-bottom:10px}
.cause.p{border-left-color:var(--fail)}.cause b{font-size:15.5px}.cause dl{margin:8px 0 0;display:grid;grid-template-columns:62px 1fr;gap:4px 10px;font-size:14px}.cause dt{color:var(--sub);font-weight:700}.cause dd{margin:0}
.good{background:var(--passbg);color:#165f37;border-radius:14px;padding:16px 18px;font-weight:700}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;font-size:14px}
th{white-space:nowrap;background:#eef1f6;text-align:left;padding:9px 12px;font-size:13px;color:#3a4354}td{padding:9px 12px;border-top:1px solid var(--line);vertical-align:top;word-break:break-all}
.pill{display:inline-block;padding:2px 10px;border-radius:20px;font-size:12.5px;font-weight:800;white-space:nowrap}
.pill.PASS{background:var(--passbg);color:var(--pass)}.pill.WARN{background:var(--warnbg);color:var(--warn)}.pill.FAIL{background:var(--failbg);color:var(--fail)}.pill.NONE{background:var(--nonebg);color:var(--none)}
details{margin-top:28px;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 18px}summary{cursor:pointer;font-weight:700;color:var(--sub)}
.mono{font-family:Consolas,"D2Coding",monospace;font-size:12.5px}.note{font-size:13px;color:var(--sub);margin-top:22px}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:18px 0}.kpi{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.kpi .n{font-size:28px;font-weight:800}.kpi .l{font-size:13px;color:var(--sub);font-weight:700}
.stack{display:flex;height:16px;border-radius:9px;overflow:hidden;background:var(--nonebg);margin:4px 0 4px}.stack i{display:block;height:100%}
a{color:var(--blue)}
@media (max-width:640px){.files{grid-template-columns:1fr}.arrow{transform:rotate(90deg);justify-self:center}.pair{grid-template-columns:1fr}.pair .o{border-right:0;border-bottom:1px solid var(--line)}.hero{flex-direction:column;align-items:flex-start}.kpis{grid-template-columns:1fr 1fr}}
@media print{body{background:#fff}.wrap{padding:0}details{display:block}details>*{display:block}.hero,.it,.diff,.cause{break-inside:avoid}}
"""
_ICON = {"PASS": "✔", "WARN": "▲", "FAIL": "✖", "NONE": "?"}
_WORD = {"PASS": "통과", "WARN": "확인 필요", "FAIL": "실패", "NONE": "판정 없음"}
_FMT = {"hwp5": "HWP 5.x", "hwp3": "HWP 3.0", "hwp2": "HWP 2.x", "hwp1": "HWP 1.x", "hml": "HML", "hwpx": "HWPX"}


def _e(s) -> str:
    return html.escape("" if s is None else str(s))


def _v(verdict) -> str:
    return verdict if verdict in ("PASS", "WARN", "FAIL") else "NONE"


def _page(title: str, body: str) -> str:
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{_e(title)}</title><style>{_CSS}</style></head><body><div class=\"wrap\">{body}</div></body></html>")


def audit_html(d: dict) -> str:
    """검증서 사전 하나를 HTML 한 장으로."""
    from .explain import plain_report
    p = d.get("쉬운설명") or plain_report(d)
    ck = d.get("checks", {})
    v = _v(d.get("verdict"))
    sc = d.get("score")
    head = p.get("결론", "").lstrip("✔▲✖ ").strip() or _WORD[v]
    out = [f'<section class="hero {v}"><div class="badge"><span class="ic">{_ICON[v]}</span><span class="vd">{v if v != "NONE" else "—"}</span></div>'
           f'<div><h1>{_e(head)}</h1><p>{_e(p.get("쉽게 말하면", ""))}</p>']
    if sc is not None:
        out.append(f'<div class="score">점수 <b>{sc:.1f}</b> / 100<span class="bar"><i style="width:{max(0.0, min(100.0, sc)):.1f}%"></i></span></div>')
    else:
        out.append('<div class="score">원본과 대조하지 못했습니다(점수 없음)</div>')
    out.append("</div></section>")
    of, cf = ck.get("original_format"), ck.get("converted_format")
    out.append(f'<div class="files"><div class="file"><div class="k">원본</div><div class="n">{_e(d.get("original"))}</div>'
               f'<div class="f">{_e(_FMT.get(of, of or ""))}</div></div><div class="arrow">→</div>'
               f'<div class="file"><div class="k">변환본</div><div class="n">{_e(d.get("converted"))}</div>'
               f'<div class="f">{_e(_FMT.get(cf, cf or ""))}</div></div></div>')

    n = 1
    out.append(f'<h2><span class="no">{n}</span>무엇을 비교했나</h2><div class="grid">')
    for c in p.get("비교한 것", []):
        ok = c.get("결과") == "같음"
        out.append(f'<div class="it{"" if ok else " bad"}"><div class="t">{_e(c["항목"])}<span class="{"ok" if ok else "ng"}">{"✔ 같음" if ok else "✖ 다름"}</span></div>'
                   f'<div class="v">{_e(c["변환본"])} <small>/ 원본 {_e(c["원본"])}</small></div>'
                   + (f'<div class="s">{_e(c["설명"])}</div>' if c.get("설명") else "") + "</div>")
    out.append("</div>")

    n += 1
    out.append(f'<h2><span class="no">{n}</span>어디가 달랐나</h2>')
    diffs = p.get("다른 부분") or []
    if not diffs:
        out.append('<div class="good">✔ 다른 곳이 없습니다. 비교한 모든 항목이 원본과 같습니다.</div>' if v == "PASS"
                   else '<div class="good" style="background:var(--nonebg);color:var(--ink)">글·표 칸에서 다른 곳은 찾지 못했습니다. 아래 「왜 그런가」의 항목을 보세요.</div>')
    for i, x in enumerate(diffs, 1):
        loss = x.get("중요") and x.get("종류") != "표 칸 다름"
        out.append(f'<div class="diff"><div class="h"><span>{i}. {_e(x["종류"])}</span><span style="color:var(--sub);font-weight:600">{_e(x.get("위치"))}</span>'
                   + ('<span class="loss">⚠ 내용 손실</span>' if loss else "")
                   + f'</div><div class="pair"><div class="o"><span class="lb">원본</span>{_e(x.get("원본"))}</div>'
                   f'<div class="c"><span class="lb">변환본</span>{_e(x.get("변환본"))}</div></div></div>')

    causes = p.get("왜 그런가") or []
    if causes:
        n += 1
        out.append(f'<h2><span class="no">{n}</span>왜 그런가 · 어떻게 하면 되나</h2>')
        for c in causes:
            out.append(f'<div class="cause{" p" if c.get("등급") == "문제" else ""}"><b>[{_e(c["등급"])}] {_e(c["무엇이"])}</b>'
                       f'<dl><dt>왜</dt><dd>{_e(c["왜"])}</dd><dt>어떻게</dt><dd>{_e(c["어떻게"])}</dd></dl></div>')
    fixes = (p.get("AI가_고치려면") or {}).get("수정안") or []
    if fixes:
        n += 1
        out.append(f'<h2><span class="no">{n}</span>고치려면</h2><table><tr><th>번호</th><th>무엇을</th><th>어디</th><th>원본 글</th><th>지금 변환본 글</th><th>방법</th></tr>')
        for f in fixes:
            out.append(f'<tr><td>{f["번호"]}</td><td>{_e(f["종류"])}{"<br><span class=pill style=background:#e8f0fb;color:#1f5fbf>자동 가능</span>" if f.get("자동수정") else ""}</td>'
                       f'<td>{_e(f["위치"])}</td><td>{_e((f.get("원본에_있던_글") or "")[:120])}</td><td>{_e((f.get("변환본의_글") or "")[:120])}</td><td>{_e(f["방법"])}</td></tr>')
        out.append("</table><p class=\"note\">AI 앱에 연결한 경우, 같은 이름의 .json 검증서의 「쉬운설명.AI가_고치려면」을 주면 자동 가능한 항목을 고칩니다. 고친 뒤에는 반드시 다시 검증합니다.</p>")

    rows = []
    if d.get("reasons"):
        rows += [f'<tr><td><span class="pill {_v(x.get("level"))}">{_e(x.get("level"))}</span></td><td class="mono">{_e(x.get("code"))}</td><td>{_e(x.get("msg"))}</td></tr>' for x in d["reasons"]]
    out.append('<details><summary>자세한 기록 (전문가용) — 판정 이유 코드와 측정값</summary>')
    if rows:
        out.append('<h2 style="font-size:16px">판정 이유</h2><table><tr><th>등급</th><th>코드</th><th>내용</th></tr>' + "".join(rows) + "</table>")
    kv = []
    for k, val in ck.items():
        if isinstance(val, (dict, list)) and len(str(val)) > 200:
            val = str(val)[:200] + "…"
        kv.append(f'<tr><td class="mono">{_e(k)}</td><td class="mono">{_e(val)}</td></tr>')
    out.append('<h2 style="font-size:16px">측정값</h2><table><tr><th>항목</th><th>값</th></tr>' + "".join(kv) + "</table></details>")
    out.append(f'<p class="note">{_e(p.get("검증 방법", ""))} · 검증서 판 {_e(d.get("audit_version"))} · HWP AI 어댑터</p>')
    return _page(f"변환 검증서 — {d.get('original', '')}", "".join(out))


def summary_html(s: dict, rows: list[dict]) -> str:
    """일괄 변환 결과를 한 장으로(판정 분포·사람이 볼 문서·전체 목록)."""
    vd = s.get("verdict") or {}
    p, w, f = vd.get("PASS", 0), vd.get("WARN", 0), vd.get("FAIL", 0)
    done = [r for r in rows if r.get("판정") or r.get("상태")]
    other = max(0, len(done) - p - w - f)
    tot = max(1, p + w + f + other)
    out = ['<section class="hero ' + ("FAIL" if f else "WARN" if w or other else "PASS") + '"><div class="badge"><span class="ic">'
           + ("✖" if f else "▲" if w or other else "✔") + '</span><span class="vd">' + ("확인" if f or w or other else "PASS") + '</span></div>'
           f'<div><h1>일괄 변환 결과 — {len(done)}건</h1><p>사람이 볼 문서는 <b>{f + w + other}건</b>입니다. 나머지는 원본과 같다고 검증됐습니다.</p>'
           f'<div class="score">걸린 시간 {_e(s.get("wall_seconds"))}초</div></div></section>']
    out.append('<div class="kpis">'
               f'<div class="kpi"><div class="n ok">{p}</div><div class="l">통과 (PASS)</div></div>'
               f'<div class="kpi"><div class="n" style="color:var(--warn)">{w}</div><div class="l">확인 필요 (WARN)</div></div>'
               f'<div class="kpi"><div class="n ng">{f}</div><div class="l">실패 (FAIL)</div></div>'
               f'<div class="kpi"><div class="n" style="color:var(--none)">{other}</div><div class="l">격리·변환 못 함</div></div></div>')
    out.append('<div class="stack">' + "".join(f'<i style="width:{100 * n / tot:.2f}%;background:{c}"></i>' for n, c in
                                                ((p, "var(--pass)"), (w, "#e19a1e"), (f, "var(--fail)"), (other, "#9aa3b1")) if n) + "</div>")

    sn = s.get("sensitive") or {}
    if sn.get("확인 필요"):
        out.append(f'<div class="cause"><b>개인정보 꼴 확인 대기 {sn["확인 필요"]}건</b><dl><dt>뜻</dt><dd>변환·검증은 끝났습니다. 휴대전화·주민번호 같은 꼴이 보여, 사람이 확인하기 전에는 AI 쪽(질문·AI 앱 연결)으로 보내지 않습니다.</dd>'
                   '<dt>어떻게</dt><dd>화면의 「개인정보 확인」 단추, 또는 명령창에서 hwpai.bat sens review 〈문서|폴더〉</dd></dl></div>')

    def link(r):
        m = r.get("검증서") or ""
        if m.endswith(".md"):
            h = m[:-3] + ".html"
            return f'<a href="{_e(h.replace(os.sep, "/"))}">검증서 열기</a>'
        return _e(m)
    need = [r for r in rows if r.get("판정") in ("FAIL", "WARN") or (r.get("상태") and not r.get("판정") and r.get("상태") != "변환완료")]
    out.append('<h2><span class="no">1</span>사람이 볼 문서</h2>')
    if need:
        out.append("<table><tr><th>원본</th><th>판정</th><th>이유</th><th></th></tr>")
        for r in need[:1000]:
            vv = _v(r.get("판정"))
            out.append(f'<tr><td>{_e(r.get("원본"))}</td><td><span class="pill {vv}">{_e(r.get("판정") or r.get("상태"))}</span></td>'
                       f'<td>{_e((r.get("판정_이유") or "")[:160])}</td><td>{link(r)}</td></tr>')
        out.append("</table>")
    else:
        out.append('<div class="good">✔ 없습니다. 모든 문서가 원본과 같다고 검증됐습니다.</div>')
    out.append('<details><summary>전체 목록 (' + str(len(rows)) + '건)</summary><table><tr><th>원본</th><th>상태</th><th>판정</th><th>점수</th><th></th></tr>')
    for r in rows[:5000]:
        vv = _v(r.get("판정"))
        out.append(f'<tr><td>{_e(r.get("원본"))}</td><td>{_e(r.get("상태"))}</td><td><span class="pill {vv}">{_e(r.get("판정") or "—")}</span></td>'
                   f'<td>{_e(r.get("검증점수"))}</td><td>{link(r)}</td></tr>')
    out.append("</table></details>")
    out.append('<p class="note">파일마다의 원본·변환본 SHA-256 과 판정 이유는 「이관대장.xlsx」에 있습니다. 이 화면은 인터넷 없이 열리며, 브라우저의 인쇄로 PDF 로 저장할 수 있습니다.</p>')
    return _page("일괄 변환 결과", "".join(out))
