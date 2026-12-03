"""변환 결과 HWPX 뒤처리(데스크톱 엔진 래퍼와 웹 시험판이 함께 쓴다). 엔진(rhwp) 소스는 고치지 않고, 변환본 zip 안 XML·BinData 만 원본 HWP 와 맞춰 바로잡는다.
C86 확장자 없는 그림 복원 · C88 문단 안 마지막 쪽번호 위치 · C90 교정부호 필드 type · C92 주석 안 자동번호 · C93 한컴 기호 코드 · C95 변경 추적 삭제·삽입 이력. 모두 (원본 경로, 변환본 경로)를 받아 바꾼 곳 수를 돌려준다."""
from __future__ import annotations

import os


import threading

ERRORS: list = []   # 뒤처리 중 삼킨 오류(최근 200건만 둔다 — 감시·화면처럼 오래 도는 실행에서 끝없이 늘지 않게)
_TL = threading.local()   # 지금 이 스레드가 뒤처리 중인 문서의 오류(apply_all 이 알림으로 돌려준다)
_TMP_SUFFIXES = (".tmp", ".fix", ".fix2", ".ls", ".bf0", ".sv", ".cp", ".mf", ".stored", ".p5", ".sp", ".trk")


def _err(msg: str) -> None:
    ERRORS.append(msg)
    del ERRORS[:-200]
    cur = getattr(_TL, "errs", None)
    if cur is not None:
        cur.append(msg)


def _rm(p):
    try:
        os.remove(p)
    except OSError:
        pass


def _restore_extensionless_images(src, dst):
    """C86: HWP 의 BinData 항목에 확장자가 비어 있으면(옛 저장본) 엔진이 그림 데이터를 HWPX 에 싣지 못하고
    content.hpf 에 href="" 로 빈 항목만 남긴다(그림이 사라진다). 이 경우 원본 BinData 스트림에서 그림 데이터를 꺼내
    그림 형식을 머리 바이트(JPEG·PNG·GIF·BMP)로 확인한 뒤 BinData/imageN.<확장자> 로 넣고 content.hpf 를 고친다.
    형식을 모르면 건드리지 않는다. 고친 개수를 돌려준다(해당 없으면 0). 원본 파일은 바꾸지 않는다."""
    import re, struct, zipfile, zlib
    try:
        with open(src, "rb") as f:
            if f.read(8) != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                return 0
        zin = zipfile.ZipFile(dst)
        hpf = zin.read("Contents/content.hpf").decode("utf-8")
    except Exception as _e:
        _err(f"{type(_e).__name__}: {str(_e)[:80]}")
        return 0
    todo = re.findall(r'<opf:item id="image(\d+)" href="" media-type="application/octet-stream" isEmbeded="0"/>', hpf)
    if not todo:
        zin.close()
        return 0
    try:
        import olefile
        ole = olefile.OleFileIO(src)
    except Exception:
        zin.close()
        return 0
    try:
        fh = ole.openstream("FileHeader").read()
        comp = bool(struct.unpack_from("<I", fh, 36)[0] & 1)
        di = ole.openstream("DocInfo").read()
        if comp:
            di = zlib.decompress(di, -15)
        items = []   # DocInfo 순서대로 (스트림 이름, 압축방식)
        p = 0
        while p + 4 <= len(di):
            h = struct.unpack_from("<I", di, p)[0]; t = h & 0x3FF; sz = h >> 20; p += 4
            if sz == 0xFFF:
                sz = struct.unpack_from("<I", di, p)[0]; p += 4
            if t == 18:
                pl = di[p:p + sz]
                attr = struct.unpack_from("<H", pl, 0)[0]
                if attr & 0xF == 1 and len(pl) >= 6:
                    bid = struct.unpack_from("<H", pl, 2)[0]
                    ln = struct.unpack_from("<H", pl, 4)[0]
                    ext = pl[6:6 + ln * 2].decode("utf-16le", "replace")
                    items.append((f"BIN{bid:04X}" + (("." + ext) if ext else ""), (attr >> 4) & 3, ext))
                else:
                    items.append((None, 0, ""))
            p += sz
        add = {}
        for n in todo:
            i = int(n) - 1
            if not (0 <= i < len(items)) or items[i][0] is None or items[i][2]:
                continue
            name, mode, _ = items[i]
            if not ole.exists("BinData/" + name):
                continue
            b = ole.openstream("BinData/" + name).read()
            if mode == 1 or (mode == 0 and comp):
                try:
                    b = zlib.decompress(b, -15)
                except Exception:
                    pass
            kind = (".jpg", "image/jpeg") if b[:3] == b"\xff\xd8\xff" else (".png", "image/png") if b[:8] == b"\x89PNG\r\n\x1a\n" else (".gif", "image/gif") if b[:4] in (b"GIF8",) else (".bmp", "image/bmp") if b[:2] == b"BM" else None
            if not kind:
                continue
            add[n] = (f"BinData/image{n}{kind[0]}", kind[1], b)
    except Exception:
        add = {}
    finally:
        ole.close()
    if not add:
        zin.close()
        return 0
    new = hpf
    for n, (href, mt, _) in add.items():
        new = new.replace(f'<opf:item id="image{n}" href="" media-type="application/octet-stream" isEmbeded="0"/>',
                          f'<opf:item id="image{n}" href="{href}" media-type="{mt}" isEmbeded="1"/>', 1)
    tmp = dst + ".fix"
    try:
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                data = zin.read(zi.filename)
                if zi.filename == "Contents/content.hpf":
                    data = new.encode("utf-8")
                zout.writestr(zi, data, compress_type=zi.compress_type)
            for href, mt, b in add.values():
                zout.writestr(href, b, compress_type=zipfile.ZIP_DEFLATED)
        zin.close()
        os.replace(tmp, dst)
    except Exception:
        try:
            zin.close()
        except Exception:
            pass
        _rm(tmp)
        return 0
    return len(add)


def _restore_symbol_codepoints(src, dst):
    """C93: 엔진은 원본의 한컴 기호 글꼴 문자(U+A000~AFFF 영역, 예: U+A832)를 사용자 정의 영역 15면(U+F0832)으로 옮겨 저장한다. 한컴 한글 13 이
    같은 원본을 저장한 HWPX 는 원본 코드(U+A832)를 그대로 둔다(한컴 대조 2026-11-10, e09951a7ac17: 4종 40자 대응). 변환본에 U+F0000~F0FFF 문자가
    있고 원본에 대응하는 U+A000대 문자(하위 12비트 같음)가 있을 때만 되돌린다. 바꾼 글자 수를 돌려준다."""
    import re, zipfile
    PL = re.compile("[\U000f0000-\U000f0fff]")
    try:
        zin = zipfile.ZipFile(dst)
        names = [zi.filename for zi in zin.infolist() if zi.filename.startswith("Contents/section") and zi.filename.endswith(".xml")]
        xs = {n: zin.read(n).decode("utf-8") for n in names}
        if not any(PL.search(x) for x in xs.values()):
            return 0
        from . import api as _api
        from .render import plain_text as _pt
        orig = set(c for c in _pt(_api.read(src)) if 0xA000 <= ord(c) <= 0xAFFF)
        if not orig:
            return 0
        cnt = [0]
        def rep(m):
            c = chr(0xA000 | (ord(m.group(0)) & 0xFFF))
            if c in orig:
                cnt[0] += 1
                return c
            return m.group(0)
        patched = {}
        for n, x in xs.items():
            before = cnt[0]
            y = PL.sub(rep, x)
            if cnt[0] != before:
                patched[n] = y.encode("utf-8")
        if not cnt[0]:
            return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        import os
        os.replace(tmp, dst)
        return cnt[0]
    except Exception as _e:
        _err(f"{type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_note_autonum(dst):
    """C92: 엔진은 각주·미주 안의 autoNum num 을 문서 전체 누적 번호로 쓰면서 같은 주석의 footNote/endNote number 는 「쪽마다 다시 시작」 등을
    반영한 값으로 쓴다(restart-page.hwp: number=1,2,1 인데 autoNum num=1,2,3). 한컴 한글 13 의 HWPX 는 둘이 같다(1,2,1, 한컴 대조 2026-11-10).
    주석 요소 안 첫 autoNum(numType 이 FOOTNOTE/ENDNOTE)의 num 을 주석의 number 로 맞춘다. 바꾼 곳 수를 돌려준다."""
    import re, zipfile
    note = re.compile(r'(<hp:(footNote|endNote)\b[^>]*?\bnumber=")(\d+)("[^>]*>)(.*?)(</hp:\2>)', re.S)
    auto = re.compile(r'(<hp:autoNum\b[^>]*?\bnum=")(\d+)("[^>]*?numType="(?:FOOTNOTE|ENDNOTE)")')
    cnt = [0]
    def one(m):
        n = m.group(3)
        def sub(a):
            if a.group(2) == n:
                return a.group(0)
            cnt[0] += 1
            return a.group(1) + n + a.group(3)
        body, k = auto.subn(sub, m.group(5), count=1)
        return m.group(1) + n + m.group(4) + body + m.group(6)
    try:
        zin = zipfile.ZipFile(dst)
        patched = {}
        for zi in zin.infolist():
            if zi.filename.startswith("Contents/section") and zi.filename.endswith(".xml"):
                x = zin.read(zi.filename).decode("utf-8")
                before = cnt[0]
                y = note.sub(one, x)
                if cnt[0] != before:
                    patched[zi.filename] = y.encode("utf-8")
        if not cnt[0]:
            return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        import os
        os.replace(tmp, dst)
        return cnt[0]
    except Exception as _e:
        _err(f"{type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_equation_child_order(dst):
    """C107: 엔진은 <hp:equation> 안에 <hp:script> 를 <hp:sz> 앞에 쓴다. OWPML(EquationType = AbstractShapeObjectType 의
    sz·pos·outMargin·caption·shapeComment 다음에 script)과 한컴 저장본은 script 를 맨 뒤에 둔다. 한컴 열기 시험(2026-11-10,
    58edc88128ce 수식 1,724개)에서 이 순서만 한컴처럼 바꾼 판이 원본과 같은 쪽 수(22)였고 엔진 순서는 23쪽이었다.
    script 를 equation 끝으로 옮기고, protect 가 없는 sz 에 protect="0" 을 붙인다(한컴 표기). 바꾼 수식 수를 돌려준다."""
    import re, zipfile, os
    eq = re.compile(r'(<hp:equation\b[^>]*>)(.*?)(</hp:equation>)', re.S)
    sc = re.compile(r'<hp:script>.*?</hp:script>|<hp:script/>', re.S)
    def fix(m):
        body = m.group(2)
        s1 = sc.search(body)
        if not s1:
            return m.group(0), 0
        rest = body[:s1.start()] + body[s1.end():]
        rest2 = re.sub(r'(<hp:sz\b(?![^>]*\bprotect=)[^>]*?)/>', r'\1 protect="0"/>', rest, count=1)
        new = rest2 + s1.group(0)
        return (m.group(1) + new + m.group(3), 0 if new == body else 1)
    try:
        zin = zipfile.ZipFile(dst)
        patched = {}; total = 0
        for zi in zin.infolist():
            if zi.filename.startswith("Contents/section") and zi.filename.endswith(".xml"):
                x = zin.read(zi.filename).decode("utf-8")
                if "<hp:equation" not in x:
                    continue
                k = [0]
                def f2(m):
                    r, c = fix(m); k[0] += c; return r
                y = eq.sub(f2, x)
                if k[0]:
                    patched[zi.filename] = y.encode("utf-8"); total += k[0]
        if not total:
            zin.close(); return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return total
    except Exception as _e:
        _err(f"{type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_negative_out_margin(dst):
    """C106: 엔진이 HWP 바깥 여백 0xFFFF 를 -1 로 읽어 <hp:outMargin left="-1" …> 로 쓰는 경우가 있다(d0800ca0826e 표).
    한컴 한글 2024 가 같은 원본을 저장한 HWPX 440건에는 음수 바깥 여백이 하나도 없고 이 자리는 0 이다(한컴 대조 2026-11-10).
    음수 값만 0 으로 바꾼다. 바꾼 요소 수를 돌려준다."""
    import re, zipfile, os
    pat = re.compile(r'<hp:outMargin ([^>]*?)/>')
    try:
        zin = zipfile.ZipFile(dst)
        patched = {}; total = 0
        for zi in zin.infolist():
            if zi.filename.startswith("Contents/section") and zi.filename.endswith(".xml"):
                x = zin.read(zi.filename).decode("utf-8")
                if '<hp:outMargin left="-' not in x and '="-' not in x:
                    continue
                k = [0]
                def f2(m):
                    b = re.sub(r'="-\d+"', '="0"', m.group(1))
                    if b == m.group(1):
                        return m.group(0)
                    k[0] += 1
                    return f'<hp:outMargin {b}/>'
                y = pat.sub(f2, x)
                if k[0]:
                    patched[zi.filename] = y.encode("utf-8"); total += k[0]
        if not total:
            zin.close(); return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return total
    except Exception as _e:
        _err(f"{type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _field_extra_props(src):
    """원본 HWP 필드 컨트롤(%xxx) 머리의 「추가 속성」 바이트를 필드 인스턴스 id 별로 모은다. 실패하면 빈 사전."""
    import struct, zlib
    out = {}
    try:
        with open(src, "rb") as f:
            if f.read(8) != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                return out
        import olefile
        ole = olefile.OleFileIO(src)
        try:
            fh = ole.openstream("FileHeader").read()
            flags = struct.unpack_from("<I", fh, 36)[0]
            if flags & 0x6:
                return out
            si = 0
            while ole.exists(f"BodyText/Section{si}"):
                d = ole.openstream(f"BodyText/Section{si}").read()
                if flags & 1:
                    d = zlib.decompress(d, -15)
                p = 0
                while p + 4 <= len(d):
                    h = struct.unpack_from("<I", d, p)[0]; t = h & 0x3FF; sz = h >> 20; p += 4
                    if sz == 0xFFF:
                        sz = struct.unpack_from("<I", d, p)[0]; p += 4
                    if t == 71 and sz >= 15 and d[p + 3:p + 4] == b"%":
                        n = struct.unpack_from("<H", d, p + 9)[0]
                        q = p + 11 + 2 * n
                        if q + 4 <= p + sz:
                            out[struct.unpack_from("<I", d, q)[0]] = d[p + 8]
                    p += sz
                si += 1
        finally:
            ole.close()
    except Exception as _e:
        _err(f"fieldprops {type(_e).__name__}: {str(_e)[:80]}")
    return out


def _fix_field_ids(dst, src=None):
    """C112(후보): 한컴 한글 13(0,0,3901)이 저장한 HWPX 는 모든 fieldBegin 에 zorder·fieldid 를, fieldEnd 에 fieldid 를 쓴다
    (대량 판정 642건 전수, 2026-11-10). fieldid = 필드 컨트롤 ID 4글자를 big-endian 정수로 읽은 값('%%me'=623209829 …),
    zorder = 메모(MEMO)는 문서 안 나타난 순서 1,2,3…, 그 밖은 -1. 누름틀(CLICK_HERE)은 parameters 에 Prop(원본 필드 머리의
    추가 속성 바이트)·Direction(Command 안 안내문)을 더 써 cnt=3 이다(518cb939079e 한컴 저장본). 엔진은 이것들을 쓰지 않는다.
    확인된 7종만 채우고, 이미 있으면 건드리지 않는다. 채운 개수를 돌려준다."""
    import re, zipfile, os
    _cid = {"MEMO": b"%%me", "HYPERLINK": b"%hlk", "CLICK_HERE": b"%clk", "FORMULA": b"%fmu",
            "BOOKMARK": b"%bmk", "DATE": b"%dte", "PATH": b"%pat", "MAILMERGE": b"%mmg"}
    props = _field_extra_props(src) if src else {}
    pat = re.compile(r'<hp:fieldBegin\b([^>]*?)(?:/>()|>(.*?)</hp:fieldBegin>)', re.S)
    pend = re.compile(r'<hp:fieldEnd\b([^>]*?)/>')
    try:
        zin = zipfile.ZipFile(dst)
        names = [n for n in zin.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)]
        names.sort(key=lambda n: int(re.sub(r"\D", "", n) or 0))
        patched = {}; total = 0; memo = [0]; bid_type = {}
        def rep(m):
            selfclose = m.group(2) is not None
            a, body = m.group(1), (m.group(3) or "")
            t = re.search(r'\btype="(\w+)"', a)
            i = re.search(r'\bid="(\d+)"', a)
            if not t or t.group(1) not in _cid:
                return m.group(0)
            if i:
                bid_type[i.group(1)] = t.group(1)
            if "fieldid=" not in a and "zorder=" not in a:
                if t.group(1) == "MEMO":
                    memo[0] += 1; z = memo[0]
                else:
                    z = -1
                a = f'{a} zorder="{z}" fieldid="{int.from_bytes(_cid[t.group(1)], "big")}"'
            if t.group(1) == "CLICK_HERE" and i and int(i.group(1)) in props and 'name="Prop"' not in body:
                pm = re.search(r'<hp:parameters cnt="(\d+)"([^>]*)>(.*?)</hp:parameters>', body, re.S)
                cm = re.search(r'Direction:wstring:(\d+):', body)
                if pm and cm:
                    k = int(cm.group(1)); st = cm.end()
                    # 4차 F2: k 는 「풀린 글」의 글자 수다. body 는 XML 이스케이프된 글이라 그대로 자르면
                    # &apos; 같은 엔티티 한가운데서 잘려 XML 이 깨진다(d3ad91a749c0). 엔티티를 한 글자로 센다.
                    en = body.find("<", st)
                    toks = re.findall(r'&(?:#[0-9]+|#x[0-9A-Fa-f]+|[A-Za-z]+);|[^&]', body[st:en if en >= 0 else len(body)])
                    direc = "".join(toks[:k])
                    inner = f'<hp:integerParam name="Prop">{props[int(i.group(1))]}</hp:integerParam>' + pm.group(3)
                    inner += f'<hp:stringParam name="Direction">{direc}</hp:stringParam>'
                    body = body[:pm.start()] + f'<hp:parameters cnt="{int(pm.group(1)) + 2}"{pm.group(2)}>{inner}</hp:parameters>' + body[pm.end():]
            if selfclose:
                return f'<hp:fieldBegin{a}/>'
            return f'<hp:fieldBegin{a}>{body}</hp:fieldBegin>'
        def rep_end(m):
            a = m.group(1)
            if "fieldid=" in a:
                return m.group(0)
            b = re.search(r'beginIDRef="(\d+)"', a)
            ty = bid_type.get(b.group(1)) if b else None
            if not ty:
                return m.group(0)
            return f'<hp:fieldEnd{a} fieldid="{int.from_bytes(_cid[ty], "big")}"/>'
        for n in names:
            x = zin.read(n).decode("utf-8")
            y = pat.sub(rep, x)
            y = pend.sub(rep_end, y)
            if y != x:
                patched[n] = y.encode("utf-8"); total += 1
        if not total:
            return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return sum(v.count(b"fieldid=") for v in patched.values())
    except Exception as _e:
        _err(f"{type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_script_manifest_ids(dst):
    """C113: 엔진은 content.hpf 에 문서 스크립트를 id="rhwpHeaderScript"·"rhwpSourceScript" 로 올리고 settings 뒤에 둔다.
    한컴 한글 13(0,0,3901)은 이 id 의 스크립트를 문서 스크립트로 읽지 않아, 변환본을 한글에서 열면 스크립트가 돌지 않고
    다시 저장하면 스크립트가 사라진다(대량 판정: 원본에 스크립트가 남은 13건 모두 변환본 쪽에서 사라짐, 6ba1b5fb0425 은
    스크립트가 채우는 연도 2026 대신 저장값 2010). 한컴 저장본과 같은 id(headersc·sourcesc)·순서(스크립트 다음 settings)로 바꾼다."""
    import re, zipfile, os
    try:
        zin = zipfile.ZipFile(dst)
        if "Contents/content.hpf" not in zin.namelist():
            return 0
        x = zin.read("Contents/content.hpf").decode("utf-8")
        if "rhwpHeaderScript" not in x and "rhwpSourceScript" not in x:
            return 0
        y = x.replace('"rhwpHeaderScript"', '"headersc"').replace('"rhwpSourceScript"', '"sourcesc"')
        m = re.search(r'(<opf:item id="settings"[^>]*/>)((?:<opf:item id="(?:headersc|sourcesc)"[^>]*/>)+)', y)
        if m:
            y = y[:m.start()] + m.group(2) + m.group(1) + y[m.end():]
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                data = y.encode("utf-8") if zi.filename == "Contents/content.hpf" else zin.read(zi.filename)
                zout.writestr(zi, data, compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return 1
    except Exception as _e:
        _err(f"script-manifest {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _hwp_char_counts(src, codes):
    """원본 HWP 본문 PARA_TEXT 에서 주어진 UTF-16 코드들의 개수. 읽지 못하면 None."""
    import struct, zlib
    try:
        with open(src, "rb") as f:
            if f.read(8) != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                return None
        import olefile
        ole = olefile.OleFileIO(src)
        try:
            fl = struct.unpack_from("<I", ole.openstream("FileHeader").read(), 36)[0]
            if fl & 0x6:
                return None
            cnt = {c: 0 for c in codes}; si = 0
            while ole.exists(f"BodyText/Section{si}"):
                d = ole.openstream(f"BodyText/Section{si}").read()
                if fl & 1:
                    d = zlib.decompress(d, -15)
                p = 0
                while p + 4 <= len(d):
                    h = struct.unpack_from("<I", d, p)[0]; t = h & 0x3FF; sz = h >> 20; p += 4
                    if sz == 0xFFF:
                        sz = struct.unpack_from("<I", d, p)[0]; p += 4
                    if t == 67:
                        w = struct.unpack_from(f"<{sz // 2}H", d, p)
                        for c in codes:
                            cnt[c] += w.count(c)
                    p += sz
                si += 1
            return cnt
        finally:
            ole.close()
    except Exception as _e:
        _err(f"charcount {type(_e).__name__}: {str(_e)[:80]}")
        return None


def _fix_soft_hyphen(src, dst):
    """C114: HWP 문자 24(하이픈 제어 문자)를 엔진이 어떤 문단에서는 <hp:hypen/>(한컴 표기)로, 어떤 문단에서는 글자 U+00AD 로
    쓴다(c9ef76195394: 원본 문자24 12개 → 변환본 U+00AD 12개, 한컴 저장본은 <hp:hypen/> 12개). 원본에 글자 U+00AD 가 하나도 없고
    「변환본 U+00AD 수 + <hp:hypen/> 수 = 원본 문자24 수」일 때만 변환본의 U+00AD 를 <hp:hypen/> 으로 바꾼다. 바꾼 수를 돌려준다."""
    import re, zipfile, os
    cnt = _hwp_char_counts(src, (24, 0xAD))
    if not cnt or cnt[0xAD] != 0 or cnt[24] == 0:
        return 0
    try:
        zin = zipfile.ZipFile(dst)
        names = [n for n in zin.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)]
        texts = {n: zin.read(n).decode("utf-8") for n in names}
        shy = sum(t.count("\u00ad") for t in texts.values()); hy = sum(t.count("<hp:hypen/>") for t in texts.values())
        if shy == 0 or shy + hy != cnt[24]:
            return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                data = texts[zi.filename].replace("\u00ad", "<hp:hypen/>").encode("utf-8") if zi.filename in texts else zin.read(zi.filename)
                zout.writestr(zi, data, compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return shy
    except Exception as _e:
        _err(f"softhyphen {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_caret_position(src, dst):
    """C115: 엔진은 settings.xml 의 커서 위치를 늘 listIDRef=0 paraIDRef=0 pos=16 으로 쓴다. 원본 HWP 의 DocInfo 문서 속성
    (DOCUMENT_PROPERTIES)에는 실제 커서 위치(목록 id·문단 id·글자 위치)가 있고, 한컴 저장본은 이 값을 그대로 쓴다.
    한컴 한글 13 은 연 문서의 커서가 누름틀 안에 놓이면 누름틀 안내문을 본문 글로 넣어 저장한다(518cb939079e·f8fc3f24f7c4:
    「제목 입력」 9자가 생김 — settings.xml 만 한컴 저장본 것으로 바꾸면 사라짐, 2026-11-10 시험18). 원본 값으로 바꾼다."""
    import re, struct, zlib, zipfile, os
    try:
        with open(src, "rb") as f:
            if f.read(8) != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                return 0
        import olefile
        ole = olefile.OleFileIO(src)
        try:
            fl = struct.unpack_from("<I", ole.openstream("FileHeader").read(), 36)[0]
            if fl & 0x6:
                return 0
            d = ole.openstream("DocInfo").read()
        finally:
            ole.close()
        if fl & 1:
            d = zlib.decompress(d, -15)
        h = struct.unpack_from("<I", d, 0)[0]
        if h & 0x3FF != 16 or (h >> 20) < 26:
            return 0
        lst, para, pos = struct.unpack_from("<3I", d, 4 + 14)
        zin = zipfile.ZipFile(dst)
        if "settings.xml" not in zin.namelist():
            return 0
        x = zin.read("settings.xml").decode("utf-8")
        new = f'<ha:CaretPosition listIDRef="{lst}" paraIDRef="{para}" pos="{pos}"/>'
        y, k = re.subn(r'<ha:CaretPosition\b[^>]*/>', new, x)
        if not k or y == x:
            return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, y.encode("utf-8") if zi.filename == "settings.xml" else zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return 1
    except Exception as _e:
        _err(f"caret {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_note_suffix(src, dst):
    """C117: 원본 HWP 의 각주·미주 모양(FOOTNOTE_SHAPE, 구역마다 각주·미주 순서로 1개씩)의 앞·뒤 장식 문자가 0(없음)이어도
    엔진은 suffixChar=")" 를 쓴다. 한컴 저장본은 "" — 화면의 각주 번호가 「1」 대신 「1)」로 바뀐다(대량 판정 70문서,
    032b5fc93b1f 각주 230개). 구역별 원본 값으로 footNotePr·endNotePr 와 본문 안 각주·미주 번호(autoNum FOOTNOTE/ENDNOTE)의
    prefixChar·suffixChar 를 맞춘다. 바꾼 곳 수를 돌려준다."""
    import re, struct, zlib, zipfile, os
    try:
        with open(src, "rb") as f:
            if f.read(8) != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                return 0
        import olefile
        ole = olefile.OleFileIO(src)
        shapes = {}
        try:
            fl = struct.unpack_from("<I", ole.openstream("FileHeader").read(), 36)[0]
            if fl & 0x6:
                return 0
            si = 0
            while ole.exists(f"BodyText/Section{si}"):
                d = ole.openstream(f"BodyText/Section{si}").read()
                if fl & 1:
                    d = zlib.decompress(d, -15)
                p = 0; recs = []
                while p + 4 <= len(d) and len(recs) < 2:
                    h = struct.unpack_from("<I", d, p)[0]; t = h & 0x3FF; sz = h >> 20; p += 4
                    if sz == 0xFFF:
                        sz = struct.unpack_from("<I", d, p)[0]; p += 4
                    if t == 74 and sz >= 10:
                        _a, _u, pre, suf = struct.unpack_from("<I3H", d, p)
                        recs.append((chr(pre) if pre else "", chr(suf) if suf else ""))
                    p += sz
                if len(recs) == 2:
                    shapes[si] = recs
                si += 1
        finally:
            ole.close()
        if not shapes:
            return 0
        from xml.sax.saxutils import escape as _esc
        zin = zipfile.ZipFile(dst); patched = {}; total = [0]
        for n in zin.namelist():
            m = re.fullmatch(r"Contents/section(\d+)\.xml", n)
            if not m or int(m.group(1)) not in shapes:
                continue
            (fpre, fsuf), (epre, esuf) = shapes[int(m.group(1))]
            x = zin.read(n).decode("utf-8")
            def setfmt(tag, pre, suf):
                def r(mm):
                    t = mm.group(0)
                    t2 = re.sub(r'prefixChar="[^"]*"', f'prefixChar="{_esc(pre, {chr(34): "&quot;"})}"', t)
                    t2 = re.sub(r'suffixChar="[^"]*"', f'suffixChar="{_esc(suf, {chr(34): "&quot;"})}"', t2)
                    if t2 != t:
                        total[0] += 1
                    return t2
                return r
            y = re.sub(r'(?<=<hp:footNotePr>)<hp:autoNumFormat [^>]*/>', setfmt("f", fpre, fsuf), x)
            y = re.sub(r'(?<=<hp:endNotePr>)<hp:autoNumFormat [^>]*/>', setfmt("e", epre, esuf), y)
            y = re.sub(r'(?<=numType="FOOTNOTE">)<hp:autoNumFormat [^>]*/>', setfmt("f", fpre, fsuf), y)
            y = re.sub(r'(?<=numType="ENDNOTE">)<hp:autoNumFormat [^>]*/>', setfmt("e", epre, esuf), y)
            # 각주·미주 컨트롤 자체의 장식 문자(HWP 컨트롤 머리의 값)는 한컴이 쓰지 않는다 — 엔진이 suffixChar="41" 로 실으면 한컴은
            # 번호를 「1)」로 보인다(032b5fc93b1f). 한컴 저장본과 같게 뺀다.
            y2 = re.sub(r'(<hp:(?:footNote|endNote)\b[^>]*?) suffixChar="\d*"', r'\1', y)
            if y2 != y:
                total[0] += 1
            y = y2
            if y != x:
                patched[n] = y.encode("utf-8")
        if not patched:
            return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return total[0]
    except Exception as _e:
        _err(f"notesuffix {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_column_enums(dst):
    """C116: 다단 정의(colPr)의 단 종류를 엔진이 OWPML 표기가 아닌 「BalancedNewspaper」·「Parallel」로 써서 한컴이 일반 다단
    (NEWSPAPER)으로 읽는다 — 균형 다단이 풀려 쪽 수가 달라짐(71c23f5e9201 7→8쪽). 또 단 사이 구분선(colLine)의 점선·파선을
    서로 바꿔 쓴다(대량 판정 짝 비교: 한컴 DASH↔엔진 DOT 25곳, 한컴 DOT↔엔진 DASH 1곳, 실선·동그라미는 일치).
    한컴 표기(BALANCED_NEWSPAPER·PARALLEL)와 맞는 선 종류로 바로잡는다. 바꾼 곳 수를 돌려준다."""
    import re, zipfile, os
    try:
        zin = zipfile.ZipFile(dst); patched = {}; total = 0
        for n in zin.namelist():
            if not re.fullmatch(r"Contents/section\d+\.xml", n):
                continue
            x = zin.read(n).decode("utf-8")
            y = x.replace('<hp:colPr id="" type="BalancedNewspaper"', '<hp:colPr id="" type="BALANCED_NEWSPAPER"')
            y = re.sub(r'(<hp:colPr\b[^>]*\btype=")BalancedNewspaper"', r'\1BALANCED_NEWSPAPER"', y)
            y = re.sub(r'(<hp:colPr\b[^>]*\btype=")Parallel"', r'\1PARALLEL"', y)
            y = re.sub(r'<hp:colLine type="(DOT|DASH)"', lambda m: '<hp:colLine type="%s"' % ("DASH" if m.group(1) == "DOT" else "DOT"), y)
            if y != x:
                total += sum(1 for a, b in zip(re.findall(r"<hp:col(?:Pr|Line)\b[^>]*>", x), re.findall(r"<hp:col(?:Pr|Line)\b[^>]*>", y)) if a != b)
                patched[n] = y.encode("utf-8")
        if not patched:
            return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return total
    except Exception as _e:
        _err(f"colenum {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_column_widths(src, dst):
    """C118: 단 너비를 따로 정한 다단(colPr sameSz="0")을 엔진이 단 너비(colSz) 없이 써서, 한컴이 단 너비를 0 에 가깝게 잡아
    표가 납작해지고 쪽이 늘어난다(87ac4934e661 구역3: 원본 colSz width=32768 gap=0, 13→14쪽). 원본 HWP 의 다단 정의(cold)
    컨트롤에서 단마다 (너비, 간격)을 읽어 같은 순서의 colPr 에 넣는다. 구역별 개수가 맞을 때만. 채운 colPr 수를 돌려준다."""
    import re, struct, zlib, zipfile, os
    try:
        with open(src, "rb") as f:
            if f.read(8) != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                return 0
        import olefile
        ole = olefile.OleFileIO(src); cols = {}
        try:
            fl = struct.unpack_from("<I", ole.openstream("FileHeader").read(), 36)[0]
            if fl & 0x6:
                return 0
            si = 0
            while ole.exists(f"BodyText/Section{si}"):
                d = ole.openstream(f"BodyText/Section{si}").read()
                if fl & 1:
                    d = zlib.decompress(d, -15)
                p = 0; lst = []
                while p + 4 <= len(d):
                    h = struct.unpack_from("<I", d, p)[0]; t = h & 0x3FF; sz = h >> 20; p += 4
                    if sz == 0xFFF:
                        sz = struct.unpack_from("<I", d, p)[0]; p += 4
                    if t == 71 and d[p:p + 4] == b"dloc" and sz >= 8:
                        attr = struct.unpack_from("<H", d, p + 4)[0]; cnt = (attr >> 2) & 0xFF; same = (attr >> 12) & 1
                        ws = []
                        if not same and sz >= 8 + 4 * cnt:
                            ws = [struct.unpack_from("<2H", d, p + 8 + 4 * k) for k in range(cnt)]
                        lst.append(ws)
                    p += sz
                cols[si] = lst
                si += 1
        finally:
            ole.close()
        zin = zipfile.ZipFile(dst); patched = {}; total = 0
        for n in zin.namelist():
            m = re.fullmatch(r"Contents/section(\d+)\.xml", n)
            if not m or int(m.group(1)) not in cols:
                continue
            lst = cols[int(m.group(1))]
            x = zin.read(n).decode("utf-8")
            found = list(re.finditer(r"<hp:colPr\b[^>]*?(/?)>", x))
            if len(found) != len(lst):
                continue
            out = []; last = 0
            for mm, ws in zip(found, lst):
                tag = mm.group(0)
                if mm.group(1) == "/" and 'sameSz="0"' in tag and ws:
                    out.append(x[last:mm.start()])
                    out.append(tag[:-2] + ">" + "".join(f'<hp:colSz width="{w}" gap="{g}"/>' for w, g in ws) + "</hp:colPr>")
                    last = mm.end(); total += 1
            if last:
                out.append(x[last:])
                patched[n] = "".join(out).encode("utf-8")
        if not patched:
            return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return total
    except Exception as _e:
        _err(f"colwidth {type(_e).__name__}: {str(_e)[:80]}")
        return 0


_EQ_SIG = {(1125, 78): (900, 86), (1163, 79): (1050, 88), (1190, 74): (1078, 71), (1305, 81): (1080, 88), (1584, 85): (1362, 91)}


def _fix_equation_sizes(dst):
    """C121(기본 켜짐, 끄려면 HWPAI_EQSIZE=0): 옛 한글 수식 조판으로 저장된 수식 크기를 한글 2024 값으로 바꾼다.
    한글은 HWP 를 열 때 수식 크기를 다시 계산하지만 HWPX 는 저장값을 쓴다(58edc88128ce 22 대 23쪽).
    저장소 2,286건 수식 51,745개를 한컴 저장본과 대조: 기준 크기 900 에서 높이·기준선 (1125,78)·(1163,79)·(1190,74)·
    (1305,81)·(1584,85) 는 한컴이 맞게 계산한 수식에는 한 번도 없고, 낡은 문서에만 있다(→ 각각 (900,86)·(1050,88)·(1078,71)·
    (1080,88)·(1362,91)). 이 표지가 5개 이상인 문서만 고치고, 그 문서의 수식은 프라임 하나에 너비 150 을 더한다
    (한컴 대조 1,384건 일관). 대조 결과: 바뀐 수식 중 맞던 수식 0, 한컴 값과 같아진 수식 1,380, 가까워진 수식 245, 멀어진 수식 0.
    바꾼 수식 수를 돌려준다."""
    import re, zipfile, os
    try:
        zin = zipfile.ZipFile(dst)
        secs = [n for n in zin.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)]
        texts = {n: zin.read(n).decode("utf-8") for n in secs}
        eqre = re.compile(r'<hp:equation\b([^>]*)>(.*?)</hp:equation>', re.S)
        def parts(a, b):
            bu = re.search(r'baseUnit="(\d+)"', a); bl = re.search(r'baseLine="(\d+)"', a)
            sz = re.search(r'<hp:sz width="(\d+)"([^>]*?)height="(\d+)"', b)
            return (bu.group(1) if bu else None, int(bl.group(1)) if bl else None, sz)
        sig = 0
        for x in texts.values():
            for m in eqre.finditer(x):
                bu, bl, sz = parts(m.group(1), m.group(2))
                if bu == "900" and sz and bl is not None and (int(sz.group(3)), bl) in _EQ_SIG:
                    sig += 1
        if sig < 5:
            zin.close(); return 0
        total = [0]
        def rep(m):
            a, b = m.group(1), m.group(2)
            bu, bl, sz = parts(a, b)
            if bu != "900" or not sz:
                return m.group(0)
            w, h = int(sz.group(1)), int(sz.group(3))
            sc = re.search(r'<hp:script>(.*?)</hp:script>', b, re.S)
            scr = sc.group(1).replace("&apos;", "'") if sc else ""
            nprime = scr.count("'") + len(re.findall(r'\bprime\b', scr)) + scr.count("\u2032")
            nw, nh, nbl = w + 150 * nprime, h, bl
            if bl is not None and (h, bl) in _EQ_SIG:
                nh, nbl = _EQ_SIG[(h, bl)]
            if (nw, nh, nbl) == (w, h, bl):
                return m.group(0)
            total[0] += 1
            b2 = b[:sz.start()] + f'<hp:sz width="{nw}"{sz.group(2)}height="{nh}"' + b[sz.end():]
            a2 = re.sub(r'baseLine="\d+"', f'baseLine="{nbl}"', a) if nbl != bl else a
            return f'<hp:equation{a2}>{b2}</hp:equation>'
        patched = {}
        for n, x in texts.items():
            y = eqre.sub(rep, x)
            if y != x:
                patched[n] = y.encode("utf-8")
        if not patched:
            zin.close(); return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return total[0]
    except Exception as _e:
        _err(f"eqsize {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_foreign_lineseg(dst):
    """C120: 한컴이 아닌 생성기가 만든 HWP 의 줄 배치 저장값(lineseg)은 한컴 조판과 다르다. 한컴은 HWP 를 열 때 줄 배치를
    다시 계산하지만 HWPX 를 열 때는 저장값을 그대로 쓴다(ccd56fa8bfe9: 저장값 6,952줄 대 한컴 재계산 7,786줄, 한컴 쪽 176 대 197;
    저장값을 지운 판 197 — 시험26). 저장값을 모든 문서에서 지우면 한컴 쪽 수가 원본과 달라지는 문서가 생긴다(시험27).
    표지 두 가지가 모두 있을 때만 지운다: ① 글꼴 이름이 한글 이름 대신 영문 별칭(Batang·Gulim·Dotum·Gungsuh 계열)으로 저장됨
    ② 이어지는 줄에 한컴 줄 나눔 표지가 거의 없음. 시험27(한글 2024, 저장소 2,286건 전체를 저장값 없이 연 판): 전체에 적용하면
    원본과 쪽 수가 같아지는 문서 1·달라지는 문서 23 → 기각. 두 표지가 모두 있는 문서 8건은 저장값 없이도 모두 원본과 같고
    그중 ccd56fa8bfe9 는 176→197(원본과 같음). 지운 문단 수를 돌려준다."""
    import re, zipfile, os
    try:
        zin = zipfile.ZipFile(dst)
        hd = zin.read("Contents/header.xml").decode("utf-8", "ignore")
        if not re.search(r'<hh:font id="\d+" face="(?:Batang|Gulim|Dotum|Gungsuh)(?:Che)?"', hd):
            zin.close(); return 0
        # 둘째 표지: 한컴이 직접 계산한 줄 배치는 이어지는 줄(textpos>0)에 줄 나눔 표지(flags 비트 20)를 남긴다.
        # 이어지는 줄 가운데 이 표지가 5% 미만이면 저장값을 한컴이 계산하지 않은 것으로 본다(ccd56fa8bfe9 0.2%, 50094a3db2b2 63%).
        cont = mark = 0
        for n in zin.namelist():
            if re.fullmatch(r"Contents/section\d+\.xml", n):
                for tp, fl in re.findall(r'<hp:lineseg textpos="(\d+)"[^>]*flags="(\d+)"', zin.read(n).decode("utf-8", "ignore")):
                    if int(tp) > 0:
                        cont += 1; mark += (int(fl) >> 20) & 1
        if cont < 10 or mark >= 0.05 * cont:
            zin.close(); return 0
        patched = {}; total = 0
        for n in zin.namelist():
            if not re.fullmatch(r"Contents/section\d+\.xml", n):
                continue
            x = zin.read(n).decode("utf-8")
            y, k = re.subn(r"<hp:linesegarray>.*?</hp:linesegarray>", "", x, flags=re.S)
            if k:
                patched[n] = y.encode("utf-8"); total += k
        if not patched:
            zin.close(); return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return total
    except Exception as _e:
        _err(f"foreignlineseg {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_shadow_margin(dst):
    """C119: 그림자(평행 그림자)가 있는 그리기 개체는 HWP 의 바깥 여백에 그림자 몫이 들어 있다(87bb1bcb00a8·a62026b57b3f:
    원본 여백 0,600,0,600). 한컴 저장본은 이 개체의 바깥 여백을 0 으로 쓰고, 엔진처럼 600 을 그대로 두면 한컴에서 1쪽이 늘어난다
    (시험22: 0 으로 바꾸면 5쪽·6쪽 원본과 같아짐). 저장소 2,286건 중 해당 개체는 이 4개뿐이며 한컴 저장본 모두 0.
    그림자 종류가 NONE 이 아닌 그리기 개체(rect·ellipse·polygon·arc·curve)의 바깥 여백을 0 으로 쓴다. 바꾼 수를 돌려준다."""
    import re, zipfile, os
    pat = re.compile(r'<hp:(rect|ellipse|polygon|arc|curve)\b(?:(?!<hp:(?:rect|ellipse|polygon|arc|curve)\b).)*?</hp:\1>', re.S)
    try:
        zin = zipfile.ZipFile(dst); patched = {}; total = [0]
        def rep(m):
            t = m.group(0)
            sh = re.search(r'<hp:shadow type="(\w+)"', t)
            if not sh or sh.group(1) == "NONE":
                return t
            t2 = re.sub(r'<hp:outMargin left="\d+" right="\d+" top="\d+" bottom="\d+"/>', '<hp:outMargin left="0" right="0" top="0" bottom="0"/>', t)
            if t2 != t:
                total[0] += 1
            return t2
        for n in zin.namelist():
            if not re.fullmatch(r"Contents/section\d+\.xml", n):
                continue
            x = zin.read(n).decode("utf-8")
            if "<hp:shadow" not in x:
                continue
            y = pat.sub(rep, x)
            if y != x:
                patched[n] = y.encode("utf-8")
        if not patched:
            return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return total[0]
    except Exception as _e:
        _err(f"shadowmargin {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_revision_sign_field(dst):
    """C90: 엔진은 command 가 $RevisionSign 인 필드(교정부호 표시)를 type=CROSSREF(상호참조)로 저장한다. 한컴 한글 13(0,0,3901)이 같은 원본을
    저장한 HWPX 는 같은 필드를 type=PROOFREADING_MARKS_SIGN 으로 쓴다(한컴 대조 2026-11-10, 84d297375c48). command 가 $RevisionSign 인
    fieldBegin 의 type 만 바꾼다. 바꾼 개수를 돌려준다."""
    import re, zipfile
    # C104: 한컴 열기 시험(한글 2024, 2026-11-10, d456f515e66bb3e9)에서 한컴이 저장한 HWPX 로 $RevisionClipping → PROOFREADING_MARKS_CLIPPING 확인.
    pat = re.compile(r'(<hp:fieldBegin\b[^>]*?\btype=")CROSSREF("[^>]*>(?:(?!</hp:fieldBegin>).)*?\$Revision(Sign|Clipping))', re.S)
    _map = {"Sign": "PROOFREADING_MARKS_SIGN", "Clipping": "PROOFREADING_MARKS_CLIPPING"}
    try:
        zin = zipfile.ZipFile(dst)
        patched = {}; total = 0
        for zi in zin.infolist():
            if zi.filename.startswith("Contents/section") and zi.filename.endswith(".xml"):
                x = zin.read(zi.filename).decode("utf-8")
                y, k = pat.subn(lambda m: m.group(1) + _map[m.group(3)] + m.group(2), x)
                if k:
                    patched[zi.filename] = y.encode("utf-8"); total += k
        if not total:
            return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        import os
        os.replace(tmp, dst)
        return total
    except Exception as _e:
        _err(f"{type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_last_page_number_pos(src, dst):
    """C88: HWP 한 문단에 쪽번호 위치(pgnp) 컨트롤이 여러 개이면 화면에는 마지막 것이 적용된다(rhwp 조판 규칙: 뒤의 위치가 앞의 위치를
    덮는다). 엔진의 HWPX 저장은 문단당 하나로 접으면서 첫 번째를 남겨, 쪽번호가 사라지거나 없던 쪽번호가 생긴다(실수집 12문서).
    원본 BodyText 에서 「pgnp 가 있는 문단」 순서와 변환본 section 의 pageNum 개수가 정확히 같을 때만, 그 문단의 pageNum 을
    마지막 pgnp 값으로 바꾼다. 개수가 다르면 건드리지 않는다. 바꾼 곳 수를 돌려준다."""
    import re, struct, zipfile, zlib
    try:
        with open(src, "rb") as f:
            if f.read(8) != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                return 0
        import olefile
        ole = olefile.OleFileIO(src)
    except Exception as _e:
        _err(f"{type(_e).__name__}: {str(_e)[:80]}")
        return 0
    fixes = {}   # section index -> [(문단순서 번호, 마지막 pgnp 값)] , 문단 순서 목록은 별도
    per_section = {}
    try:
        fh = ole.openstream("FileHeader").read()
        flags = struct.unpack_from("<I", fh, 36)[0]
        if flags & 0x4 or flags & 0x2:
            return 0   # 배포용·암호 문서는 건드리지 않는다
        comp = bool(flags & 1)
        si = 0
        while ole.exists(f"BodyText/Section{si}"):
            d = ole.openstream(f"BodyText/Section{si}").read()
            if comp:
                d = zlib.decompress(d, -15)
            groups = {}         # 문단 번호 -> [(attr, dash)...]
            seq = []            # 변환본에 pageNum 이 나오는 순서(문단마다 첫 pgnp 자리)
            at_level = {}       # PARA_HEADER 레벨 -> 현재 문단 번호
            npara = 0
            p = 0
            while p + 4 <= len(d):
                h = struct.unpack_from("<I", d, p)[0]; t = h & 0x3FF; lv = (h >> 10) & 0x3FF; sz = h >> 20; p += 4
                if sz == 0xFFF:
                    sz = struct.unpack_from("<I", d, p)[0]; p += 4
                if t == 66:   # PARA_HEADER
                    npara += 1
                    at_level[lv] = npara
                    for k in [k for k in at_level if k > lv]:
                        del at_level[k]
                elif t == 71 and sz >= 16 and d[p:p + 4] == b"pgnp"[::-1]:
                    pid = at_level.get(lv - 1)
                    if pid is None:
                        return 0
                    if pid not in groups:
                        groups[pid] = []
                        seq.append(pid)
                    groups[pid].append((struct.unpack_from("<I", d, p + 4)[0], struct.unpack_from("<H", d, p + 14)[0]))
                p += sz
            paras = [groups[k] for k in seq]
            per_section[si] = paras
            si += 1
    except Exception as _e:
        _err(f"{type(_e).__name__}: {str(_e)[:80]}")
        return 0
    finally:
        ole.close()
    return _apply_pgnp_fix(dst, per_section)


def _apply_pgnp_fix(dst, per_section):
    import re, zipfile
    POS = ["NONE", "TOP_LEFT", "TOP_CENTER", "TOP_RIGHT", "BOTTOM_LEFT", "BOTTOM_CENTER", "BOTTOM_RIGHT", "OUTSIDE_TOP", "OUTSIDE_BOTTOM", "INSIDE_TOP", "INSIDE_BOTTOM"]
    FMT = {1: "CIRCLED_DIGIT", 2: "ROMAN_CAPITAL", 3: "ROMAN_SMALL", 4: "LATIN_CAPITAL", 5: "LATIN_SMALL", 6: "CIRCLED_LATIN_CAPITAL",
           7: "CIRCLED_LATIN_SMALL", 8: "HANGUL_SYLLABLE", 9: "CIRCLED_HANGUL_SYLLABLE", 10: "HANGUL_JAMO", 11: "CIRCLED_HANGUL_JAMO",
           12: "HANGUL_PHONETIC", 13: "IDEOGRAPH", 14: "CIRCLED_IDEOGRAPH", 15: "DECAGON_CIRCLE", 16: "DECAGON_CIRCLE_HANJA", 0x80: "SYMBOL", 0x81: "USER_CHAR"}
    if not any(len(l) > 1 and l[0] != l[-1] for lst in per_section.values() for l in lst):
        return 0
    rx = re.compile(r'<hp:ctrl><hp:pageNum pos="[^"]*" formatType="[^"]*" sideChar="[^"]*"/></hp:ctrl>')
    try:
        zin = zipfile.ZipFile(dst)
    except Exception as _e:
        _err(f"{type(_e).__name__}: {str(_e)[:80]}")
        return 0
    patched = {}
    total = 0
    for si, plist in per_section.items():
        name = f"Contents/section{si}.xml"
        if name not in zin.namelist():
            if plist:
                zin.close(); return 0
            continue
        xml = zin.read(name).decode("utf-8")
        found = list(rx.finditer(xml))
        if len(found) != len(plist):
            continue   # 개수가 다르면 이 구역은 건드리지 않는다
        out = []; last = 0; n = 0
        for m, lst in zip(found, plist):
            if len(lst) > 1 and lst[0] != lst[-1]:
                attr, dash = lst[-1]
                pos = POS[(attr >> 8) & 0xF] if ((attr >> 8) & 0xF) < len(POS) else "BOTTOM_CENTER"
                fmt = FMT.get(attr & 0xFF, "DIGIT")
                ch = chr(dash) if dash else ""
                side = "" if (not ch or ch.isspace()) else ch.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
                out.append(xml[last:m.start()]); out.append(f'<hp:ctrl><hp:pageNum pos="{pos}" formatType="{fmt}" sideChar="{side}"/></hp:ctrl>')
                last = m.end(); n += 1
        if n:
            out.append(xml[last:]); patched[name] = "".join(out).encode("utf-8"); total += n
    if not patched:
        zin.close()
        return 0
    tmp = dst + ".fix2"
    try:
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename, None) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
    except Exception:
        try:
            zin.close()
        except Exception:
            pass
        _rm(tmp)
        return 0
    return total




def _strip_linesegarray(dst):
    """C98(선택): 변환본의 줄 배치 캐시(hp:linesegarray)를 모두 지워 한글이 열 때 줄을 다시 나누게 한다. 환경변수 HWPAI_LINESEG=strip 일 때만 한다(기본 keep).
    근거: 엔진이 쓴 캐시가 낡은 문단이 있으면(독립 검증기 3/446 문서) 한글이 그 캐시를 그대로 써 글이 겹쳐 보일 수 있고, rhwp 렌더로 쪽 수를 세면
    쪽 수 불일치 13건 중 4건은 정확히 맞고 2건은 가까워졌지만 1건(34929d45c3b0)은 216→235 로 나빠졌고, 438건 전체로는 한컴 쪽 수 일치가
    425 → 329 로 떨어졌다(rhwp 렌더 기준). 그래서 기본은 keep. 한글이 실제로 어느 쪽을 더 맞게 보여 주는지는 한컴 열기 시험의 「변형_줄배치제거」 세트로 가린다."""
    import re, zipfile
    if os.environ.get("HWPAI_LINESEG", "keep").lower() != "strip":
        return 0
    try:
        zin = zipfile.ZipFile(dst)
        names = [i.filename for i in zin.infolist()]
        pat = re.compile(rb"<hp:linesegarray>.*?</hp:linesegarray>", re.S)
        newd, n = {}, 0
        for nm in names:
            if re.fullmatch(r"Contents/section\d+\.xml", nm):
                d = zin.read(nm)
                d2, k = pat.subn(b"", d)
                if k:
                    newd[nm] = d2
                    n += k
        if not n:
            zin.close()
            return 0
        tmp = dst + ".ls"
        with zipfile.ZipFile(tmp, "w") as zo:
            for i in zin.infolist():
                zi = zipfile.ZipInfo(i.filename, i.date_time)
                zi.external_attr = i.external_attr
                zi.compress_type = i.compress_type
                zo.writestr(zi, newd.get(i.filename, zin.read(i.filename)))
        zin.close()
        os.replace(tmp, dst)
        return n
    except Exception as _e:
        _err(f"lineseg {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_borderfill_zero(dst):
    """C99: HWP5 의 테두리·배경 번호 0 은 「없음」인데 HWPX 의 refList 는 1 부터 시작해 0 번 항목이 없다. 엔진이 그 0 을 그대로 써서
    표·쪽 테두리가 header 에 없는 번호를 가리켰다(정적 구조 검사: 446개 중 55개, 한컴 저장본은 0개). 모든 선이 NONE 이고 채움이 없는 항목을
    끝에 하나 덧붙이고 0 인 참조를 그 번호로 바꾼다. 해당 없으면 건드리지 않는다. 바꾼 참조 수를 돌려준다."""
    import re
    import zipfile
    try:
        zin = zipfile.ZipFile(dst)
        names = [i.filename for i in zin.infolist()]
        secs = [n for n in names if re.fullmatch(r"Contents/section\d+\.xml", n)]
        data = {n: zin.read(n) for n in secs}
        pat = re.compile(r'(borderFillIDRef=")0(")')
        if not any(pat.search(d.decode("utf8", "ignore")) for d in data.values()):
            zin.close()
            return 0
        hd = zin.read("Contents/header.xml").decode("utf8")
        ids = [int(x) for x in re.findall(r'<hh:borderFill id="(\d+)"', hd)]
        nid = (max(ids) if ids else 0) + 1
        none = ('<hh:borderFill id="%d" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0"><hh:slash type="NONE" Crooked="0" isCounter="0"/>'
                '<hh:backSlash type="NONE" Crooked="0" isCounter="0"/><hh:leftBorder type="NONE" width="0.1 mm" color="#000000"/>'
                '<hh:rightBorder type="NONE" width="0.1 mm" color="#000000"/><hh:topBorder type="NONE" width="0.1 mm" color="#000000"/>'
                '<hh:bottomBorder type="NONE" width="0.1 mm" color="#000000"/></hh:borderFill>') % nid
        m = re.search(r'<hh:borderFills itemCnt="(\d+)">', hd)
        if not m or "</hh:borderFills>" not in hd:
            zin.close()
            return 0
        hd = hd.replace(m.group(0), '<hh:borderFills itemCnt="%d">' % (int(m.group(1)) + 1), 1).replace("</hh:borderFills>", none + "</hh:borderFills>", 1)
        n = 0
        tmp = dst + ".bf0"
        with zipfile.ZipFile(tmp, "w") as zo:
            for i in zin.infolist():
                b = zin.read(i.filename)
                if i.filename == "Contents/header.xml":
                    b = hd.encode("utf8")
                elif i.filename in data:
                    t = b.decode("utf8")
                    t, k = pat.subn(r"\g<1>%d\g<2>" % nid, t)
                    n += k
                    b = t.encode("utf8")
                zi = zipfile.ZipInfo(i.filename, i.date_time)
                zi.external_attr = i.external_attr
                zi.compress_type = i.compress_type
                zo.writestr(zi, b)
        zin.close()
        os.replace(tmp, dst)
        return n
    except Exception as _e:
        _err(f"bf0 {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _align_schema_values(dst):
    """C101: 제3자 OWPML 스키마 검사(python-hwpx)에서 hwpai 에만 나온 값 이탈 중 한컴 저장본으로 정답 값을 확인한 것만 한컴 표기로 맞춘다.
    - hp:cellMargin 의 -1(HWP 의 0xFFFF…「지정 안 함」을 부호 있는 수로 쓴 것) → 4294967295 (한컴 저장본 같은 자리 값, 표본 문서 다수에서 확인)
    - hp:checkBtn@backStyle 의 숫자 1/0 → OPAQUE/TRANSPARENT (한컴 저장본 09596c115082 에서 1 → OPAQUE 10곳 확인; 스키마 열거값)
    - hp:connectLine@isReverseHV="0" → 속성 삭제 (스키마에 없는 속성, 한컴 저장본은 쓰지 않음 — 17e2f9dba979 13곳). 값이 1 이면 건드리지 않는다.
    추측으로 바꾸지 않는다: 한컴 값이 확인되지 않은 이탈(쪽 회전 중심의 원본 쓰레기 값, 바깥 여백 -1 등)은 그대로 둔다. 바꾼 곳 수를 돌려준다."""
    import re
    import zipfile
    subs = [
        (re.compile(r'(<hp:cellMargin\b[^>]*?\b(?:left|right|top|bottom)=")-1(")'), r"\g<1>4294967295\2"),
        (re.compile(r'(<hp:checkBtn\b[^>]*?\bbackStyle=")1(")'), r"\1OPAQUE\2"),
        (re.compile(r'(<hp:checkBtn\b[^>]*?\bbackStyle=")0(")'), r"\1TRANSPARENT\2"),
        (re.compile(r'(<hp:connectLine\b[^>]*?) isReverseHV="0"'), r"\1"),
    ]
    try:
        zin = zipfile.ZipFile(dst)
        out, total = {}, 0
        for zi in zin.infolist():
            if re.fullmatch(r"Contents/section\d+\.xml", zi.filename):
                x = zin.read(zi.filename).decode("utf-8")
                y = x
                for pat, rep in subs:
                    while True:   # 한 요소에 여러 속성이 있을 수 있어 바뀌지 않을 때까지
                        y2, k = pat.subn(rep, y)
                        total += k
                        if not k:
                            break
                        y = y2
                if y != x:
                    out[zi.filename] = y.encode("utf-8")
        if not out:
            zin.close()
            return 0
        tmp = dst + ".sv"
        with zipfile.ZipFile(tmp, "w") as zo:
            for zi in zin.infolist():
                zo.writestr(zi, out.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return total
    except Exception as _e:
        _err(f"sv {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_compose(dst):
    """C102: 글자 겹치기(hp:compose)를 한컴이 같은 원본을 저장한 값과 맞춘다. 근거는 한컴 저장본 대조(438건 중 글자 겹치기가 있는 문서 전부)와 원본 레코드 바이트.
    ① 원본 레코드에 글자만 있고 뒤쪽(테두리·크기·펼침·글자모양 목록)이 없을 때 엔진은 charSz=0·SPREAD·charPrCnt=0(자식 없음, 스키마 위반)을 쓴다.
       한컴은 같은 레코드를 charSz=-4·OVERLAP·charPrCnt=10(모두 4294967295)으로 저장한다(5개 문서 33곳 모두 같음) → 그 값으로 채운다.
    ② 테두리가 없는(CHAR) 겹치기에서 글자가 UTF-16 단위 2개 이상이고 펼침 바이트가 0 이면 한컴은 OVERLAP 으로 쓰는데 엔진은 SPREAD 로 쓴다(4개 문서 15곳).
       글자 1자(a3e94e613a7d)·테두리 있는 도형형은 한컴도 SPREAD 이므로 건드리지 않는다.
    다른 값(원 테두리의 charSz=100 등)은 한컴 값의 규칙이 확인되지 않아 바꾸지 않는다. 바꾼 개수를 돌려준다."""
    import html
    import re
    import zipfile
    pat = re.compile(r'<hp:compose\b([^>]*)>(.*?)</hp:compose>', re.S)

    def fix(m):
        a, body = m.group(1), m.group(2)
        g = lambda k: (re.search(r'\b%s="([^"]*)"' % k, a) or [None, None])[1]
        if g("charPrCnt") == "0" and not body.strip() and g("charSz") == "0" and g("composeType") == "SPREAD":
            a2 = re.sub(r'\bcharSz="0"', 'charSz="-4"', a)
            a2 = re.sub(r'\bcomposeType="SPREAD"', 'composeType="OVERLAP"', a2)
            a2 = re.sub(r'\bcharPrCnt="0"', 'charPrCnt="10"', a2)
            return "<hp:compose%s>%s</hp:compose>" % (a2, '<hp:charPr prIDRef="4294967295"/>' * 10), 1
        if g("circleType") == "CHAR" and g("composeType") == "SPREAD" and len(html.unescape(g("composeText") or "").encode("utf-16-le")) >= 4:   # 원본 레코드의 글자 수는 UTF-16 단위(보조 평면 PUA 1자 = 2)
            return "<hp:compose%s>%s</hp:compose>" % (re.sub(r'\bcomposeType="SPREAD"', 'composeType="OVERLAP"', a), body), 1
        return m.group(0), 0

    try:
        zin = zipfile.ZipFile(dst)
        out, total = {}, 0
        for zi in zin.infolist():
            if re.fullmatch(r"Contents/section\d+\.xml", zi.filename):
                x = zin.read(zi.filename).decode("utf-8")
                if "<hp:compose" not in x:
                    continue
                cnt = [0]

                def rep(m):
                    r, k = fix(m)
                    cnt[0] += k
                    return r
                y = pat.sub(rep, x)
                if cnt[0]:
                    out[zi.filename] = y.encode("utf-8")
                    total += cnt[0]
        if not out:
            zin.close()
            return 0
        tmp = dst + ".cp"
        with zipfile.ZipFile(tmp, "w") as zo:
            for zi in zin.infolist():
                zo.writestr(zi, out.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return total
    except Exception as _e:
        _err(f"compose {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _drop_dangling_manifest(dst):
    """C103: 원본의 OLE 가 데이터(BinData) 없이 저장돼 있으면 엔진이 content.hpf 에 파일 없는 그림 항목(href="", "O", "OL", "OLE")을 만든다
    (정적 구조 검사가 4f01f3a92750 에서 찾음, 이전 판부터 있던 결함). 한컴 저장본은 같은 문서에서 이런 항목을 쓰지 않는다.
    zip 안에 파일이 없고 어떤 본문·header 에서도 참조(binaryItemIDRef)하지 않는 항목만 지운다. 지운 수를 돌려준다."""
    import re
    import zipfile
    try:
        zin = zipfile.ZipFile(dst)
        names = set(zin.namelist())
        hpf = "Contents/content.hpf"
        if hpf not in names:
            zin.close()
            return 0
        x = zin.read(hpf).decode("utf-8")
        refs = set()
        for n in names:
            if n == "Contents/header.xml" or re.fullmatch(r"Contents/(section|masterPage)\d+\.xml", n):
                refs.update(re.findall(r'binaryItemIDRef="([^"]+)"', zin.read(n).decode("utf-8", "ignore")))
        k = [0]

        def rep(m):
            i, h = m.group(1), m.group(2)
            if i in refs or (h and (h in names or "Contents/" + h in names)):
                return m.group(0)
            k[0] += 1
            return ""
        y = re.sub(r'<opf:item\b(?=[^>]*\bmedia-type="application/octet-stream")[^>]*?\bid="([^"]*)"[^>]*?\bhref="([^"]*)"[^>]*/>', rep, x)
        if not k[0]:
            zin.close()
            return 0
        tmp = dst + ".mf"
        with zipfile.ZipFile(tmp, "w") as zo:
            for zi in zin.infolist():
                zo.writestr(zi, y.encode("utf-8") if zi.filename == hpf else zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return k[0]
    except Exception as _e:
        _err(f"mf {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _store_incompressible(dst):
    """C96: 이미 압축된 그림(PNG·JPEG 등)을 deflate 로 다시 압축하면 압축본이 원본보다 커지는 멤버가 생긴다(zip 헤더의 「압축 후 크기 > 원래 크기」).
    제3자 검증기(python-hwpx)가 이를 보안 오류로 분류해 HWPX 열기를 거부했다(독립 검증, 11개 중 8개). 그런 멤버만 저장(STORED) 방식으로 다시 써서 없앤다.
    내용·순서는 그대로이고 해당 없으면 파일을 건드리지 않는다. 바꾼 멤버 수를 돌려준다."""
    import zipfile
    try:
        zin = zipfile.ZipFile(dst)
        bad = {i.filename for i in zin.infolist() if i.compress_type == zipfile.ZIP_DEFLATED and i.compress_size > i.file_size}
        if not bad:
            zin.close()
            return 0
        # 다시 쓸 때 파이썬 zlib 이 다른 멤버를 다시 deflate 하면 그 멤버가 새로 커질 수 있다(실측: image36.png 385→388).
        # 그래서 다시 쓰기 전에 모든 deflate 멤버를 같은 방식으로 압축해 보고 커지는 것도 함께 저장 방식으로 돌린다.
        import zlib
        for i in zin.infolist():
            if i.compress_type == zipfile.ZIP_DEFLATED and i.filename not in bad:
                c = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)
                if len(c.compress(zin.read(i.filename)) + c.flush()) > i.file_size:
                    bad.add(i.filename)
        tmp = dst + ".stored"
        with zipfile.ZipFile(tmp, "w") as zo:
            for i in zin.infolist():
                data = zin.read(i.filename)
                zi = zipfile.ZipInfo(i.filename, i.date_time)
                zi.external_attr = i.external_attr
                zi.compress_type = zipfile.ZIP_STORED if i.filename in bad else i.compress_type
                zo.writestr(zi, data)
        zin.close()
        os.replace(tmp, dst)
        return len(bad)
    except Exception as _e:
        _err(f"stored {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _rewrite_parts(dst, fn, names_re=r"Contents/(section|masterPage)\d+\.xml", extra=None):
    """5차 공통: names_re 에 맞는 XML 파트를 fn(이름, 글) → 새 글 로 고쳐 다시 쓴다. extra={이름: 바이트} 는 새 파일로 더한다."""
    import re, zipfile
    zin = zipfile.ZipFile(dst)
    patched = {}
    for n in zin.namelist():
        if re.fullmatch(names_re, n):
            x = zin.read(n).decode("utf-8")
            y = fn(n, x)
            if y != x:
                patched[n] = y.encode("utf-8")
    extra = extra or {}
    if not patched and not extra:
        zin.close()
        return False
    tmp = dst + ".p5"
    with zipfile.ZipFile(tmp, "w") as zout:
        for zi in zin.infolist():
            zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        for n, b in extra.items():
            zout.writestr(n, b, compress_type=zipfile.ZIP_DEFLATED)
    zin.close()
    os.replace(tmp, dst)
    return True



def _old_format_version(src):
    """원본이 옛 HWP(1.x·2.0·2.1·3.0)이면 '1.x'·'2.0'·'2.1'·'3.0', 아니면 None."""
    try:
        with open(src, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    if not head.startswith(b"HWP Document File V"):
        return None
    v = head[19:23].decode("ascii", "replace")
    if v.startswith("1."):
        return "1.x"
    return v[:3] if v in ("2.00", "2.10", "3.00") else None


def _p_spans(x):
    """문단(<hp:p …>…</hp:p>)의 (시작, 끝) 목록 — 겹친 문단도 짝을 맞춘다."""
    import re
    spans, stack = [], []
    for m in re.finditer(r'<hp:p\b[^>]*>|</hp:p>', x):
        if m.group(0).startswith("</"):
            if stack:
                spans.append((stack.pop(), m.end()))
        else:
            stack.append(m.start())
    return spans


def _drop_own_lineseg(x, start, end):
    """[start,end) 문단 끝의 자기 줄 배치(linesegarray)를 지운다 — 글이 늘어 저장 줄 위치가 맞지 않게 된 문단.
    한글은 줄 배치가 없는 문단을 열 때 다시 계산한다."""
    seg = x[start:end]
    i = seg.rfind("<hp:linesegarray>")
    if i >= 0 and seg.endswith("</hp:linesegarray></hp:p>"):
        return x[:start] + seg[:i] + "</hp:p>" + x[end:]
    return x


_FONT_CAT = []


def _old_font_catalog():
    """old_font_catalog.json 의 {'언어|글꼴': [종류, 안쪽 XML]} — 한글 2024 정답지에서 모은 옛 형식 글꼴 선언."""
    if not _FONT_CAT:
        import json
        import os
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "old_font_catalog.json"), encoding="utf-8") as f:
                _FONT_CAT.append(json.load(f).get("fonts", {}))
        except (OSError, ValueError):
            _FONT_CAT.append({})
    return _FONT_CAT[0]


def _fix_old_equation_sizes(src, dst):
    """C130(끄려면 HWPAI_OLDEQ=0): HWP 2.x·3.0 원본의 수식 크기를 한글 2024 가 다시 잰 값으로 바꾼다.
    한글 2024 는 옛 문서를 열 때 수식을 자기 조판기로 다시 재지만, HWPX 는 저장값을 그대로 쓴다.
    재는 규칙은 eqsize.py(한글 2024 탐침 800여 개로 거꾸로 맞춘 것). 수식 글이 깨져 한글도 다시 재지 못하는 꼴
    (따옴표·중괄호 짝이 안 맞음)은 건드리지 않는다. 바꾼 수식 수를 돌려준다."""
    import re, zipfile, os, html
    ver = _old_format_version(src)
    if ver not in ("2.0", "2.1", "3.0"):
        return 0
    from .eqsize import measure
    try:
        zin = zipfile.ZipFile(dst)
        secs = [n for n in zin.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)]
        eqre = re.compile(r'<hp:equation\b([^>]*)>(.*?)</hp:equation>', re.S)
        total = [0]
        def rep(m):
            a, b = m.group(1), m.group(2)
            bu = re.search(r'baseUnit="(\d+)"', a)
            sz = re.search(r'<hp:sz width="(\d+)"([^>]*?)height="(\d+)"', b)
            sc = re.search(r'<hp:script>(.*?)</hp:script>', b, re.S)
            if not (bu and sz):
                return m.group(0)
            scr = html.unescape(sc.group(1)) if sc else ""
            if scr.count('"') % 2 or scr.count("{") != scr.count("}"):
                return m.group(0)
            try:
                nw, nh = measure(scr, int(bu.group(1)))
            except Exception:
                return m.group(0)
            if (nw, nh) == (int(sz.group(1)), int(sz.group(3))):
                return m.group(0)
            total[0] += 1
            b2 = b[:sz.start()] + f'<hp:sz width="{nw}"{sz.group(2)}height="{nh}"' + b[sz.end():]
            return f'<hp:equation{a}>{b2}</hp:equation>'
        def grow_tables(x, y):
            # 한글은 수식 높이를 다시 재면 그 수식이 든 가장 안쪽 표의 크기(hp:sz 높이)에만 늘어난 만큼을 더하고
            # 칸 높이는 그대로 둔다(정답지 v21_12: 수식 2700→2988, 안쪽 표 26884→27172, 바깥 표·칸은 그대로).
            # 줄마다 가장 많이 늘어난 수식 높이를 더한다. x = 바꾸기 전, y = 바꾼 뒤 본문.
            ev = []
            for m0, m1 in zip(eqre.finditer(x), eqre.finditer(y)):
                h0 = re.search(r'<hp:sz width="\d+"[^>]*?height="(\d+)"', m0.group(2))
                h1 = re.search(r'<hp:sz width="\d+"[^>]*?height="(\d+)"', m1.group(2))
                if h0 and h1 and int(h1.group(1)) > int(h0.group(1)):
                    ev.append((m1.start(), int(h1.group(1)) - int(h0.group(1))))
            if not ev:
                return y
            spans, st = [], []
            for t in re.finditer(r'<hp:tbl\b|</hp:tbl>|<hp:tr\b', y):
                if t.group(0) == '<hp:tbl':
                    st.append([t.start(), -1])
                elif t.group(0) == '<hp:tr':
                    if st: st[-1][1] += 1
                elif st:
                    a0, _ = st.pop(); spans.append((a0, t.end()))
            rows = {}
            for pos, dh in ev:
                inner = [sp for sp in spans if sp[0] < pos < sp[1]]
                if not inner:
                    continue
                t0, t1 = max(inner)
                row = sum(1 for _ in re.finditer(r'<hp:tr\b', y[t0:pos])) - sum(
                    sum(1 for _ in re.finditer(r'<hp:tr\b', y[a:b_])) for a, b_ in spans if t0 < a and b_ < pos)
                rows[(t0, row)] = max(rows.get((t0, row), 0), dh)
            add = {}
            for (t0, _), dh in rows.items():
                add[t0] = add.get(t0, 0) + dh
            for t0 in sorted(add, reverse=True):
                m = re.compile(r'(<hp:sz width="\d+"[^>]*?height=")(\d+)(")').search(y, t0)
                if m:
                    y = y[:m.start(2)] + str(int(m.group(2)) + add[t0]) + y[m.end(2):]
            return y
        patched = {}
        for n in secs:
            x = zin.read(n).decode("utf-8")
            y = eqre.sub(rep, x)
            if y != x:
                if os.environ.get("HWPAI_OLDEQTBL", "1") == "1":
                    y = grow_tables(x, y)
                patched[n] = y.encode("utf-8")
        if not patched:
            zin.close(); return 0
        tmp = dst + ".tmp"
        with zipfile.ZipFile(tmp, "w") as zout:
            for zi in zin.infolist():
                zout.writestr(zi, patched.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return total[0]
    except Exception as _e:
        _err(f"oldeq {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_old_format(src, dst):
    """옛 형식(1.x·2.0·2.1·3.0) 변환본을 한글 2024 가 같은 원본을 열어 저장한 HWPX 와 같은 꼴로 맞춘다.
    근거: 한글 2024 자동 저장 정답지(옛 실물 39건 + 탐침 문서 4건, 2026-11-28).
      · 개체 공통: flowWithText=1, 글자처럼 취급이면 affectLSpacing = 2.x 에서 1 · 3.0 에서 0,
        어울림(SQUARE)인 표·그림은 textFlow=LARGEST_ONLY, numberingType 표=TABLE·그림·그리기=PICTURE·수식=EQUATION
        (연결이 걸린 상자는 TABLE), 그림·그리기의 rotateimage=1, 표 repeatHeader=1, 글자처럼 취급하지 않는 표 noAdjust=0,
        그리기 개체에 그림자 없음 요소, 타원의 호 속성(arcType=NORMAL 등).
      · 날짜 코드: DATE 필드(Prop 8, Command, DateNation KOR, DateFormat) + 오늘 날짜 글 + 필드 끝.
      · 메일 머지: MAILMERGE 필드(Fiexde·Prop·Command·FieldType USER_DEFINE·FieldValue) + {{이름}} 글 + 필드 끝.
    고친 곳 수를 돌려준다. 옛 형식이 아니면 0."""
    import re
    ver = _old_format_version(src)
    if not ver:
        return 0
    from .hwp3 import date_format_hangul, date_text
    v2 = ver.startswith("2")
    k = [0]
    seq = [0]
    objs = r"tbl|pic|rect|ellipse|polygon|equation|line|arc|curve|container|connectLine|textart|ole"

    def setattr_(tag, name, val):
        if re.search(r'\b%s="' % name, tag):
            new = re.sub(r'\b%s="[^"]*"' % name, f'{name}="{val}"', tag, count=1)
        else:
            new = tag[:-1] + f' {name}="{val}">' if not tag.endswith("/>") else tag[:-2] + f' {name}="{val}"/>'
        if new != tag:
            k[0] += 1
        return new

    def fix_obj_open(m):
        tag, name = m.group(0), m.group(1)
        if name == "tbl":
            tag = setattr_(tag, "numberingType", "TABLE")
            tag = setattr_(tag, "repeatHeader", "1")
        elif name == "equation":
            tag = setattr_(tag, "numberingType", "EQUATION")
        elif name in ("pic", "ellipse") or (name == "rect" and 'href=""' in tag):
            tag = setattr_(tag, "numberingType", "PICTURE")
        elif name == "rect":
            tag = setattr_(tag, "numberingType", "TABLE")
        # 어울림(SQUARE)이면 개체 종류와 관계없이 LARGEST_ONLY — 한글 2024 정답지 표·그림 32/32(C122).
        # 종전엔 표·그림만 바꿔 어울림 그리기 상자가 BOTH_SIDES 로 남았다(글 흐름이 양쪽으로 갈라져 줄·쪽 나눔이 달라짐).
        if 'textWrap="SQUARE"' in tag and name != "container":
            tag = setattr_(tag, "textFlow", "LARGEST_ONLY")
        if name == "ellipse":
            for a, v in (("intervalDirty", "0"), ("hasArcPr", "0"), ("arcType", "NORMAL")):
                if f' {a}="' not in tag:
                    tag = setattr_(tag, a, v)
        return tag

    def fix_pos(m):
        tag = m.group(0)
        tag = setattr_(tag, "flowWithText", "1")
        tac = 'treatAsChar="1"' in tag
        tag = setattr_(tag, "affectLSpacing", "1" if (tac and v2) else "0")
        return tag

    def fix_section(n, x):
        # 1) 개체 머리
        x = re.sub(r'<hp:(%s)\b[^>]*>' % objs, fix_obj_open, x)
        x = re.sub(r'<hp:pos\b[^>]*/>', fix_pos, x)
        x = re.sub(r'(<hp:rotationInfo\b[^>]*?)rotateimage="0"', lambda m: (k.__setitem__(0, k[0] + 1), m.group(1) + 'rotateimage="1"')[1], x)
        # 표: 글자처럼 취급하지 않는 표는 noAdjust=0 (정답지 21건 — 글자처럼 취급하는 표의 1/0 조건은 미확인이라 두지 않음)
        def tbl_noadj(m):
            seg = m.group(0)
            if 'treatAsChar="0"' in seg and 'noAdjust="1"' in seg[:seg.find(">")]:
                k[0] += 1
                return seg.replace('noAdjust="1"', 'noAdjust="0"', 1)
            return seg
        x = re.sub(r'<hp:tbl\b[^>]*>(?:(?!<hp:tbl\b).)*?<hp:pos\b[^>]*/>', tbl_noadj, x, flags=re.S)
        # 그리기 개체(사각형·타원·다각형)에 그림자 없음 요소: lineShape(·fillBrush) 바로 뒤
        def add_shadow(m):
            head = m.group(0)
            if "<hp:shadow " in head:
                return head
            k[0] += 1
            return head + '<hp:shadow type="NONE" color="#B2B2B2" offsetX="0" offsetY="0" alpha="0"/>'
        x = re.sub(r'(?<=</hp:renderingInfo>)<hp:lineShape\b[^>]*/>(?:<hc:fillBrush>.*?</hc:fillBrush>)?(?=<hp:drawText|<hc:pt|<hc:center|<hp:sz)',
                   add_shadow, x, flags=re.S)
        # 그림 테두리 굵기: 한글 2024 는 옛 문서 그림의 테두리 선을 굵기 1 로 적는다(정답지 그림 72개 전부)
        def pic_line(m):
            seg = m.group(0)
            if 'width="12" style="SOLID"' in seg:
                k[0] += 1
                return seg.replace('width="12" style="SOLID"', 'width="1" style="SOLID"', 1)
            return seg
        x = re.sub(r'<hp:pic\b(?:(?!<hp:pic\b|</hp:pic>).)*?<hp:lineShape\b[^>]*/>', pic_line, x, flags=re.S)
        # 사각형·타원(3.0 그리기 개체): 선 끝 FLAT, 화살표 머리·꼬리 채움 1 (정답지 13개 전부)
        def draw_line(m):
            seg = m.group(0)
            new = re.sub(r'endCap="\w+"', 'endCap="FLAT"', seg, count=1)
            new = re.sub(r'headfill="\d"', 'headfill="1"', new, count=1)
            new = re.sub(r'tailfill="\d"', 'tailfill="1"', new, count=1)
            if new != seg:
                k[0] += 1
            return new
        x = re.sub(r'(?<=</hp:renderingInfo>)<hp:lineShape\b[^>]*/>(?=(?:<hc:fillBrush>.*?</hc:fillBrush>)?(?:<hp:shadow\b[^>]*/>)?(?:<hp:drawText\b|<hc:pt0\b|<hc:center\b))',
                   draw_line, x, flags=re.S)
        # 캡션: 한글 2024 는 width=8504(기본 캡션 폭), lastWidth=개체 폭을 적는다(정답지 캡션 20개 전부)
        def cap(m):
            head, w, attrs = m.group(1), m.group(2), m.group(3)
            a2 = re.sub(r'\bwidth="0"', 'width="8504"', attrs, count=1)
            a2 = re.sub(r'\blastWidth="0"', f'lastWidth="{w}"', a2, count=1)
            if a2 != attrs:
                k[0] += 1
            return f'{head}<hp:caption {a2}>'
        x = re.sub(r'(<hp:sz width="(\d+)"[^>]*/><hp:pos\b[^>]*/><hp:outMargin\b[^>]*/>(?:<hp:inMargin\b[^>]*/>)?)<hp:caption ([^>]*)>', cap, x)
        # 2) 필드
        out = []
        last = 0
        for m in re.finditer(r'<hp:ctrl><hp:fieldBegin\b([^>]*)>(.*?)</hp:fieldBegin></hp:ctrl>', x, re.S):
            a, body = m.group(1), m.group(2)
            ty = re.search(r'\btype="(\w+)"', a)
            cmd = re.search(r'<hp:stringParam name="Command">(.*?)</hp:stringParam>', body, re.S)
            if not ty or not cmd or ty.group(1) not in ("DATE", "MAILMERGE") or 'name="FieldType"' in body or 'name="DateFormat"' in body:
                continue
            import html as _h
            c = _h.unescape(cmd.group(1))
            seq[0] += 1
            fid = 1258700000 + seq[0]
            a2 = re.sub(r'\bid="\d+"', f'id="{fid}"', a)
            if ty.group(1) == "DATE":
                fmt = c[1:] if c.startswith(":") else c
                params = ('<hp:parameters cnt="4" name=""><hp:integerParam name="Prop">8</hp:integerParam>'
                          f'<hp:stringParam name="Command">{_h.escape(c, quote=False)}</hp:stringParam>'
                          '<hp:stringParam name="DateNation">KOR</hp:stringParam>'
                          f'<hp:stringParam name="DateFormat">{_h.escape(date_format_hangul(fmt), quote=False)}</hp:stringParam></hp:parameters>')
                text = date_text(fmt)
            else:
                e = _h.escape(c, quote=False)
                params = ('<hp:parameters cnt="5" name=""><hp:booleanParam name="Fiexde">1</hp:booleanParam>'
                          '<hp:integerParam name="Prop">8</hp:integerParam>'
                          f'<hp:stringParam name="Command">{e}</hp:stringParam>'
                          '<hp:stringParam name="FieldType">USER_DEFINE</hp:stringParam>'
                          f'<hp:stringParam name="FieldValue">{e}</hp:stringParam></hp:parameters>')
                text = "{{" + c + "}}"
            new = (f'<hp:ctrl><hp:fieldBegin{a2}>{params}</hp:fieldBegin></hp:ctrl>'
                   f'<hp:t>{_h.escape(text, quote=False)}</hp:t><hp:ctrl><hp:fieldEnd beginIDRef="{fid}"/></hp:ctrl>')
            out.append((m.start(), m.end(), new))
        if out:
            pieces, pos = [], 0
            for st, en, new in out:
                pieces.append(x[pos:st]); pieces.append(new); pos = en
            pieces.append(x[pos:])
            x = "".join(pieces)
            k[0] += len(out)
            # 글이 늘어난 문단의 줄 배치를 지운다(안쪽 문단부터)
            for st, en in sorted(_p_spans(x), key=lambda t: t[0], reverse=True):
                seg = x[st:en]
                own = seg
                if 'beginIDRef="12587' in own and 'fieldBegin id="12587' in own:
                    inner = [(a, b) for a, b in _p_spans(seg) if a > 0]
                    if not any('beginIDRef="12587' in seg[a:b] for a, b in inner):
                        x = _drop_own_lineseg(x, st, en)
        # 1.x 원본에는 줄 배치(줄 나눔 위치)가 저장돼 있지 않다. 엔진이 지어낸 줄 배치를 실으면 한글이
        # 그대로 믿어 쪽 수가 늘어난다(정답지 9건: 3→4, 54→61 …). 줄 배치를 빼면 한글이 다시 계산해
        # 9건 모두 원본을 연 쪽 수와 같다(2026-11-28 한글 2024 자동 저장 j03·j04 대조).
        if ver == "1.x":
            n0 = x.count("<hp:linesegarray>")
            x = re.sub(r'<hp:linesegarray>.*?</hp:linesegarray>', '', x, flags=re.S)
            k[0] += n0
        return x

    # 표 자체의 테두리: 한글 2024 는 옛 문서의 모든 표에 실선 0.12mm 네 변 + 대각선 정의(0.1mm) 테두리를 건다
    _TBL_BF = ('threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">'
               '<hh:slash type="NONE" Crooked="0" isCounter="0"/><hh:backSlash type="NONE" Crooked="0" isCounter="0"/>'
               '<hh:leftBorder type="SOLID" width="0.12 mm" color="#000000"/><hh:rightBorder type="SOLID" width="0.12 mm" color="#000000"/>'
               '<hh:topBorder type="SOLID" width="0.12 mm" color="#000000"/><hh:bottomBorder type="SOLID" width="0.12 mm" color="#000000"/>'
               '<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/></hh:borderFill>')
    bf_id = [None]

    def fix_fonts(x):
        # 글꼴 선언: 한글 2024 는 자기 글꼴(HFT) 목록에 있는 이름은 type=HFT + typeInfo(글꼴 계열)로,
        # 없는 이름은 TTF + 대체 글꼴(substFont)로 적는다. 대체 글꼴이 빠지면 한글이 다른 글꼴로 바꿔 그려
        # 글자 폭이 달라지고 줄이 더 나뉜다(v21_05 표 머리칸 1줄→2줄, 쪽 6→7). 정답지 39건에서 모은 표로만 고친다.
        import html as _h
        cat = _old_font_catalog()
        if not cat:
            return x

        def one_face(fm):
            lang = fm.group(1)

            def one(m):
                ent = cat.get(f"{lang}|{_h.unescape(m.group(2))}")
                if not ent:
                    return m.group(0)
                typ, inner = ent
                new = f'<hh:font id="{m.group(1)}" face="{m.group(2)}" type="{typ}" isEmbedded="0"' + (f'>{inner}</hh:font>' if inner else '/>')
                if new != m.group(0):
                    k[0] += 1
                return new
            return re.sub(r'<hh:font id="(\d+)" face="([^"]*)" type="\w+" isEmbedded="0"(?:/>|>.*?</hh:font>)', one, fm.group(0), flags=re.S)
        return re.sub(r'<hh:fontface lang="(\w+)".*?</hh:fontface>', one_face, x, flags=re.S)

    def fix_header(x):
        x = fix_fonts(x)
        ids = [int(i) for i in re.findall(r'<hh:borderFill id="(\d+)"', x)]
        for m in re.finditer(r'<hh:borderFill id="(\d+)" (.*?</hh:borderFill>)', x, re.S):
            if m.group(2) == _TBL_BF:
                bf_id[0] = m.group(1)
                return x
        nid = (max(ids) + 1) if ids else 1
        bf_id[0] = str(nid)
        x = x.replace("</hh:borderFills>", f'<hh:borderFill id="{nid}" {_TBL_BF}</hh:borderFills>', 1)
        x = re.sub(r'<hh:borderFills itemCnt="(\d+)">', lambda m: f'<hh:borderFills itemCnt="{int(m.group(1)) + 1}">', x, count=1)
        return x

    def fix_part(n, x):
        if n.endswith("header.xml"):
            return fix_header(x)
        x = fix_section(n, x)
        if bf_id[0] and "<hp:tbl " in x:
            def tb(m):
                t = m.group(0)
                if f'borderFillIDRef="{bf_id[0]}"' not in t:
                    k[0] += 1
                    return re.sub(r'borderFillIDRef="\d+"', f'borderFillIDRef="{bf_id[0]}"', t, count=1)
                return t
            x = re.sub(r'<hp:tbl\b[^>]*>', tb, x)
        return x

    try:
        import zipfile
        with zipfile.ZipFile(dst) as z:
            if "Contents/header.xml" in z.namelist() and "<hp:tbl " in "".join(
                    z.read(nm).decode("utf-8", "replace") for nm in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", nm)):
                bf_id[0] = None
            else:
                bf_id[0] = False
        if bf_id[0] is False:
            bf_id[0] = None
            _rewrite_parts(dst, lambda n, x: fix_fonts(x), names_re=r"Contents/header\.xml")
            _rewrite_parts(dst, fix_part)
        else:
            _rewrite_parts(dst, lambda n, x: fix_header(x), names_re=r"Contents/header\.xml")
            _rewrite_parts(dst, fix_part)
        return k[0]
    except Exception as _e:
        _err(f"oldfmt {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_cur_size_zero(dst):
    """C122(5차, 끄려면 HWPAI_CURSZ=0): 한글 2024 는 개체 현재 크기(hp:curSz)에서 「원래 크기(hp:orgSz)와 같은 차원」을 0 으로 적는다
    (보류·새·대량 실패 표본 6,546개 개체에서 예외 0). HWPX 에서 0 은 「원래 크기와 같음」이다(엔진 HWPX 판독기도 0 을 orgSz 로 채움).
    엔진은 같은 값을 숫자로 적는다. (묶음 안 선의 0,0 표기는 문서마다 달라 규칙으로 넣지 않았다 — 79ade87f7e18·e9bc5e78b412 는 0,0,
    de4d89bd8803·fc71c2a0ebce 는 원본 값. 앞의 두 문서는 한글이 묶음 크기까지 다시 계산했다.)
    뜻은 같고 표기만 한글과 맞춘다. 고친 개체 수를 돌려준다."""
    import re
    pat = re.compile(r'(<hp:(\w+)\b([^>]*)>(?:<hp:offset [^>]*/>)?<hp:orgSz width="(\d+)" height="(\d+)"/>)<hp:curSz width="(\d+)" height="(\d+)"/>')
    k = [0]

    def rep(m):
        tag, attrs = m.group(2), m.group(3)
        ow, oh, cw, ch = (int(m.group(i)) for i in (4, 5, 6, 7))
        nw, nh = (0 if cw == ow and cw else cw), (0 if ch == oh and ch else ch)
        if (nw, nh) == (cw, ch):
            return m.group(0)
        k[0] += 1
        return f'{m.group(1)}<hp:curSz width="{nw}" height="{nh}"/>'
    try:
        _rewrite_parts(dst, lambda n, x: pat.sub(rep, x))
        return k[0]
    except Exception as _e:
        _err(f"cursz {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _ole_chart_xml(b):
    """HWP BinData OLE(앞 4바이트 크기 + 복합 문서)에서 OOXMLChartContents 스트림을 꺼낸다. 없으면 None."""
    import io
    try:
        import olefile
    except Exception:
        return None
    for off in (4, 0):
        try:
            o = olefile.OleFileIO(io.BytesIO(b[off:]))
        except Exception:
            continue
        try:
            for e in o.listdir():
                if e and e[-1] == "OOXMLChartContents":
                    return o.openstream(e).read()
        finally:
            o.close()
    return None


def _fix_ole_chart(dst):
    """C123(5차, 끄려면 HWPAI_OLECHART=0): 한글 차트는 HWP 에서 OLE 개체로 저장되고, 그 OLE 안에 OOXML 차트(OOXMLChartContents)가 들어 있다.
    한글 2024 는 HWPX 로 저장할 때 이 개체를 hp:switch 로 감싸 hp:case(차트 이름공간)에 hp:chart(Chart/chartN.xml), hp:default 에
    원래 hp:ole 을 둔다. Chart/chartN.xml 은 OLE 의 OOXMLChartContents 와 바이트까지 같다(대량 표본 00c8228e0633 확인).
    엔진은 OLE 만 적어 차트 기능이 빠졌다. 감싼 차트 수를 돌려준다."""
    import re, zipfile
    try:
        zin = zipfile.ZipFile(dst)
        names = zin.namelist()
        if any(n.startswith("Chart/") for n in names):
            zin.close(); return 0
        hpf = zin.read("Contents/content.hpf").decode("utf-8", "ignore") if "Contents/content.hpf" in names else ""
        href = dict(re.findall(r'<opf:item\b[^>]*?\bid="([^"]+)"[^>]*?\bhref="([^"]+)"', hpf))
        charts = {}
        for i, h in href.items():
            for cand in (h, "Contents/" + h):
                if cand in names and cand.lower().endswith(".ole"):
                    x = _ole_chart_xml(zin.read(cand))
                    if x:
                        charts[i] = x
        zin.close()
        if not charts:
            return 0
        extra = {}
        cnt = [0]
        pat = re.compile(r'<hp:ole\b([^>]*)>(.*?)</hp:ole>', re.S)

        def fix(n, x):
            out = []; last = 0
            for m in pat.finditer(x):
                a, body = m.group(1), m.group(2)
                bid = re.search(r'\bbinaryItemIDRef="([^"]+)"', a)
                gl = re.search(r'\bgroupLevel="(\d+)"', a)
                pre = x[max(0, m.start() - 40):m.start()]
                if not bid or bid.group(1) not in charts or (gl and gl.group(1) != "0") or pre.endswith("<hp:default>"):
                    continue
                cnt[0] += 1
                cname = f"Chart/chart{cnt[0]}.xml"
                extra[cname] = charts[bid.group(1)]
                keep = " ".join(f'{k}="{v}"' for k, v in re.findall(r'\b(id|zOrder|numberingType|textWrap|textFlow|lock|dropcapstyle)="([^"]*)"', a))
                parts = "".join(re.findall(r'<hp:sz [^>]*/>|<hp:pos [^>]*/>|<hp:outMargin [^>]*/>', body))
                cap = re.search(r'<hp:caption\b.*?</hp:caption>', body, re.S)     # 한글도 차트에 캡션을 함께 적는다(a29d415afb06)
                if cap:
                    parts += cap.group(0)
                chart = f'<hp:chart {keep} chartIDRef="{cname}">{parts}</hp:chart>'
                out.append(x[last:m.start()])
                out.append('<hp:switch><hp:case hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/ooxmlchart">'
                           + chart + '</hp:case><hp:default>' + m.group(0) + '</hp:default></hp:switch>')
                last = m.end()
            out.append(x[last:])
            return "".join(out)
        import zipfile as _z
        zin = _z.ZipFile(dst)
        secs = sorted([n for n in zin.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)], key=lambda n: int(re.findall(r"\d+", n)[-1]))
        texts = {n: zin.read(n).decode("utf-8") for n in secs}
        zin.close()
        new = {n: fix(n, texts[n]) for n in secs}       # 문서 순서대로 chart1, chart2 …
        if not cnt[0]:
            return 0
        _rewrite_parts(dst, lambda n, x: new.get(n, x), names_re=r"Contents/section\d+\.xml", extra=extra)
        return cnt[0]
    except Exception as _e:
        _err(f"olechart {type(_e).__name__}: {str(_e)[:80]}")
        return 0


_FONTMAP = None


def _hwp5_face_types(src):
    """원본 DocInfo 글꼴(FACE_NAME) 이름 → 글꼴 종류 비트(속성 하위 2비트: 0 모름, 1 TTF, 2 HFT) 집합. 읽지 못하면 None."""
    import struct, zlib
    try:
        import olefile
        o = olefile.OleFileIO(src)
    except Exception:
        return None
    try:
        fh = o.openstream("FileHeader").read()
        comp = struct.unpack_from("<I", fh, 36)[0] & 1
        d = o.openstream("DocInfo").read()
        d = zlib.decompress(d, -15) if comp else d
        out = {}
        i = 0
        while i + 4 <= len(d):
            h = struct.unpack_from("<I", d, i)[0]; i += 4
            tag, sz = h & 0x3FF, h >> 20
            if sz == 0xFFF:
                sz = struct.unpack_from("<I", d, i)[0]; i += 4
            r = d[i:i + sz]; i += sz
            if tag == 19 and len(r) >= 3:
                n = struct.unpack_from("<H", r, 1)[0]
                out.setdefault(r[3:3 + 2 * n].decode("utf-16-le", "replace"), set()).add(r[0] & 3)
        return out
    except Exception:
        return None
    finally:
        o.close()


def _fix_font_local_names(dst, src=None):
    """C124(5차, 끄려면 HWPAI_FONTKO=0): 한글 2024 는 글꼴 이름을 그 글꼴의 한국어 이름으로 적는다(원본이 「Batang」·「Haansoft Batang」·
    「HY Junggothic」이면 「바탕」·「한컴바탕」·「한양중고딕」). 표 fontmap_ko.json 은 글꼴 파일의 이름 표(영어·한국어 이름)와 한컴 HFT 등록표에서
    뽑았다(한글 저장본에서 뽑지 않음). 보류·새·대량 실패 표본에서 바뀐 이름 16쌍을 모두 맞히고, 한글이 영문 그대로 둔 이름 중 표에 있는 것 0.
    원본 글꼴 기록의 종류가 「모름」(속성 하위 2비트 0)이면 한글도 이름을 그대로 둔다(Haansoft Batang 종류 0: 21/21 그대로, 종류 1: 234/234 바뀜)
    — 원본을 읽어 그런 이름은 바꾸지 않는다. C120(영문 별칭 표지)보다 뒤에 돌린다. 바꾼 글꼴 수를 돌려준다."""
    import re, json
    global _FONTMAP
    try:
        if _FONTMAP is None:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fontmap_ko.json"), encoding="utf-8") as f:
                _FONTMAP = json.load(f)["map"]
        k = [0]
        types = _hwp5_face_types(src) if src else None

        def rep(m):
            face = m.group(2)
            raw = face.replace("&amp;", "&")
            ko = _FONTMAP.get(raw)
            if ko and types is not None and raw in types and not (types[raw] - {0}):
                ko = None      # 원본 글꼴 종류 「모름」 — 한글도 이름을 바꾸지 않는다
            if not ko:
                return m.group(0)
            k[0] += 1
            return f'{m.group(1)}{ko.replace("&", "&amp;")}"'
        _rewrite_parts(dst, lambda n, x: re.sub(r'(<hh:font\b[^>]*?\bface=")([^"]*)"', rep, x), names_re=r"Contents/header\.xml")
        return k[0]
    except Exception as _e:
        _err(f"fontko {type(_e).__name__}: {str(_e)[:80]}")
        return 0


def _fix_negative_cell_height(dst):
    """C125(5차, 끄려면 HWPAI_CELLHNEG=0): 원본 칸 높이가 음수(손상값)이면 한글 2024 는 칸 높이를 「표 안쪽 여백 위+아래」
    (칸 여백을 쓰는 칸이면 칸 여백 위+아래)로 적는다. 칸에 글이 있어도 같다(보류 표본 5칸 모두: 566=283+283 4칸, 284=142+142 1칸 —
    d067a213b619 의 그 칸은 글 「대도시 시장」 한 줄). 엔진은 손상값을 그대로 적는다. 고친 칸 수를 돌려준다."""
    import re
    k = [0]
    tbl_open = re.compile(r'<hp:tbl\b[^>]*>')

    def fix(n, x):
        # 표마다 안쪽 여백(hp:inMargin)을 찾고, 그 표 직속 칸의 cellSz 높이가 음수면 고친다(중첩 표는 각자의 여백).
        out = []; pos = 0
        stack = []
        for m in re.finditer(r'<hp:tbl\b[^>]*>|</hp:tbl>|<hp:inMargin left="(\d+)" right="(\d+)" top="(\d+)" bottom="(\d+)"/>|<hp:tc\b([^>]*)>|<hp:cellSz width="(\d+)" height="(\d+)"/>|<hp:cellMargin left="\d+" right="\d+" top="(\d+)" bottom="(\d+)"/>|<hp:t\b|<hp:lineseg\b', x):
            g = m.group(0)
            if g.startswith("<hp:tbl"):
                stack.append({"pad": None, "tc": None})
            elif g == "</hp:tbl>":
                if stack: stack.pop()
            elif g.startswith("<hp:inMargin") and stack and stack[-1]["pad"] is None and stack[-1]["tc"] is None:
                stack[-1]["pad"] = (int(m.group(3)), int(m.group(4)))
            elif g.startswith("<hp:tc") and stack:
                stack[-1]["tc"] = {"hasMargin": 'hasMargin="1"' in m.group(5), "content": False, "sz": None}
            elif (g.startswith("<hp:t") or g.startswith("<hp:lineseg")) and stack and stack[-1]["tc"] is not None:
                stack[-1]["tc"]["content"] = True
            elif g.startswith("<hp:cellSz") and stack and stack[-1]["tc"] is not None:
                h = int(m.group(7))
                tc = stack[-1]["tc"]
                if h > 0x7FFFFFFF:
                    tc["sz"] = (m.start(), m.end(), m.group(6))
            elif g.startswith("<hp:cellMargin") and stack and stack[-1]["tc"] is not None:
                tc = stack[-1]["tc"]
                if tc["sz"]:
                    pad = (int(m.group(8)), int(m.group(9))) if tc["hasMargin"] else stack[-1]["pad"]
                    if pad:
                        s0, e0, w = tc["sz"]
                        out.append(x[pos:s0]); out.append(f'<hp:cellSz width="{w}" height="{pad[0] + pad[1]}"/>'); pos = e0
                        k[0] += 1
                stack[-1]["tc"] = None
        out.append(x[pos:])
        return "".join(out)
    try:
        _rewrite_parts(dst, fix)
        return k[0]
    except Exception as _e:
        _err(f"cellhneg {type(_e).__name__}: {str(_e)[:80]}")
        return 0



def _top_paragraph_spans(x, body_start, body_end):
    """hs:sec 바로 아래 문단(hp:p)의 (시작, 끝) 위치 목록. 표·글상자 안 문단은 건너뛴다."""
    import re
    spans = []; depth = 0; start = None
    for m in re.finditer(r'<hp:p\b[^>]*?(/?)>|</hp:p>', x[body_start:body_end]):
        g = m.group(0); p = body_start + m.start()
        if g.startswith("</"):
            depth -= 1
            if depth == 0:
                spans.append((start, body_start + m.end()))
        elif m.group(1) == "/":
            if depth == 0:
                spans.append((p, body_start + m.end()))
        else:
            if depth == 0:
                start = p
            depth += 1
    return spans


def _split_sections(dst):
    """C126(5차, 끄려면 HWPAI_SECSPLIT=0): 원본 HWP 의 구역 스트림 하나에 구역 정의(secd)가 여럿 든 문서가 있다(다른 생성기 산출,
    대량 표본 297c2c7df5e7: Section0 하나에 구역 4개). 한글 2024 는 HWPX 로 저장할 때 구역 정의마다 section 파일을 나눈다
    (section0~3, header secCnt=4). 엔진은 한 파일에 구역 정의 4개를 넣는다. 맨 바깥 문단 가운데 구역 정의(hp:secPr)를 가진
    문단(첫 문단 제외)에서 파일을 나누고 content.hpf·container.rdf·secCnt 를 맞춘다. 늘어난 구역 수를 돌려준다."""
    import re, zipfile
    try:
        zin = zipfile.ZipFile(dst)
        names = zin.namelist()
        secs = sorted([n for n in names if re.fullmatch(r"Contents/section\d+\.xml", n)], key=lambda n: int(re.findall(r"\d+", n)[-1]))
        new_bodies = []; grew = 0
        for n in secs:
            x = zin.read(n).decode("utf-8")
            m0 = re.search(r'<hs:sec\b[^>]*>', x); e0 = x.rfind("</hs:sec>")
            if not m0 or e0 < 0:
                zin.close(); return 0
            head, tail = x[:m0.end()], x[e0:]
            spans = _top_paragraph_spans(x, m0.end(), e0)
            cuts = [s for i, (s, e) in enumerate(spans) if i > 0 and "<hp:secPr" in x[s:e][:4000] and re.match(r'<hp:p\b[^>]*>\s*<hp:run\b[^>]*>\s*<hp:secPr\b', x[s:e])]
            if not cuts:
                new_bodies.append(x); continue
            bounds = [m0.end()] + cuts + [e0]
            for a, b in zip(bounds, bounds[1:]):
                new_bodies.append(head + x[a:b] + tail)
            grew += len(cuts)
        if not grew:
            zin.close(); return 0
        out = {f"Contents/section{i}.xml": b.encode("utf-8") for i, b in enumerate(new_bodies)}
        hpf = zin.read("Contents/content.hpf").decode("utf-8")
        items = "".join(f'<opf:item id="section{i}" href="Contents/section{i}.xml" media-type="application/xml"/>' for i in range(len(new_bodies)))
        refs = "".join(f'<opf:itemref idref="section{i}" linear="yes"/>' for i in range(len(new_bodies)))
        hpf2 = re.sub(r'<opf:item id="section\d+"[^>]*/>', "", hpf)
        hpf2 = re.sub(r'<opf:itemref idref="section\d+"[^>]*/>', "", hpf2)
        hpf2 = re.sub(r'(<opf:item id="header"[^>]*/>)', lambda m: m.group(1) + items, hpf2, count=1)
        hpf2 = re.sub(r'(<opf:itemref idref="header"[^>]*/>)', lambda m: m.group(1) + refs, hpf2, count=1)
        if hpf2.count('id="section') != len(new_bodies) or hpf2.count('idref="section') != len(new_bodies):
            zin.close(); return 0
        out["Contents/content.hpf"] = hpf2.encode("utf-8")
        hd = zin.read("Contents/header.xml").decode("utf-8")
        out["Contents/header.xml"] = re.sub(r'\bsecCnt="\d+"', f'secCnt="{len(new_bodies)}"', hd, count=1).encode("utf-8")
        if "META-INF/container.rdf" in names:
            rdf = zin.read("META-INF/container.rdf").decode("utf-8")
            one = re.search(r'<rdf:Description rdf:about=""><ns0:hasPart [^>]*rdf:resource="Contents/section0\.xml"/></rdf:Description><rdf:Description rdf:about="Contents/section0\.xml">.*?</rdf:Description>', rdf, re.S)
            if one:
                rdf2 = re.sub(r'<rdf:Description rdf:about=""><ns0:hasPart [^>]*rdf:resource="Contents/section\d+\.xml"/></rdf:Description><rdf:Description rdf:about="Contents/section\d+\.xml">.*?</rdf:Description>', "", rdf, flags=re.S)
                blk = "".join(one.group(0).replace("section0.xml", f"section{i}.xml") for i in range(len(new_bodies)))
                rdf2 = rdf2.replace(one.group(0), "", 1) if one.group(0) in rdf2 else rdf2
                k = rdf2.find('<rdf:Description rdf:about=""><rdf:type')
                rdf2 = rdf2[:k] + blk + rdf2[k:] if k >= 0 else rdf2.replace("</rdf:RDF>", blk + "</rdf:RDF>")
                out["META-INF/container.rdf"] = rdf2.encode("utf-8")
        tmp = dst + ".sp"
        with zipfile.ZipFile(tmp, "w") as zout:
            done = set()
            for zi in zin.infolist():
                if re.fullmatch(r"Contents/section\d+\.xml", zi.filename):
                    if zi.filename == secs[0]:
                        for i in range(len(new_bodies)):
                            nm = f"Contents/section{i}.xml"
                            zout.writestr(nm, out[nm], compress_type=zi.compress_type); done.add(nm)
                    continue
                zout.writestr(zi, out.get(zi.filename) or zin.read(zi.filename), compress_type=zi.compress_type)
        zin.close()
        os.replace(tmp, dst)
        return grew
    except Exception as _e:
        _err(f"secsplit {type(_e).__name__}: {str(_e)[:80]}")
        return 0



def _fix_clickhere_guide(dst):
    """C127(5차, 끄려면 HWPAI_CLICKGUIDE=0): 비어 있는 누름틀(CLICK_HERE)을 한글 2024 는 HWPX 에 안내문(Direction)을 글로 넣어 저장한다.
    안내문은 그 누름틀이 놓인 글자 모양을 복사해 빨간색(#FF0000)·기울임을 더한 글자 모양으로 적고, 누름틀 끝은 원래 글자 모양 묶음에 둔다
    (대량 표본 518cb939079e·d991aad9b458·7f02fc45af5c·2ea9d7fe564e 모두 같은 표기). 엔진은 빈 누름틀을 비워 둔다.
    글을 넣은 문단은 줄 배치 저장값을 지워 한글이 다시 나누게 한다. 채운 누름틀 수를 돌려준다."""
    import re, zipfile, html
    try:
        zin = zipfile.ZipFile(dst)
        hd = zin.read("Contents/header.xml").decode("utf-8")
        secs = [n for n in zin.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)]
        texts = {n: zin.read(n).decode("utf-8") for n in secs}
        zin.close()
        cps = {m.group(1): m.group(0) for m in re.finditer(r'<hh:charPr id="(\d+)".*?</hh:charPr>', hd, re.S)}
        cnt_m = re.search(r'<hh:charProperties itemCnt="(\d+)">', hd)
        if not cnt_m or not cps:
            return 0
        nxt = [int(cnt_m.group(1))]
        made = {}       # 원래 charPr id → 안내문 charPr id
        newdefs = []

        def guide_cp(cid):
            if cid in made:
                return made[cid]
            base = cps.get(cid)
            if base is None:
                return None
            nid = str(nxt[0]); nxt[0] += 1
            x = re.sub(r'^<hh:charPr id="\d+"', f'<hh:charPr id="{nid}"', base)
            x = re.sub(r'textColor="[^"]*"', 'textColor="#FF0000"', x, count=1)
            if "<hh:italic/>" not in x:
                x = x.replace("<hh:underline", "<hh:italic/><hh:underline", 1) if "<hh:bold/>" not in x else x.replace("<hh:bold/>", "<hh:italic/><hh:bold/>", 1)
            made[cid] = nid; newdefs.append(x)
            return nid
        total = [0]
        pat = re.compile(r'(<hp:ctrl><hp:fieldBegin\b[^>]*\btype="CLICK_HERE"[^>]*\bid="(\d+)"|<hp:ctrl><hp:fieldBegin\b[^>]*\bid="(\d+)"[^>]*\btype="CLICK_HERE")')

        def fix_sec(x):
            out = []; pos = 0; touched = []
            for m in pat.finditer(x):
                fid = m.group(2) or m.group(3)
                e = x.find("</hp:fieldBegin></hp:ctrl>", m.start())
                if e < 0 or m.start() < pos:
                    continue
                e += len("</hp:fieldBegin></hp:ctrl>")
                endm = re.match(r'<hp:ctrl><hp:fieldEnd\b[^>]*\bbeginIDRef="%s"[^>]*/></hp:ctrl>' % fid, x[e:])
                if not endm:
                    continue          # 누름틀 안에 글이 있다(비어 있지 않음)
                body = x[m.start():e]
                d = re.search(r'<hp:stringParam name="Direction">([^<]*)</hp:stringParam>', body)
                if d:
                    guide = d.group(1)
                else:
                    c = re.search(r'Direction:wstring:(\d+):', body)
                    if not c:
                        continue
                    raw = html.unescape(body[c.end():body.find("<", c.end())])[:int(c.group(1))]
                    guide = html.escape(raw, quote=False)
                if not guide.strip():
                    continue
                rs = x.rfind("<hp:run ", 0, m.start())
                rc = re.match(r'<hp:run charPrIDRef="(\d+)"', x[rs:]) if rs >= 0 else None
                if not rc:
                    continue
                cid = rc.group(1); gid = guide_cp(cid)
                if gid is None:
                    continue
                out.append(x[pos:e])
                out.append(f'</hp:run><hp:run charPrIDRef="{gid}"><hp:t>{guide}</hp:t></hp:run><hp:run charPrIDRef="{cid}">')
                pos = e; total[0] += 1; touched.append(e)
            out.append(x[pos:])
            y = "".join(out)
            if touched:
                # 글을 넣은 문단(자기 줄 배치만, 안쪽 표 문단 제외)의 줄 배치 저장값을 지운다 — 한글이 열 때 다시 계산
                marks = [m2.end() for m2 in re.finditer(r'<hp:run charPrIDRef="(?:%s)"><hp:t>' % "|".join(made.values()), y)]
                cut = []
                for st in marks:
                    depth = 0
                    for t in re.finditer(r'<hp:p\b|</hp:p>|<hp:linesegarray>.*?</hp:linesegarray>', y[st:], re.S):
                        g = t.group(0)
                        if g.startswith("<hp:p"):
                            depth += 1
                        elif g == "</hp:p>":
                            if depth == 0:
                                break
                            depth -= 1
                        elif depth == 0:
                            cut.append((st + t.start(), st + t.end())); break
                for a, b in sorted(set(cut), reverse=True):
                    y = y[:a] + y[b:]
            return y
        new = {n: fix_sec(t) for n, t in texts.items()}
        if not total[0]:
            return 0
        hd2 = hd.replace(cnt_m.group(0), f'<hh:charProperties itemCnt="{nxt[0]}">', 1)
        hd2 = hd2.replace("</hh:charProperties>", "".join(newdefs) + "</hh:charProperties>", 1)
        _rewrite_parts(dst, lambda n, x: hd2 if n == "Contents/header.xml" else new.get(n, x), names_re=r"Contents/(header|section\d+)\.xml")
        return total[0]
    except Exception as _e:
        _err(f"clickguide {type(_e).__name__}: {str(_e)[:80]}")
        return 0



def _hwp5_tables(src):
    """원본 HWP5 본문의 표를 문서 순서대로: [(행, 열, 표 폭, 표 높이, [(행, 열, 행합침, 열합침, 칸 폭, 칸 높이)…])]. 읽지 못하면 None."""
    import struct, zlib
    try:
        import olefile
        o = olefile.OleFileIO(src)
    except Exception:
        return None
    try:
        fh = o.openstream("FileHeader").read()
        flags = struct.unpack_from("<I", fh, 36)[0]
        if flags & 0x2 or flags & 0x4:          # 암호·배포용은 건드리지 않는다
            return None
        comp = flags & 1
        names = sorted([e for e in o.listdir() if e[0] == "BodyText"], key=lambda e: int(e[1][7:] or 0))
        out = []
        for e in names:
            d = o.openstream(e).read()
            if comp:
                d = zlib.decompress(d, -15)
            i = 0; pend = None; cur = None
            while i + 4 <= len(d):
                h = struct.unpack_from("<I", d, i)[0]; i += 4
                tag, lvl, sz = h & 0x3FF, (h >> 10) & 0x3FF, h >> 20
                if sz == 0xFFF:
                    sz = struct.unpack_from("<I", d, i)[0]; i += 4
                r = d[i:i + sz]; i += sz
                if tag == 71 and len(r) >= 24 and r[:4] == b" lbt":
                    pend = struct.unpack_from("<II", r, 16)          # 표 공통 속성의 폭·높이
                elif tag == 77 and len(r) >= 8:
                    rows, cols = struct.unpack_from("<HH", r, 4)
                    cur = [rows, cols, pend[0] if pend else None, pend[1] if pend else None, [], lvl]
                    out.append(cur); pend = None
                elif tag == 72 and cur is not None and lvl == cur[5] and len(r) >= 24:
                    col, row, cs, rs, w, hh = struct.unpack_from("<HHHHII", r, 8)
                    cur[4].append((row, col, rs, cs, w, hh))
        return [t[:5] for t in out]
    except Exception:
        return None
    finally:
        o.close()


def _restore_table_geometry(src, dst):
    """C128(5차, 끄려면 HWPAI_TBLGEO=0): 4차 F1(엔진)이 적용되지 않은 표가 남았다(대량 표본 36f8c125a60a·f2101e7223e3·f5140182e12f:
    표 구조·칸 값은 원본과 같은데 표 높이만 rhwp 측정값 68,595·63,865 — 원본·한글 66,528·62,832). 엔진 안 어느 조건에서 빠졌는지는
    디버그 빌드 없이 확인하지 못했다(F1 은 「편집되지 않은 구역」 조건을 둔다). hwpai 는 변환만 하므로(편집 없음) 변환본의 표를 원본 HWP 레코드와
    문서 순서대로 짝지어, 모든 표의 행·열·칸 위치·합침이 같을 때만 표 sz·칸 cellSz 를 원본 선언값으로 맞춘다. 원본 값이 0 이거나
    음수면 건드리지 않는다(C125·엔진이 처리). 고친 값 수를 돌려준다."""
    import re, zipfile
    raw = _hwp5_tables(src)
    if not raw:
        return 0
    try:
        zin = zipfile.ZipFile(dst)
        secs = sorted([n for n in zin.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)], key=lambda n: int(re.findall(r"\d+", n)[-1]))
        texts = {n: zin.read(n).decode("utf-8") for n in secs}
        zin.close()
        sane = lambda v: v is not None and 0 < v <= 0x7FFFFFFF
        # 변환본 표를 문서 순서대로: (파일, 표 시작, sz 위치, [칸 cellSz 위치·값])
        tbls = []
        for n in secs:
            x = texts[n]; stack = []
            for m in re.finditer(r'<hp:tbl\b[^>]*\browCnt="(\d+)"[^>]*\bcolCnt="(\d+)"[^>]*>|</hp:tbl>|<hp:sz width="(\d+)"([^>]*?)height="(\d+)"([^>]*)/>|<hp:cellAddr colAddr="(\d+)" rowAddr="(\d+)"/><hp:cellSpan colSpan="(\d+)" rowSpan="(\d+)"/><hp:cellSz width="(\d+)" height="(\d+)"/>', x):
                g = m.group(0)
                if g.startswith("<hp:tbl"):
                    t = {"file": n, "rows": int(m.group(1)), "cols": int(m.group(2)), "sz": None, "cells": []}
                    tbls.append(t); stack.append(t)
                elif g == "</hp:tbl>":
                    stack.pop() if stack else None
                elif g.startswith("<hp:sz") and stack and stack[-1]["sz"] is None and not stack[-1]["cells"]:
                    stack[-1]["sz"] = (m.start(), m.end(), int(m.group(3)), m.group(4), int(m.group(5)), m.group(6))
                elif g.startswith("<hp:cellAddr") and stack:
                    stack[-1]["cells"].append((m.start(), m.end(), int(m.group(8)), int(m.group(7)), int(m.group(10)), int(m.group(9)), int(m.group(11)), int(m.group(12))))
        if len(tbls) != len(raw):
            return 0
        for t, r in zip(tbls, raw):
            if (t["rows"], t["cols"]) != (r[0], r[1]) or len(t["cells"]) != len(r[4]) or t["sz"] is None:
                return 0
            if any((c[2], c[3], c[4], c[5]) != (q[0], q[1], q[2], q[3]) for c, q in zip(t["cells"], r[4])):
                return 0
        edits = {n: [] for n in secs}; k = 0
        for t, r in zip(tbls, raw):
            s0, e0, w, mid, h, tail = t["sz"]
            nw = r[2] if sane(r[2]) else w; nh = r[3] if sane(r[3]) else h
            if (nw, nh) != (w, h):
                edits[t["file"]].append((s0, e0, f'<hp:sz width="{nw}"{mid}height="{nh}"{tail}/>')); k += 1
            for c, q in zip(t["cells"], r[4]):
                cw = q[4] if sane(q[4]) else c[6]; ch = q[5] if sane(q[5]) else c[7]
                if (cw, ch) != (c[6], c[7]):
                    seg = texts[t["file"]][c[0]:c[1]]
                    seg2 = re.sub(r'<hp:cellSz width="\d+" height="\d+"/>', f'<hp:cellSz width="{cw}" height="{ch}"/>', seg)
                    edits[t["file"]].append((c[0], c[1], seg2)); k += 1
        if not k:
            return 0
        new = {}
        for n, ed in edits.items():
            if not ed:
                continue
            x = texts[n]
            for a, b, rep in sorted(ed, reverse=True):
                x = x[:a] + rep + x[b:]
            new[n] = x
        _rewrite_parts(dst, lambda n, x: new.get(n, x), names_re=r"Contents/section\d+\.xml")
        return k
    except Exception as _e:
        _err(f"tblgeo {type(_e).__name__}: {str(_e)[:80]}")
        return 0



def apply_all(src, dst):
    """뒤처리를 정해진 순서로 모두 적용하고 사용자에게 보여 줄 알림 목록을 돌려준다(데스크톱 엔진 래퍼·웹 시험판 공통).
    중간에 삼킨 오류가 있으면 알림 끝에 적고(이관대장·검증서에서 보이게), 남은 임시 파일을 지운다."""
    _TL.errs = []
    try:
        notes = _apply_all(src, dst)
    finally:
        errs, _TL.errs = _TL.errs, None
        for sfx in _TMP_SUFFIXES:
            _rm(dst + sfx)
    if errs:
        notes.append(f"뒤처리 {len(errs)}단계가 오류로 적용되지 않음(변환본은 엔진 출력 그대로) — 예: {errs[0][:120]}")
    return notes


def _apply_all(src, dst):
    notes = []
    if os.environ.get("HWPAI_OLDFMT", "1") == "1":
        n = _fix_old_format(src, dst)
        if n:
            notes.append(f"옛 형식 문서의 개체 속성·날짜·메일머지 필드 {n}곳을 한글 2024 가 여는 꼴로 맞춤(C123)")
    if os.environ.get("HWPAI_OLDEQ", "1") == "1":
        n = _fix_old_equation_sizes(src, dst)
        if n:
            notes.append(f"옛 한글(2.x·3.0) 수식 {n}개의 크기를 한글 2024 가 다시 재는 값으로 맞춤(C130)")
    if os.environ.get("HWPAI_HMLADDR", "0") == "1":      # C131: 기본 끔 — 아래 _fix_table_addr_range 설명
        n = _fix_hml_cell_addr(src, dst)
        if n:
            notes.append(f"HML 표 칸 {n}개의 주소를 원본 그대로(빈 행·열 번호 포함) 되돌려 한글 2024 저장본과 같게 함(C124)")
    if os.environ.get("HWPAI_HML1DRAW", "1") == "1":
        n = _fix_hml1_textbox_valign(src, dst)
        if n:
            notes.append(f"한글 97 HML 글상자 {n}개의 글 세로 정렬을 원본 값(표 69 bit4)으로 맞춤(C131)")
        n = _fix_hml1_shapes(src, dst)
        if n:
            notes.append(f"한글 97 HML 그리기 개체 {n}개의 묶음 안 자리·회전·그러데이션·화살표를 HWP 3.0 과 같은 꼴로 덧입힘")
    if os.environ.get("HWPAI_TBLADDR", "1") == "1":
        n = _fix_table_addr_range(dst)
        if n:
            notes.append(f"칸 주소가 표의 행·열 수를 넘는 표 {n}개의 주소를 빈 번호 없이 다시 매김(C131 — 한글이 이런 표의 높이를 매번 다른 값으로 잡아 쪽 수가 흔들림)")
    n = _restore_extensionless_images(src, dst)
    if n:
        notes.append(f"확장자 없는 그림 {n}개를 원본 BinData 에서 복원해 넣음(C86)")
    n = _fix_last_page_number_pos(src, dst)
    if n:
        notes.append(f"한 문단의 여러 쪽번호 위치 중 마지막(화면에 적용되는) 값으로 {n}곳을 바로잡음(C88)")
    n = _restore_symbol_codepoints(src, dst)
    if n:
        notes.append(f"한컴 기호 글꼴 문자 {n}자를 원본 코드(U+A000대)로 되돌림(C93)")
    n = _fix_note_autonum(dst)
    if n:
        notes.append(f"각주·미주 안의 자동 번호 {n}곳을 그 주석의 번호(쪽마다 다시 시작 등 반영값)와 맞춤(C92)")
    n = _fix_equation_child_order(dst)
    if n:
        notes.append(f"수식 {n}개의 하위 요소 순서를 OWPML·한컴 순서(sz·pos·outMargin 다음 script)로 맞춤(C107)")
    n = _fix_negative_out_margin(dst)
    if n:
        notes.append(f"음수 바깥 여백 {n}곳을 0 으로 바로잡음(C106, 한컴 저장본과 같게)")
    if os.environ.get("HWPAI_FIELDID", "1") == "1":
        n = _fix_field_ids(dst, src)
        if n:
            notes.append(f"필드 {n}개에 한컴 저장본과 같은 zorder·fieldid 속성을 채움(C112)")
    if os.environ.get("HWPAI_COLENUM", "1") == "1":
        n = _fix_column_enums(dst)
        if n:
            notes.append(f"다단 종류·단 구분선 {n}곳을 한컴 표기로 바로잡음(C116)")
    if os.environ.get("HWPAI_COLWIDTH", "1") == "1":
        n = _fix_column_widths(src, dst)
        if n:
            notes.append(f"단 너비를 따로 정한 다단 {n}곳에 원본 단 너비를 넣음(C118)")
    if os.environ.get("HWPAI_SHADOWMG", "1") == "1":
        n = _fix_shadow_margin(dst)
        if n:
            notes.append(f"그림자 있는 그리기 개체 {n}개의 바깥 여백을 한컴 표기(0)로 맞춤(C119)")
    if os.environ.get("HWPAI_EQSIZE", "1") == "1":
        n = _fix_equation_sizes(dst)
        if n:
            notes.append(f"옛 한글 조판으로 저장된 수식 {n}개의 크기를 한글 2024 값으로 맞춤(C121)")
    if os.environ.get("HWPAI_LSFOREIGN", "1") == "1":
        n = _fix_foreign_lineseg(dst)
        if n:
            notes.append(f"한컴이 아닌 생성기의 줄 배치 저장값 {n}곳을 지워 한글이 열 때 다시 계산하게 함(C120)")
    if os.environ.get("HWPAI_NOTESFX", "1") == "1":
        n = _fix_note_suffix(src, dst)
        if n:
            notes.append(f"각주·미주 번호 장식 문자 {n}곳을 원본 값으로 맞춤(C117)")
    if os.environ.get("HWPAI_CARET", "1") == "1":
        n = _fix_caret_position(src, dst)
        if n:
            notes.append("커서 위치를 원본 문서 속성 값으로 바꿈(C115)")
    if os.environ.get("HWPAI_SHY", "1") == "1":
        n = _fix_soft_hyphen(src, dst)
        if n:
            notes.append(f"하이픈 제어 문자 {n}개를 한컴 표기(hp:hypen)로 바꿈(C114)")
    if os.environ.get("HWPAI_SCRIPTID", "0") == "1":
        n = _fix_script_manifest_ids(dst)
        if n:
            notes.append("문서 스크립트의 목록 id 를 한컴 표기(headersc·sourcesc)로 바꿈(C113) — 한컴에서 열 때 스크립트가 실행됨")
    else:
        # C113 기본 꺼짐(보안): 한컴이 문서 스크립트로 읽으면 열 때 스크립트가 실행된다. 대량 판정에서 원본도 한글을 멈추게 한
        # 스크립트 문서(0a0392bd0703)와 열기 158초 문서(20c2df3431d5)가 변환본에서도 같은 증상을 보였다(시험V8). 공공 PC 에서는
        # 자동 실행을 막고 스크립트 원문은 패키지에 그대로 보존한다(필요하면 HWPAI_SCRIPTID=1).
        try:
            import zipfile as _zf
            with _zf.ZipFile(dst) as _z:
                if "Scripts/sourceScripts" in _z.namelist() and _z.getinfo("Scripts/sourceScripts").file_size > 2000:
                    notes.append("문서 스크립트는 원문 그대로 보존하고 자동 실행은 막아 둠(C113, 켜려면 HWPAI_SCRIPTID=1)")
        except Exception:
            pass
    n = _fix_revision_sign_field(dst)
    if n:
        notes.append(f"교정부호 필드($RevisionSign·$RevisionClipping) {n}개의 type 을 한컴 표기(PROOFREADING_MARKS_*)로 바로잡음(C90·C104)")
    try:
        from . import tracked as _tr
        n, sk, why = _tr.apply(src, dst)
    except Exception as _e:
        _err(f"tracked {type(_e).__name__}: {str(_e)[:80]}")
        n, sk, why = 0, 0, ""
    if n or sk or why:
        notes.append(f"변경 추적 {n}개 문단의 삭제·삽입 이력을 한컴 표기(deleteBegin/insertBegin)로 실음" + (f", 글이 맞지 않아 건너뛴 문단 {sk}개" if sk else "") + (f" — {why}" if why else "") + "(C95)")
    n = _fix_borderfill_zero(dst)
    if n:
        notes.append(f"header 에 없는 테두리·배경 번호 0 을 가리키던 참조 {n}개를 「없음」 항목으로 연결(C99)")
    n = _align_schema_values(dst)
    if n:
        notes.append(f"OWPML 스키마에 맞지 않던 값 {n}곳을 한컴 저장본과 같은 표기로 맞춤(C101)")
    n = _fix_compose(dst)
    if n:
        notes.append(f"글자 겹치기 {n}곳의 모양 값을 한컴 저장 값과 맞춤(C102)")
    if os.environ.get("HWPAI_TBLGEO", "1") == "1":
        n = _restore_table_geometry(src, dst)
        if n:
            notes.append(f"표·칸 크기 {n}곳을 원본 선언값으로 맞춤(C128, 엔진이 편집 구역으로 본 문서)")
    if os.environ.get("HWPAI_FONTKO", "1") == "1":
        n = _fix_font_local_names(dst, src)
        if n:
            notes.append(f"글꼴 이름 {n}개를 한글이 쓰는 한국어 이름으로 맞춤(C124)")
    for env, fn, msg in (("HWPAI_CURSZ", _fix_cur_size_zero, "개체 {n}개의 현재 크기를 한글 표기(원래 크기와 같은 차원은 0)로 맞춤(C122)"),
                         ("HWPAI_OLECHART", _fix_ole_chart, "차트 OLE {n}개에 한글과 같은 차트(hp:chart, Chart/chartN.xml)를 함께 실음(C123)"),
                         ("HWPAI_CELLHNEG", _fix_negative_cell_height, "원본 칸 높이 손상값(음수) {n}곳을 한글과 같게 안쪽 여백 합으로 맞춤(C125)"),
                         ("HWPAI_CLICKGUIDE", _fix_clickhere_guide, "빈 누름틀 {n}개에 한글과 같게 안내문을 빨간 기울임 글로 넣음(C127)"),
                         ("HWPAI_SECSPLIT", _split_sections, "구역 정의마다 구역 파일을 나눔(늘어난 구역 {n}개, C126)")):
        if os.environ.get(env, "1") == "1":
            n = fn(dst)
            if n:
                notes.append(msg.format(n=n))
    n = _drop_dangling_manifest(dst)
    if n:
        notes.append(f"파일도 참조도 없는 그림 목록 항목 {n}개를 지움(C103)")
    n = _strip_linesegarray(dst)
    if n:
        notes.append(f"줄 배치 캐시 {n}개를 지워 한글이 줄을 다시 나누게 함(C98, HWPAI_LINESEG=strip)")
    n = _store_incompressible(dst)
    if n:
        notes.append(f"압축하면 오히려 커지는 그림 {n}개를 저장 방식으로 다시 써 zip 구조 오류를 없앰(C96)")
    return notes


# ---------------------------------------------------------------- HML 칸 주소 (C124)
def _hml_tables(src):
    """HML 원본의 표마다 칸 주소 [(행, 열, 행 범위, 열 범위)] — 문서 차례. HML 이 아니면 None."""
    from . import hml as H
    if not H.is_hml(src):
        return None
    import re
    from xml.etree import ElementTree as ET
    with open(src, "rb") as f:
        data = f.read()
    from .hml1 import is_hml1, to_hml29
    if is_hml1(data[:4096]):
        data, _lost = to_hml29(data, src)
    data = H._strip_doctype(data)
    m = re.match(rb'\s*(?:\xef\xbb\xbf)?\s*<\?xml[^>]*?encoding="([^"]+)"[^>]*\?>', data[:300])
    if m and m.group(1).lower().startswith(b"utf-16") and b"\x00" not in data[:200]:
        data = data[m.end():]
    root = ET.fromstring(data)
    tables = list(root.iter("TABLE"))
    own = []
    for t in tables:
        inner = set()
        for c2 in t.iter("TABLE"):
            if c2 is not t:
                inner.update(id(x) for x in c2.iter("CELL"))
        own.append([(int(c.get("RowAddr", 0)), int(c.get("ColAddr", 0)), max(1, int(c.get("RowSpan", 1))), max(1, int(c.get("ColSpan", 1))))
                    for c in t.iter("CELL") if id(c) not in inner and (c.get("RowAddr") is not None or c.get("ColAddr") is not None)])
    return own


def _axis_map(cells, ai, si):
    """엔진(rhwp hml adapter hwpai_compact_unused_axes)과 같은 규칙으로 빈 번호를 접는 사상의 역(접힌 번호 → 원래 번호). 빈 번호가 없으면 None."""
    end = max((c[ai] + c[si] for c in cells), default=0)
    if end == 0 or end > 65535:
        return None
    used = [False] * end
    for c in cells:
        for i in range(c[ai], c[ai] + c[si]):
            used[i] = True
    if all(used):
        return None
    inv, nxt = {}, 0
    for i, u in enumerate(used):
        if u:
            inv[nxt] = i
            nxt += 1
    return inv


def _fix_hml_cell_addr(src, dst):
    """C124: HML 표의 칸 주소에 빈 번호(어느 칸도 걸치지 않는 행·열)가 있으면, 엔진은 그 번호를 접어 표를 만든다(C113 — 빈 번호가
    있으면 칸 격자를 만들 수 없음). 한글 2024 는 같은 원본을 열어 저장할 때 원래 주소를 그대로 둔다(예: 행 0·2·3·4,
    rowCnt 4). 접힌 주소로 저장하면 한글이 그 표를 다르게 배치해 원본보다 1~2쪽 적게 나왔다. 변환본에 원래 주소를 되돌려 적는다.
    표 차례는 원본 HML 과 변환본 구역 XML 의 표를 직계 칸 수 차례로 맞춰 정한다. 고친 칸 수를 돌려준다."""
    import re, difflib, zipfile
    try:
        T = _hml_tables(src)
    except Exception:
        return 0
    if not T:
        return 0
    want = {}
    for k, cells in enumerate(T):
        if not cells:
            continue
        rm, cm = _axis_map(cells, 0, 2), _axis_map(cells, 1, 3)
        if rm or cm:
            want[k] = (rm or {}, cm or {})
    if not want:
        return 0
    zin = zipfile.ZipFile(dst)
    secs = sorted((n for n in zin.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[0]))
    xs = {n: zin.read(n).decode("utf-8") for n in secs}
    zin.close()
    # 변환본 표 차례와 서명(직계 칸 수, 열 수)
    tok = re.compile(r"<hp:tbl\b[^>]*>|</hp:tbl>|<hp:cellAddr\b[^>]*/>")
    B = []          # (구역, 표 번호) 차례
    sig_b = []
    cells_b = {}    # 표 번호 → [(구역, 시작, 끝)]
    for n in secs:
        stack = []
        for m in tok.finditer(xs[n]):
            t = m.group(0)
            if t.startswith("<hp:tbl"):
                k = len(B)
                B.append((n, k))
                cc = re.search(r'colCnt="(\d+)"', t)
                sig_b.append([0, int(cc.group(1)) if cc else 0])
                cells_b[k] = []
                stack.append(k)
            elif t == "</hp:tbl>":
                if stack:
                    stack.pop()
            elif stack:
                k = stack[-1]
                sig_b[k][0] += 1
                cells_b[k].append((n, m.start(), m.end()))
    sig_a = [len(c) for c in T]   # 서명 = 직계 칸 수(열 수는 선언값과 쓰인 열 수가 다를 수 있어 쓰지 않음)
    sm = difflib.SequenceMatcher(None, sig_a, [x[0] for x in sig_b], autojunk=False)
    pair = {}
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for d in range(i2 - i1):
                pair[i1 + d] = j1 + d
    edits = {n: [] for n in secs}
    fixed = 0
    for ka, (rm, cm) in want.items():
        kb = pair.get(ka)
        if kb is None:
            continue
        for (n, a, b) in cells_b[kb]:
            tag = xs[n][a:b]
            r = re.search(r'rowAddr="(\d+)"', tag); c = re.search(r'colAddr="(\d+)"', tag)
            if not r or not c:
                continue
            nr = rm.get(int(r.group(1)), int(r.group(1))) if rm else int(r.group(1))
            nc = cm.get(int(c.group(1)), int(c.group(1))) if cm else int(c.group(1))
            if (nr, nc) != (int(r.group(1)), int(c.group(1))):
                new = re.sub(r'rowAddr="\d+"', f'rowAddr="{nr}"', re.sub(r'colAddr="\d+"', f'colAddr="{nc}"', tag))
                edits[n].append((a, b, new))
                fixed += 1
    if not fixed:
        return 0
    newx = {}
    for n, lst in edits.items():
        if lst:
            x = xs[n]
            for a, b, new in sorted(lst, reverse=True):
                x = x[:a] + new + x[b:]
            newx[n] = x
    _rewrite_parts(dst, lambda n, x: newx.get(n, x), names_re=r"Contents/section\d+\.xml")
    return fixed

# ---------------------------------------------------------------- 표 칸 주소 범위 (C131)
import re
_TOK = re.compile(r"<hp:tbl\b[^>]*>|</hp:tbl>|<hp:tc\b[^>]*>|<hp:cellAddr\b[^>]*/>|<hp:cellSpan\b[^>]*/>")

def _compact_table_axes(x):
    """표마다: 어느 칸도 걸치지 않는 행·열 번호(빈 번호)나 선언 수(rowCnt·colCnt)를 넘는 주소가 있으면
    칸 주소를 빈 번호 없이 접고 rowCnt·colCnt 를 실제 수로 맞춘다. (구역 XML 문자열, 고친 표 수)"""
    tables = []          # 표마다 {'open': (a,b), 'cells': [(addr_span, span_span)]}
    stack = []
    cur_tc = {}
    for m in _TOK.finditer(x):
        t = m.group(0)
        if t.startswith("<hp:tbl"):
            tables.append({"open": (m.start(), m.end()), "cells": []}); stack.append(len(tables) - 1)
        elif t == "</hp:tbl>":
            if stack: stack.pop()
        elif not stack:
            continue
        elif t.startswith("<hp:tc"):
            cur_tc[stack[-1]] = [None, None]
            tables[stack[-1]]["cells"].append(cur_tc[stack[-1]])
        elif t.startswith("<hp:cellAddr"):
            c = cur_tc.get(stack[-1])
            if c is not None and c[0] is None: c[0] = (m.start(), m.end())
        elif t.startswith("<hp:cellSpan"):
            c = cur_tc.get(stack[-1])
            if c is not None and c[1] is None: c[1] = (m.start(), m.end())
    edits = []; fixed = 0
    num = lambda s, k, d: int((re.search(k + r'="(-?\d+)"', s) or [None, d])[1])
    for tb in tables:
        cells = []
        for a, s in tb["cells"]:
            if a is None: break
            at = x[a[0]:a[1]]; st = x[s[0]:s[1]] if s else ""
            cells.append((num(at, "rowAddr", 0), num(at, "colAddr", 0), max(1, num(st, "rowSpan", 1)), max(1, num(st, "colSpan", 1)), a))
        else:
            if not cells: continue
            ot = x[tb["open"][0]:tb["open"][1]]
            rc, cc = num(ot, "rowCnt", 0), num(ot, "colCnt", 0)
            maps = []
            for ai, si, cnt in ((0, 2, rc), (1, 3, cc)):
                end = max(c[ai] + c[si] for c in cells)
                if end > 65535 or min(c[ai] for c in cells) < 0: maps.append(None); continue
                used = [False] * end
                for c in cells:
                    for i in range(c[ai], c[ai] + c[si]): used[i] = True
                if end <= cnt:          # 주소가 선언 수 안이면 그대로(빈 행·열이 있어도 한글 저장본과 같게 둠)
                    maps.append(None); continue
                mp, n = {}, 0
                for i, u in enumerate(used):
                    if u: mp[i] = n; n += 1
                maps.append((mp, n))
            if maps == [None, None]: continue
            fixed += 1
            nt = ot
            if maps[0]: nt = re.sub(r'rowCnt="\d+"', f'rowCnt="{maps[0][1]}"', nt)
            if maps[1]: nt = re.sub(r'colCnt="\d+"', f'colCnt="{maps[1][1]}"', nt)
            if nt != ot: edits.append((tb["open"][0], tb["open"][1], nt))
            for r, c, rs, cs, a in cells:
                at = x[a[0]:a[1]]; na = at
                if maps[0]: na = re.sub(r'rowAddr="\d+"', f'rowAddr="{maps[0][0][r]}"', na)
                if maps[1]: na = re.sub(r'colAddr="\d+"', f'colAddr="{maps[1][0][c]}"', na)
                if na != at: edits.append((a[0], a[1], na))
    for a, b, new in sorted(edits, reverse=True):
        x = x[:a] + new + x[b:]
    return x, fixed


def _fix_table_addr_range(dst):
    """C131: 칸 주소(+범위)가 표의 rowCnt·colCnt 를 넘는 표는 주소를 빈 번호 없이 접고 수를 실제 수로 맞춘다.
    근거(2026-11-29): 행 0·2·3·4·rowCnt 4 표를 한글 2024 로 열면 그 표 높이가 열 때마다 0·6234·9634·
    13631580·2868882048 처럼 달라지고(범위 밖 주소), 쪽 수가 12·13·0·19 로 흔들리며 한글이 멈추기도 했다. 주소를 0~3 으로
    접은 판은 세 문서 모두 세 번 열어 표 높이 6801·쪽 수 11·13·11 로 매번 같고 한글 다시 저장 줄 배치도 3번 모두 같았다.
    한글 자신의 변환본도 같은 범위 밖 주소를 가져 같은 흔들림을 보인다. 고친 표 수를 돌려준다."""
    total = [0]

    def fn(_n, x):
        y, k = _compact_table_axes(x)
        total[0] += k
        return y
    _rewrite_parts(dst, fn)
    return total[0]


def _fix_hml1_textbox_valign(src, dst):
    """C131: 한글 97 HML(HWPML 1.x)의 글상자는 2.9 로 옮길 때 PARALIST VertAlign 을 원본 표 69 bit4(가운데)로 적는데,
    엔진 HML 판독기는 그 값을 칸에만 쓰고 글상자는 가운데로 둔다. 3.0 판독기와 같이(bit4 없으면 위) 차례대로 되돌린다. 고친 수."""
    import re
    try:
        with open(src, "rb") as f:
            head = f.read(4096)
        from .hml1 import is_hml1, to_hml29
        if not is_hml1(head):
            return 0
        with open(src, "rb") as f:
            x29 = to_hml29(f.read(), src)[0].decode("utf-8")
    except Exception:
        return 0
    want = [m.group(1).upper() for m in re.finditer(r'<RECTANGLE\b.*?<DRAWTEXT\b.*?<PARALIST\b[^>]*VertAlign="(\w+)"', x29, re.S)]
    if not want:
        return 0
    pat = re.compile(r'(<hp:rect\b(?:(?!</hp:rect>).)*?<hp:drawText\b[^>]*><hp:subList\b[^>]*?vertAlign=")(\w+)(")', re.S)
    k = [0]

    def fn(n, x):
        if not n.endswith("section0.xml"):
            return x
        found = list(pat.finditer(x))
        if len(found) != len(want):
            return x
        out, last = [], 0
        for m, v in zip(found, want):
            out.append(x[last:m.start(2)]); out.append(v); last = m.end(2)
            k[0] += v != m.group(2)
        out.append(x[last:])
        return "".join(out)
    _rewrite_parts(dst, fn, names_re=r"Contents/section\d+\.xml")
    return k[0]


def _fix_hml1_shapes(src, dst):
    """한글 97 HML(HWPML 1.x)의 그리기 개체 가운데 엔진 HML 판독기가 받지 않는 값을 변환 HWPX 에 덧입힌다(문서 차례대로).
    엔진이 같은 개체를 HWP 3.0 에서 옮길 때(parser/hwp3/drawing)와 같은 꼴이 되게:
      - 묶음 안 개체: groupLevel 과, 그림 틀 기준 절대 자리(표 68 절대 위치 ×4)를 transMatrix 이동값으로 + 단계마다 sca/rot 쌍
      - 회전·기울임: 표 70 평행사변형 세 점 → scaMatrix(전체 아핀)·transMatrix 이동
      - 그러데이션(표 71) → hc:gradation, 시작·끝 화살표(표 69) → lineShape head/tail
    개체 수가 옮김 기록과 다르면 아무것도 고치지 않는다. 고친 개체 수."""
    import re
    try:
        with open(src, "rb") as f:
            head = f.read(4096)
        from .hml1 import is_hml1, to_hml29
        if not is_hml1(head):
            return 0
        with open(src, "rb") as f:
            to_hml29(f.read(), src)
        extras = list(getattr(to_hml29, "last_extras", []) or [])
    except Exception:
        return 0
    if not any(e.get("level") or e.get("rot") or e.get("grad") or e.get("arrow") or e.get("flip") or e.get("ratio")
               or e.get("bitmap") for e in extras):
        return 0
    try:                                             # 그림 무늬 채우기가 가리킬 그림 항목(엔진은 BINDATA n 을 imagen 으로 싣는다)
        import zipfile
        with zipfile.ZipFile(dst) as z:
            ids = set(re.findall(r'<opf:item id="([^"]+)"', z.read("Contents/content.hpf").decode("utf-8", "ignore")))
    except Exception:
        ids = set()
    start = re.compile(r"<hp:(rect|ellipse|arc|polygon|curve|line|container)\b[^>]*>")
    num = lambda v: ("%d" % v) if float(v).is_integer() else ("%.7g" % v)
    col = lambda c: "#%02X%02X%02X" % (c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF)
    arrow = {1: "ARROW", 2: "SPEAR", 3: "CONCAVE_ARROW", 4: ("FILLED_DIAMOND", "EMPTY_DIAMOND"),
             5: ("FILLED_CIRCLE", "EMPTY_CIRCLE"), 6: ("FILLED_BOX", "EMPTY_BOX")}

    def astyle(v, fill):
        x = arrow.get(v, "NORMAL")
        return x if isinstance(x, str) else x[0 if fill else 1]
    k = [0]

    def fn(n, x):
        found = list(start.finditer(x))
        if len(found) != len(extras) or any(m.group(1) != (e.get("tag") or m.group(1)) for m, e in zip(found, extras)):
            return x
        edits = []          # (시작, 끝, 새 글)
        for i, (m, e) in enumerate(zip(found, extras)):
            lvl = int(e.get("level") or 0)
            rot, grad, arr, flip, ratio = e.get("rot"), e.get("grad"), e.get("arrow"), e.get("flip"), e.get("ratio")
            bmp = e.get("bitmap") if (e.get("bitmap") or {}).get("bin") and f'image{e["bitmap"]["bin"]}' in ids else None
            if not (lvl or rot or grad or arr or flip or ratio or bmp):
                continue
            nxt = found[i + 1].start() if i + 1 < len(found) else len(x)
            tag = m.group(0)
            if lvl:
                tag = re.sub(r'groupLevel="\d+"', f'groupLevel="{lvl}"', tag)
            if ratio and m.group(1) == "rect":
                tag = re.sub(r'ratio="\d+"', f'ratio="{ratio}"', tag) if "ratio=" in tag else tag[:-1] + f' ratio="{ratio}">'
            edits.append((m.start(), m.end(), tag))
            seg_end = nxt if m.group(1) != "container" else nxt
            ri = re.compile(r"<hp:renderingInfo>.*?</hp:renderingInfo>", re.S).search(x, m.end(), seg_end)
            if ri and (lvl or rot):
                tx, ty = (e["abs"] if (lvl and m.group(1) != "container") else (0, 0))
                sx, b, c, sy = 1, 0, 0, 1
                if rot:
                    sx, b, ptx, c, sy, pty = rot
                    tx, ty = tx + ptx, ty + pty
                pair = lambda a, bb, cc, d: (f'<hc:scaMatrix e1="{num(a)}" e2="{num(bb)}" e3="0" e4="{num(cc)}" e5="{num(d)}" e6="0"/>'
                                             '<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>')
                body = (f'<hp:renderingInfo><hc:transMatrix e1="1" e2="0" e3="{num(tx)}" e4="0" e5="1" e6="{num(ty)}"/>'
                        + pair(sx, b, c, sy) + pair(1, 0, 0, 1) * lvl + "</hp:renderingInfo>")
                edits.append((ri.start(), ri.end(), body))
            if m.group(1) == "container":
                continue
            if flip:
                fl = re.compile(r"<hp:flip\b[^>]*/>").search(x, m.end(), nxt)
                new_fl = f'<hp:flip horizontal="{flip[0]}" vertical="{flip[1]}"/>'
                if fl:
                    edits.append((fl.start(), fl.end(), new_fl))
                else:
                    cs = re.compile(r"<hp:curSz\b[^>]*/>").search(x, m.end(), nxt)
                    if cs:
                        edits.append((cs.end(), cs.end(), new_fl))
            if arr:
                ls = re.compile(r"<hp:lineShape\b[^>]*/>").search(x, m.end(), nxt)
                if ls:
                    a_start, a_end = arr
                    t = ls.group(0)
                    for key, val in (("headStyle", astyle(a_start, a_end != 0)), ("tailStyle", astyle(a_end, a_start != 0)),
                                     ("headfill", "1" if a_end else "0"), ("tailfill", "1" if a_start else "0")):
                        t = re.sub(key + r'="[^"]*"', f'{key}="{val}"', t) if key + "=" in t else t.replace("/>", f' {key}="{val}"/>')
                    edits.append((ls.start(), ls.end(), t))
            if bmp:
                # 그림 무늬(표 74): 개체 크기에 맞춰 늘린 그림 채우기, 그림 효과 0 실제·1 회색·2 흑백
                eff = {1: "GRAY_SCALE", 2: "BLACK_WHITE"}.get(bmp.get("effect"), "REAL_PIC")
                g = (f'<hc:fillBrush><hc:imgBrush mode="TOTAL"><hc:img binaryItemIDRef="image{bmp["bin"]}" bright="0"'
                     f' contrast="0" effect="{eff}" alpha="0"/></hc:imgBrush></hc:fillBrush>')
                fb = re.compile(r"<hc:fillBrush>.*?</hc:fillBrush>", re.S).search(x, m.end(), nxt)
                if fb:
                    edits.append((fb.start(), fb.end(), g))
                else:
                    ls = re.compile(r"<hp:lineShape\b[^>]*/>").search(x, m.end(), nxt)
                    if ls:
                        edits.append((ls.end(), ls.end(), g))
                grad = None
            if grad:
                fb = re.compile(r"<hc:fillBrush>.*?</hc:fillBrush>", re.S).search(x, m.end(), nxt)
                if fb:
                    gt = {1: "LINEAR", 2: "RADIAL", 3: "CONICAL", 4: "SQUARE"}.get(grad["type"], "LINEAR")
                    g = (f'<hc:fillBrush><hc:gradation type="{gt}" angle="{grad["angle"]}" centerX="{grad["cx"]}" centerY="{grad["cy"]}"'
                         f' step="{grad["step"] or 255}" colorNum="2" stepCenter="50" alpha="0"><hc:color value="{col(grad["from"])}"/>'
                         f'<hc:color value="{col(grad["to"])}"/></hc:gradation></hc:fillBrush>')
                    edits.append((fb.start(), fb.end(), g))
            k[0] += 1
        if not edits:
            return x
        edits.sort()
        out, last = [], 0
        for a, bb, t in edits:
            if a < last:
                continue
            out.append(x[last:a]); out.append(t); last = bb
        out.append(x[last:])
        return "".join(out)
    _rewrite_parts(dst, fn, names_re=r"Contents/section0\.xml")
    return k[0]
