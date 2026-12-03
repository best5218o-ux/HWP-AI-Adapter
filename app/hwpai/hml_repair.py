"""규격에서 벗어난 HML(HWPML 2.x)을 엔진과 검증서가 읽을 수 있게 고친 사본을 만든다(원본은 그대로).

엔진이 거부한 HML 에만 쓴다(온전한 문서는 거치지 않는다). 고치는 것:
  - 중간에 끊긴 XML: 마지막으로 온전히 닫힌 꼬리표까지 살리고 열린 요소를 닫는다
  - 정의되지 않은 글자 개체(&nbsp; 등): 이름난 글자는 그 글자로, 모르는 이름·외부 개체는 지운다(외부 파일은 읽지 않는다)
  - HEAD 가 없는 문서: 본문이 가리키는 글자·문단 모양 번호만큼 기본 모양을 넣은 HEAD 를 만든다
  - 문단 밖에 놓인 표·개체: 문단(P/TEXT)으로 감싼다
고친 내용은 알림으로 돌려주고, 검증서는 「확인 필요」로 남긴다.
"""
from __future__ import annotations

import html.entities
import re
import xml.etree.ElementTree as ET

_XML = {"amp", "lt", "gt", "quot", "apos"}
_TAG = re.compile(r"<!--.*?-->|<\?.*?\?>|<!\[CDATA\[.*?\]\]>|<(/?)([A-Za-z_][\w:.-]*)(?:\s[^<>]*?)?(/?)>", re.S)
_INLINE = {"TABLE", "PICTURE", "RECTANGLE", "LINE", "ELLIPSE", "ARC", "POLYGON", "CURVE", "CONTAINER", "EQUATION", "OLE",
           "TEXTART", "CONNECTLINE", "BUTTON", "CHAR", "HEADER", "FOOTER", "FOOTNOTE", "ENDNOTE"}


def _text(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if data[:3] == b"\xef\xbb\xbf":
        data = data[3:]
    if b"\x00" in data[:200]:
        return data.decode("utf-16-le", "replace")
    return data.decode("utf-8", "replace")


def _close_cut(s: str):
    """끊긴 XML → (닫아 준 XML, 끊겼는가)."""
    stack, last = [], 0
    for m in _TAG.finditer(s):
        last = m.end()
        if m.group(2) is None or m.group(3):
            continue
        if m.group(1):
            if stack and stack[-1] == m.group(2):
                stack.pop()
            elif m.group(2) in stack:
                while stack and stack.pop() != m.group(2):
                    pass
        else:
            stack.append(m.group(2))
    rest = s[last:]
    cut = bool(stack) or "<" in rest
    if not cut:
        return s, False
    if "<" in rest:
        rest = rest[:rest.index("<")]
    return s[:last] + rest + "".join(f"</{t}>" for t in reversed(stack)), True


def _default_head(body: ET.Element) -> ET.Element:
    def top(attr):
        v = [int(e.get(attr)) for e in body.iter() if (e.get(attr) or "").isdigit()]
        return max(v) if v else 0
    ncs, nps, nst = top("CharShape") + 1, top("ParaShape") + 1, top("Style") + 1
    langs = ("Hangul", "Latin", "Hanja", "Japanese", "Other", "Symbol", "User")
    arr = lambda v: " ".join(f'{l}="{v}"' for l in langs)
    faces = "".join(f'<FONTFACE Count="1" Lang="{l}"><FONT Id="0" Name="바탕" Type="ttf"/></FONTFACE>' for l in langs)
    cs = "".join(f'<CHARSHAPE Id="{i}" Height="1000" TextColor="0" ShadeColor="4294967295" BorderFillId="1"><FONTID {arr(0)}/>'
                 f'<RATIO {arr(100)}/><CHARSPACING {arr(0)}/><RELSIZE {arr(100)}/><CHAROFFSET {arr(0)}/></CHARSHAPE>' for i in range(ncs))
    ps = "".join(f'<PARASHAPE Id="{i}" Align="Justify"><PARAMARGIN Left="0" Right="0" Indent="0" Prev="0" Next="0" LineSpacing="160"'
                 ' LineSpacingType="Percent"/></PARASHAPE>' for i in range(nps))
    st = "".join(f'<STYLE CharShape="0" EngName="Normal{i or ""}" Id="{i}" Name="바탕글{i or ""}" NextStyle="{i}" ParaShape="0" Type="Para"/>' for i in range(nst))
    return ET.fromstring(
        '<HEAD SecCnt="1"><DOCSETTING><BEGINNUMBER Page="1"/></DOCSETTING><MAPPINGTABLE>'
        f'<FACENAMELIST>{faces}</FACENAMELIST><BORDERFILLLIST Count="1"><BORDERFILL Id="1"/></BORDERFILLLIST>'
        f'<CHARSHAPELIST Count="{ncs}">{cs}</CHARSHAPELIST><PARASHAPELIST Count="{nps}">{ps}</PARASHAPELIST>'
        f'<STYLELIST Count="{nst}">{st}</STYLELIST></MAPPINGTABLE></HEAD>')


def _strip_ns(root: ET.Element):
    for e in root.iter():
        if isinstance(e.tag, str) and "}" in e.tag:
            e.tag = e.tag.split("}", 1)[1]
        for k in [k for k in e.attrib if "}" in k]:
            e.attrib[k.split("}", 1)[1]] = e.attrib.pop(k)


def repair(data: bytes):
    """(고친 HML UTF-8 바이트, 알림 목록). 고칠 수 없으면 (None, [])."""
    notes = []
    s = _text(data)
    s = re.sub(r"^\s*<\?xml[^>]*\?>", "", s, count=1)
    m = re.search(r"<!DOCTYPE\s[^>\[]*(\[.*?\]\s*)?>", s[:262144], re.S)
    if m:
        s = s[:m.start()] + s[m.end():]

    def ent(x):
        n = x.group(1)
        if n in _XML:
            return x.group(0)
        cp = html.entities.name2codepoint.get(n)
        ent.n += 1
        return chr(cp) if cp else ""
    ent.n = 0
    s = re.sub(r"&([A-Za-z_][\w.-]{0,40});", ent, s)
    if ent.n:
        notes.append(f"정의되지 않은 글자 개체 {ent.n}곳을 글자로 풀거나 지움(외부 개체는 읽지 않음)")
    s, cut = _close_cut(s)
    if cut:
        notes.append(f"원본 XML 이 {len(data):,}바이트에서 끊겨 있어 온전한 데까지만 살림")
    try:
        root = ET.fromstring(s.encode("utf-8"))
    except ET.ParseError:
        return None, []
    _strip_ns(root)
    if root.tag != "HWPML":
        return None, []
    body = root.find("BODY")
    if body is None:
        body = ET.SubElement(root, "BODY")
        notes.append("본문(BODY)이 없어 빈 본문을 넣음")
    if not body.findall("SECTION"):
        sec = ET.SubElement(body, "SECTION", {"Id": "0"})
        for c in [c for c in body if c is not sec]:
            body.remove(c)
            sec.append(c)
    stray = 0
    for par in [e for e in root.iter() if e.tag not in ("TEXT", "SECTION", "PARALIST", "P")]:   # 글자(CHAR)는 TEXT 안에만 올 수 있다
        for c in [c for c in par if c.tag == "CHAR"]:
            par.remove(c)
            stray += 1
    if stray:
        notes.append(f"그림·도형 꼬리표 안에 잘못 놓인 글자 {stray}곳은 옮기지 않음(한글 문서 규격에 없는 자리)")
    wrapped = 0
    noted = 0
    for n in [e for e in root.iter() if e.tag in ("FOOTNOTE", "ENDNOTE", "HEADER", "FOOTER")]:   # 문단 목록 없이 글만 든 주석·머리말
        if n.find("PARALIST") is None and len(n):
            pl = ET.Element("PARALIST")
            for c in list(n):
                n.remove(c)
                if c.tag == "P":
                    pl.append(c)
                else:
                    p = pl[-1] if len(pl) and pl[-1].get("_w") else ET.SubElement(pl, "P", {"ParaShape": "0", "Style": "0", "_w": "1"})
                    if c.tag == "TEXT":
                        p.append(c)
                    else:
                        ET.SubElement(p, "TEXT", {"CharShape": "0"}).append(c)
            for p in pl:
                p.attrib.pop("_w", None)
            n.append(pl)
            noted += 1
    if noted:
        notes.append(f"문단 목록 없이 글만 든 주석·머리말 {noted}개에 문단 목록을 넣음")
    for holder in [e for e in root.iter() if e.tag in ("SECTION", "PARALIST")]:
        for i, c in enumerate(list(holder)):
            if c.tag in _INLINE or c.tag == "TEXT":
                p = ET.Element("P", {"ParaShape": "0", "Style": "0"})
                if c.tag == "TEXT":
                    p.append(c)
                else:
                    t = ET.SubElement(p, "TEXT", {"CharShape": "0"})
                    t.append(c)
                holder.remove(c)
                holder.insert(i, p)
                wrapped += 1
    for p in [e for e in root.iter("P")]:              # 문단 바로 아래(TEXT 밖)에 놓인 표·개체는 TEXT 로 감싼다
        for i, c in enumerate(list(p)):
            if c.tag in _INLINE:
                t = ET.Element("TEXT", {"CharShape": "0"})
                p.remove(c)
                t.append(c)
                p.insert(i, t)
                wrapped += 1
    for t in [e for e in root.iter("TEXT")]:           # 글자(CHAR) 안에 들어간 표·개체는 TEXT 바로 아래로 올린다
        for ch in list(t):
            if ch.tag == "CHAR":
                for inner in [x for x in ch if x.tag in _INLINE and x.tag != "CHAR"]:
                    ch.remove(inner)
                    t.insert(list(t).index(ch) + 1, inner)
                    wrapped += 1
    if wrapped:
        notes.append(f"문단 밖에 놓인 표·개체 {wrapped}개를 문단으로 감쌈")
    for sec in body.findall("SECTION"):
        if not sec.findall("P"):
            ET.SubElement(ET.SubElement(sec, "P", {"ParaShape": "0", "Style": "0"}), "TEXT", {"CharShape": "0"})
    if root.find("HEAD") is None:
        root.insert(0, _default_head(body))
        notes.append("문서 정보(HEAD)가 없어 기본 글자·문단 모양을 넣음")
    if not re.fullmatch(r"2\.(1|9|91)", root.get("Version") or ""):
        root.set("Version", "2.9")
    if not notes:
        return None, []
    return b'<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(root, encoding="utf-8"), notes
