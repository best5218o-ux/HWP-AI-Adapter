"""HWPML 1.x(한글 97 HML) 그림 자료 찾기 — 문서 꼬리(TAIL/INFOBLOCK)에 든 그림과, 문서 옆에 따로 둔 그림 파일.

HWPML 1.x 의 그림(CTRLCODE ID=IMAGE 안의 DATA, 그리기 개체가 아닌 것)은 두 가지로 온다.
  ① 문서 안 — 꼬리의 <INFOBLOCK CODE="1" SIZE="n">. HWP 3.0 추가 정보 블록 #1 과 같은 꼴:
     앞 16바이트 그림 이름, 16바이트 예약, 그 뒤가 그림 파일 바이트(엔진 hwp3 판독기와 같은 자리).
     SGML 안에 어떻게 적었는지(바이트 그대로·Base64·16진)는 공개 규격이 없어, 세 꼴을 모두 풀어 보고
     SIZE 와 길이가 맞고 그림 파일 머리(매직)가 맞는 것만 받는다. 맞는 것이 없으면 받지 않는다.
  ② 문서 밖 — DATA 의 NAME(파일 이름). 특허청 전자출원 HML 이 이 꼴이다(<data name="pct00001.jpg" type=2
     width=149 height=85 w2=112 h2=64>): 그림 파일을 HML 과 같은 폴더에 둔다.
     width/height 는 화면 점(96dpi), w2/h2 는 포인트(1/72인치) — 149점 × 72/96 = 112pt.

찾은 그림은 HWPX 가 받는 꼴(jpg·png·gif·bmp·wmf·emf·tif)이면 그대로, PCX 는 BMP 로 풀어 넣는다(그림 내용 그대로).
"""
from __future__ import annotations

import base64
import binascii
import os
import re
import struct

MAX_PIC = 50 * 1024 * 1024
_NAME_KEYS = ("NAME", "FILENAME", "FILE", "PATH", "PICNAME", "SRC", "LINK", "HREF")


def kind(b: bytes) -> str | None:
    """그림 파일 머리(매직)로 꼴을 안다. 모르면 None."""
    if not b or len(b) < 8:
        return None
    if b[:3] == b"\xff\xd8\xff":
        return "jpg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if b[:2] == b"BM" and len(b) >= 26:
        return "bmp"
    if b[:4] == b"\xd7\xcd\xc6\x9a" or b[:4] == b"\x01\x00\x09\x00":
        return "wmf"
    if len(b) >= 44 and b[:4] == b"\x01\x00\x00\x00" and b[40:44] == b" EMF":
        return "emf"
    if b[:4] in (b"II*\x00", b"MM\x00*"):
        return "tif"
    if b[0] == 0x0A and b[1] in (0, 2, 3, 4, 5) and b[2] in (0, 1) and len(b) > 128:
        return "pcx"
    return None


def pixel_size(b: bytes, k: str) -> tuple[int, int] | None:
    """그림의 점 크기(너비, 높이). 모르면 None."""
    try:
        if k == "png":
            return struct.unpack(">II", b[16:24])
        if k == "gif":
            return struct.unpack("<HH", b[6:10])
        if k == "bmp":
            w, h = struct.unpack("<ii", b[18:26])
            return abs(w), abs(h)
        if k == "pcx":
            x0, y0, x1, y1 = struct.unpack("<HHHH", b[4:12])
            return x1 - x0 + 1, y1 - y0 + 1
        if k == "jpg":
            i = 2
            while i + 9 < len(b):
                if b[i] != 0xFF:
                    i += 1
                    continue
                mk = b[i + 1]
                if mk in (0xD8, 0x01) or 0xD0 <= mk <= 0xD7:
                    i += 2
                    continue
                ln = struct.unpack(">H", b[i + 2:i + 4])[0]
                if mk in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", b[i + 5:i + 9])
                    return w, h
                i += 2 + ln
    except struct.error:
        return None
    return None


def pcx_to_bmp(b: bytes) -> bytes | None:
    """PCX(1·8비트 팔레트, 24비트 3면) → 24비트 BMP. 다른 꼴은 None."""
    try:
        bpp, x0, y0, x1, y1 = b[3], *struct.unpack("<HHHH", b[4:12])
        planes, bpl = b[65], struct.unpack("<H", b[66:68])[0]
        w, h = x1 - x0 + 1, y1 - y0 + 1
        if w <= 0 or h <= 0 or w * h > 40_000_000:
            return None
        line = planes * bpl
        out = bytearray()
        i, need = 128, line * h
        data = b
        while len(out) < need and i < len(data):
            c = data[i]
            i += 1
            if b[2] == 1 and c >= 0xC0:
                n = c & 0x3F
                if i >= len(data):
                    break
                out += bytes([data[i]]) * n
                i += 1
            else:
                out.append(c)
        if len(out) < need:
            return None
        if bpp == 8 and planes == 1:
            pal = data[-768:] if len(data) >= 769 and data[-769] == 0x0C else bytes(range(256)) * 3
            px = lambda r, x: pal[r[x] * 3:r[x] * 3 + 3]
        elif bpp == 8 and planes == 3:
            px = lambda r, x: bytes((r[x], r[bpl + x], r[2 * bpl + x]))
        elif bpp == 1 and planes == 1:
            px = lambda r, x: b"\xff\xff\xff" if (r[x >> 3] >> (7 - (x & 7))) & 1 else b"\x00\x00\x00"
        else:
            return None
        rowpad = (-(w * 3)) % 4
        rows = []
        for y in range(h):
            r = out[y * line:(y + 1) * line]
            rows.append(b"".join(px(r, x)[::-1] for x in range(w)) + b"\x00" * rowpad)   # RGB → BMP 의 BGR
        pix = b"".join(reversed(rows))
        hdr = struct.pack("<2sIHHI", b"BM", 54 + len(pix), 0, 0, 54)
        info = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(pix), 3780, 3780, 0, 0)
        return hdr + info + pix
    except (IndexError, struct.error):
        return None


def _payload(raw: bytes, start: int, size: int) -> bytes | None:
    """INFOBLOCK 안 내용을 푼다 — 바이트 그대로(SIZE 만큼) · Base64 · 16진 중 SIZE 와 맞는 것."""
    if size > 0 and start + size <= len(raw):
        tail = raw[start + size:start + size + 24].lstrip()
        if tail[:12].upper() == b"</INFOBLOCK>" or tail[:11].upper() == b"</INFOBLOCK":
            return raw[start:start + size]
    end = re.compile(rb"</INFOBLOCK\s*>", re.I).search(raw, start)
    body = raw[start:end.start() if end else len(raw)]
    flat = re.sub(rb"\s+", b"", body)
    outs = []
    if flat and re.fullmatch(rb"[0-9A-Fa-f]+", flat) and len(flat) % 2 == 0:
        outs.append(binascii.unhexlify(flat))
    if flat and re.fullmatch(rb"[A-Za-z0-9+/=]+", flat):
        try:
            outs.append(base64.b64decode(flat + b"=" * (-len(flat) % 4)))
        except (binascii.Error, ValueError):
            pass
    outs.append(body)
    for o in outs:
        if size <= 0 or len(o) == size:
            return o
    return None


class Pictures:
    """문서 하나의 그림 자료. get(DATA 속성) → (꼴, 바이트, 점 크기, 어디서) 또는 None."""

    def __init__(self, raw: bytes, src: str | None = None):
        self.src = src
        self.blocks = []            # [(이름, 꼴, 바이트)] — 꼬리 INFOBLOCK CODE=1, 문서 차례
        self.used = set()
        self.misses = []            # 찾지 못한 그림 이름(검증서 안내용)
        for m in re.finditer(rb"<INFOBLOCK\b([^>]*)>", raw, re.I):
            a = {k.upper(): v for k, v in re.findall(rb'([A-Za-z]+)\s*=\s*"?([^"\s>]*)', m.group(1))}
            try:
                code, size = int(a.get(b"CODE", b"-1")), int(a.get(b"SIZE", b"-1"))
            except ValueError:
                continue
            if code != 1 or size == 0:
                continue
            p = _payload(raw, m.end(), size)
            if not p:
                continue
            name, img = "", None
            if len(p) > 32 and kind(p[32:]):
                name = p[:16].split(b"\x00")[0].decode("cp949", "replace").strip()
                img = p[32:]
            else:
                for off in range(0, min(len(p) - 8, 96)):
                    if kind(p[off:]):
                        img = p[off:]
                        break
            if img:
                self.blocks.append((name, kind(img), img))

    @staticmethod
    def _base(v: str) -> str:
        return re.split(r"[\\/]", v.strip())[-1].strip()

    def _external(self, name: str):
        if not self.src or not name:
            return None
        base = self._base(name)
        d = os.path.dirname(os.path.abspath(self.src))
        stem = os.path.splitext(os.path.basename(self.src))[0]
        for folder in (d, os.path.join(d, stem), os.path.join(d, stem + "_files"), os.path.join(d, "images")):
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for f in names:
                if f.lower() == base.lower():
                    p = os.path.join(folder, f)
                    try:
                        if 0 < os.path.getsize(p) <= MAX_PIC:
                            with open(p, "rb") as fh:
                                b = fh.read()
                            if kind(b):
                                return b
                    except OSError:
                        pass
        return None

    def get(self, a: dict):
        name = next((a[k] for k in _NAME_KEYS if a.get(k)), "")
        hit = None
        if name:
            base = self._base(name).lower()
            for i, (n, k, b) in enumerate(self.blocks):
                if i not in self.used and n and self._base(n).lower() == base:
                    self.used.add(i)
                    hit = (k, b, "문서 안")
                    break
            if hit is None:
                b = self._external(name)
                if b is not None:
                    hit = (kind(b), b, "옆 파일")
        if hit is None:
            for i, (n, k, b) in enumerate(self.blocks):
                if i not in self.used and not (name and n):
                    self.used.add(i)
                    hit = (k, b, "문서 안")
                    break
        if hit is None:
            self.misses.append(self._base(name) if name else "(이름 없음)")
            return None
        k, b, where = hit
        if k == "pcx":
            bmp = pcx_to_bmp(b)
            if bmp is None:
                self.misses.append((self._base(name) if name else "(이름 없음)") + "(PCX 꼴 못 풂)")
                return None
            k, b = "bmp", bmp
        return k, b, pixel_size(b, k), where


def from_bytes(b: bytes, a: dict | None = None):
    """개체 안에 바로 든 그림 바이트(IMAGEDUMP) → (꼴, 바이트, 점 크기, "문서 안") 또는 None.
    파일 바이트 그대로가 보통이고, HWP 3.0 추가 정보 블록 꼴(이름 16 + 예약 16 + 그림)도 받는다."""
    if not b:
        return None
    img = b if kind(b) else (b[32:] if len(b) > 32 and kind(b[32:]) else None)
    if img is None:
        return None
    k = kind(img)
    if k == "pcx":
        img = pcx_to_bmp(img)
        if img is None:
            return None
        k = "bmp"
    return k, img, pixel_size(img, k), "문서 안"


def is_picture_data(a: dict) -> bool:
    """CTRLCODE 안 DATA 가 그리기(TYPE 3)가 아닌 그림인가."""
    t = str(a.get("TYPE", "")).strip()
    return t != "3"
