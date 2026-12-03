"""HWPML 1.x(한글 97) 원본을 옮김 코드(hml1.py)와 별개로 훑어 글·표·그리기 개체를 센다 — 검증서의 독립 대조용.

hml1.py 는 요소 나무를 만들어 2.9 꼴로 옮긴다. 변환 엔진도, 검증서의 원본 판독도 그 결과를 읽으므로 그것만으로는
「같은 코드끼리 맞춰 본 것」이다. 여기서는 나무를 만들지 않고 꼬리표를 차례로 훑기만 한다(다른 코드):
  - BODY 안의 글자 전부(빈칸 뺀 글자별 개수)
  - 표(칸이 있는 CTRLCODE) 수와 칸 수
  - 글상자·선 수, 그림 수, 그 밖의 그리기 개체 수(모양을 옮기지 못하는 것)
  - 그림 바이트: 문서 옆 파일은 이름으로 직접 열어, 꼬리 INFOBLOCK 은 SIZE 만큼 따로 잘라 지문(SHA-256)을 만든다
read_hml 이 이 값과 옮겨 읽은 결과를 견줘, 같을 때만 「독립 대조 통과」로 적는다.
"""
from __future__ import annotations

import collections
import html
import re

# 한컴 HML 1.x 필터(EtcDocGroup.DFT)가 쓰는 그리기 개체 요소 — 모양까지 옮기는 것 / 개체의 부속 / 16진 덤프
_KNOWN = {"DRAWTEXTBOX", "DRAWLINE", "DRAWQUADRANGLE", "DRAWRECT", "DRAWELLIPSE", "DRAWELLIPSE2", "DRAWARC", "DRAWARC2", "DRAWPOLYGON", "DRAWCURVE",
          "DRAWCURVE2", "DRAWCONTAINER"}
_PARTS = {"DRAWHEADER", "DRAWCOMMONINFO", "DRAWROTATION", "DRAWGRADATION", "DRAWBITMAP", "DRAWBITMAPDUMP", "DRAWTEXT"}
_DUMPS = {"DUMPCODE", "IMAGEDUMP", "DRAWBITMAPDUMP", "STREAM"}
def _sized(tag: str) -> bool:
    """크기(WIDTH·HEIGHT 가운데 하나라도 0 보다 큼)가 적힌 꼬리표인가 — 크기를 모르는 개체는 옮길 수 없다."""
    return any(int(v) > 0 for v in re.findall(r'\b(?:WIDTH|HEIGHT)\s*=\s*"?\s*(\d+)', tag, re.I))


_TOK = re.compile(r"<!--.*?-->|<![^>]*>|<\?.*?\?>|<(/?)([A-Za-z][A-Za-z0-9]*)[^<>]*>", re.S)


def scan(data: bytes) -> dict:
    m = re.search(rb'\bCODE\s*=\s*"?\s*([A-Za-z]+)', data[:4096])
    enc = "johab" if (m and m.group(1).upper() == b"KSSM") else "cp949"
    text = data.decode(enc, "replace")
    b0 = re.search(r"<BODY\b[^>]*>", text, re.I)
    body = text[b0.end():] if b0 else text
    b1 = re.search(r"</BODY\s*>", body, re.I)
    if b1:
        body = body[:b1.start()]
    chars = collections.Counter()
    ctl = []            # 열린 CTRLCODE 마다 [칸 수, 아는 도형 수, 모르는 도형 수, DATA 수, DRAWOBJECT 수, 그림 DATA 이름, 도형 이름들]
    out = {"tables": 0, "cells": 0, "textboxes": 0, "lines": 0, "unsupported": 0, "pictures": 0, "pic_names": [],
           "shapes": collections.Counter()}
    pos = 0
    dump = 0            # 16진 덤프(점·그림·OLE 바이트) 안 — 글자가 아니다

    def take(s):
        if dump:
            return
        for ch in html.unescape(s):
            if not ch.isspace():
                chars[ch] += 1

    def close(c):
        cells, known, unknown, ndata, ndraw, pname, kinds, sized = c
        if not cells and not ndraw and pname is not None:
            out["pictures"] += 1
            out["pic_names"].append(pname)
        elif cells:
            out["tables"] += 1
            out["cells"] += cells
        elif ndraw and known and not unknown and sized:
            out["shapes"].update(kinds)
            out["textboxes"] += kinds.count("DRAWTEXTBOX")
            out["lines"] += kinds.count("DRAWLINE")
        elif ndata or ndraw:
            out["unsupported"] += 1

    for t in _TOK.finditer(body):
        if t.start() > pos:
            take(body[pos:t.start()])
        pos = t.end()
        if t.group(2) is None:
            continue
        name, end = t.group(2).upper(), bool(t.group(1))
        if name in _DUMPS:
            dump = max(dump - 1, 0) if end else dump + 1
            continue
        if name == "CTRLCODE":
            if end:
                if ctl:
                    close(ctl.pop())
            else:
                ctl.append([0, 0, 0, 0, 0, None, [], False])
        elif ctl and not end:
            c = ctl[-1]
            if name == "CELL":
                if not re.search(r'\bMERGECONT\s*=\s*"?\s*1', t.group(0), re.I):     # 세로 합침이 덮는 칸(특허청 HML)은 칸이 아니다
                    c[0] += 1
            elif name == "DATA":
                c[3] += 1
                tag = t.group(0)
                c[7] = c[7] or _sized(tag)
                ty = re.search(r'\bTYPE\s*=\s*"?\s*(\d+)', tag, re.I)
                if not ty or ty.group(1) != "3":
                    nm = re.search(r'\b(?:NAME|FILENAME|FILE|PATH|PICNAME|SRC|LINK|HREF)\s*=\s*(?:"([^"]*)"|([^\s>]+))', tag, re.I)
                    c[5] = (nm.group(1) if nm and nm.group(1) is not None else nm.group(2) if nm else "")
            elif name == "DRAWOBJECT":
                c[4] += 1
            elif name == "DRAWCOMMONINFO":
                c[7] = c[7] or _sized(t.group(0))
            elif name in _KNOWN:
                c[1] += 1
                c[6].append(name)
            elif name.startswith("DRAW") and name not in _PARTS:
                c[2] += 1
    out["chars"] = chars
    return out


def _pic_hashes(data: bytes, names: list, src: str | None) -> set:
    """그림 바이트의 지문을 옮김 코드와 따로 만든다 — 꼬리 INFOBLOCK CODE=1 을 SIZE 만큼, 옆 파일은 이름 그대로."""
    import hashlib
    import os
    hs = set()
    n_pcx = 0

    def add(b):
        nonlocal n_pcx
        if b[:1] == b"\x0a":
            n_pcx += 1                  # PCX 는 BMP 로 풀어 넣으므로 지문 대신 수로 센다
        else:
            hs.add(hashlib.sha256(b).hexdigest())
    import base64
    import binascii
    for m in re.finditer(rb'<INFOBLOCK\b[^>]*?CODE\s*=\s*"?1"?[^>]*?SIZE\s*=\s*"?(\d+)"?[^>]*>', data, re.I):
        n = int(m.group(1))
        if n <= 32:
            continue
        blob = data[m.end():m.end() + n]
        if not re.match(rb"\s*</INFOBLOCK", data[m.end() + n:m.end() + n + 16], re.I):
            # 바이트 그대로가 아니면 닫는 꼬리표까지를 16진 또는 Base64 로 푼다(SIZE 와 길이가 맞을 때만)
            e = data.find(b"</", m.end())
            t = re.sub(rb"\s+", b"", data[m.end():e if e > 0 else len(data)])
            blob = b""
            for dec in (binascii.unhexlify, base64.b64decode):
                try:
                    c = dec(t)
                except (binascii.Error, ValueError):
                    continue
                if len(c) == n:
                    blob = c
                    break
        if len(blob) == n:
            add(blob[32:])
    for m in re.finditer(rb'<IMAGEDUMP\b[^>]*?SIZE\s*=\s*"?(\d+)"?[^>]*>', data, re.I):
        n = int(m.group(1))
        e = re.compile(rb"</IMAGEDUMP", re.I).search(data, m.end())
        h = re.sub(rb"[^0-9A-Fa-f]", b"", data[m.end():e.start() if e else len(data)])
        try:
            b = binascii.unhexlify(h[: len(h) // 2 * 2])
        except (binascii.Error, ValueError):
            continue
        if len(b) == n and n:
            magic = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"BM", b"\xd7\xcd\xc6\x9a", b"\x01\x00\x09\x00", b"II*\x00", b"MM\x00*", b"\x0a")
            add(b[32:] if (not b.startswith(magic) and b[32:].startswith(magic)) else b)
    if src:
        d = os.path.dirname(os.path.abspath(src))
        try:
            files = {f.lower(): f for f in os.listdir(d)}
        except OSError:
            files = {}
        for nm in names:
            base = re.split(r"[\\/]", nm or "")[-1].lower()
            if base in files:
                try:
                    with open(os.path.join(d, files[base]), "rb") as fh:
                        add(fh.read())
                except OSError:
                    pass
    return hs, n_pcx


def compare(data: bytes, doc, lost: int, src: str | None = None, pics: tuple | None = None) -> list[str]:
    """옮겨 읽은 문서(doc)와 독립으로 훑은 값이 다른 점들(없으면 빈 목록).
    pics = (넣은 그림 수, 자료를 못 찾아 자리만 둔 그림 수)."""
    from .render import walk_tables
    s = scan(data)
    diffs = []
    got = collections.Counter()

    def walk(blocks):
        for b in blocks:
            k = getattr(b, "kind", "")
            if k == "p":
                got.update(ch for ch in b.text if not ch.isspace())
            elif k == "table":
                got.update(ch for ch in (b.caption or "") if not ch.isspace())
                for c in b.cells:
                    walk(c.blocks)
            elif hasattr(b, "blocks"):
                walk(b.blocks)
    walk(doc.blocks)
    miss, extra = s["chars"] - got, got - s["chars"]
    if miss:
        diffs.append(f"원본에만 있는 글자 {sum(miss.values())}자(예: {''.join(list(miss)[:12])})")
    if extra:
        diffs.append(f"옮긴 쪽에만 있는 글자 {sum(extra.values())}자(예: {''.join(list(extra)[:12])})")
    tabs = list(walk_tables(doc.blocks))
    if len(tabs) != s["tables"]:
        diffs.append(f"표 수 원본 {s['tables']} / 옮김 {len(tabs)}")
    elif sum(len(t.cells) for t in tabs) != s["cells"]:
        diffs.append(f"표 칸 수 원본 {s['cells']} / 옮김 {sum(len(t.cells) for t in tabs)}")
    placed, missed = pics or (0, 0)
    if s["unsupported"] != lost - missed:
        diffs.append(f"모양을 옮기지 못한 개체 수 원본 {s['unsupported']} / 옮김 코드 보고 {lost - missed}")
    if s["pictures"] != placed + missed:
        diffs.append(f"그림 수 원본 {s['pictures']} / 옮김 {placed + missed}")
    if placed:
        import hashlib
        want, n_pcx = _pic_hashes(data, s["pic_names"], src)
        got_imgs = [doc.image_bytes(n) for n in list(doc.images)]
        got_h = [hashlib.sha256(b).hexdigest() for b in got_imgs if b]
        if len(got_h) != placed:
            diffs.append(f"넣은 그림 수 {placed} / 변환 자료 {len(got_h)}")
        same = sum(1 for h in got_h if h in want)
        if same + n_pcx < len(got_h):
            diffs.append(f"그림 바이트가 원본과 다름 {len(got_h) - same - n_pcx}개")
    return diffs
