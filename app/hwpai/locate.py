"""화면(브라우저)에 끌어놓은 파일이 이 컴퓨터의 어디에 있던 것인지 찾는다 — 제자리 교체용.

브라우저는 끌어놓은 파일의 경로를 알려 주지 않는다(이름·크기·수정 시각·내용만 준다). 그래서 화면에 HWP 를
넣으면 변환본을 원래 자리에 둘 수 없었다. 여기서는 이 컴퓨터 안에서 같은 이름·크기·수정 시각의 파일을 찾고,
마지막에 SHA-256 이 받은 사본과 같은지 확인해 「바로 그 파일」일 때만 원래 폴더를 돌려준다.

- 읽기만 한다(목록·크기·시각, 확정 때 해시). 아무것도 쓰지 않는다.
- 찾는 순서: 바탕 화면·다운로드·문서 → 사용자 폴더 → 고정 디스크 → 꽂혀 있는 USB·연결된 네트워크 드라이브. 시스템·프로그램 폴더, hwpai 작업·결과·보관 폴더는 건너뛴다.
- 같은 파일이 두 곳 이상이면 어느 것을 넣었는지 알 수 없으므로 고르지 않는다(모두 알려 준다).
- HWPAI_LOCATE_ROOTS(경로 구분자로 나눔)를 주면 그 폴더들만 찾는다. HWPAI_LOCATE=0 이면 찾지 않는다.
"""
from __future__ import annotations

import collections
import hashlib
import os
import threading
import time

SKIP_NAMES = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "system volume information",
              "appdata", "node_modules", ".git", "__pycache__", "site-packages", "$windows.~bt", "$windows.~ws", "recovery",
              "msocache", "perflogs", "_원본보관", "_검증서", "_격리"}
if os.name != "nt":
    SKIP_NAMES |= {"proc", "sys", "dev", "snap", "lib", "lib64", "bin", "sbin", "boot", "run", "usr", "var", "etc"}
SKIP_SUFFIX = ("_hwpx변환", "_원본보관", "_hwpx", "_가림검토")
MTIME_SLACK_MS = 2500
MAX_HITS = 8


def _sha(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _known_folders() -> list[str]:
    out = []
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

            def g(s):
                import uuid
                u = uuid.UUID(s)
                x = GUID()
                x.a, x.b, x.c = u.time_low, u.time_mid, u.time_hi_version
                for i, v in enumerate(u.bytes[8:]):
                    x.d[i] = v
                return x
            fn = ctypes.windll.shell32.SHGetKnownFolderPath
            fn.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
            for s in ("B4BFCC3A-DB2C-424C-B029-7FE99A87C641",    # 바탕 화면
                      "374DE290-123F-4565-9164-39C4925E467B",    # 다운로드
                      "FDD39AD0-238F-46AF-ADB4-6C85480369C7"):   # 문서
                p = ctypes.c_wchar_p()
                if fn(ctypes.byref(g(s)), 0, None, ctypes.byref(p)) == 0 and p.value:
                    out.append(p.value)
                    ctypes.windll.ole32.CoTaskMemFree(p)
        except Exception:
            pass
    home = os.path.expanduser("~")
    for n in ("Desktop", "Downloads", "Documents", "바탕 화면", "다운로드", "문서"):
        out.append(os.path.join(home, n))
    one = os.environ.get("OneDrive")
    if one:
        out += [one, os.path.join(one, "Desktop"), os.path.join(one, "바탕 화면"), os.path.join(one, "문서"), os.path.join(one, "Documents")]
    out.append(home)
    return out


def _drives(kinds) -> list[str]:
    if os.name != "nt":
        return [p for p in ("/mnt", "/media", "/home") if os.path.isdir(p)] if 3 in kinds else []
    out = []
    try:
        import ctypes
        for c in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            if ctypes.windll.kernel32.GetDriveTypeW(c + ":\\") in kinds:
                out.append(c + ":\\")
    except Exception:
        out = ["C:\\"] if 3 in kinds else []
    return out


def _fixed_drives() -> list[str]:
    return _drives((3,))                 # 고정 디스크


def _other_drives() -> list[str]:
    """이동식(USB)·네트워크 드라이브. 끊긴 네트워크 드라이브는 처음 건드릴 때 십여 초 멈출 수 있어
    고정 디스크를 다 본 뒤에만 본다(목록만 만들고 여기서는 건드리지 않는다)."""
    return _drives((2, 4))


def downloads_dir() -> str:
    """내려받기(다운로드) 폴더. 못 찾으면 사용자 폴더."""
    for p in _known_folders()[:6]:
        if os.path.basename(p.rstrip("\\/")).casefold() in ("downloads", "다운로드") and os.path.isdir(p):
            return p
    k = _known_folders()
    if os.name == "nt" and len(k) > 1 and os.path.isdir(k[1]):
        return k[1]
    return os.path.expanduser("~")


def explorer_folders() -> list[str]:
    """지금 열려 있는 탐색기 창(탭)들의 폴더. 화면에 끌어온 문서는 대개 이 가운데 한 곳에서 온다 —
    디스크를 훑기 전에 여기부터 보면 깊은 폴더도 바로 찾고, 같은 파일이 여러 곳에 있어도 어느 것인지 안다.
    Windows 셸에 묻기만 한다(읽기). 묻지 못하면 빈 목록 — 그때는 디스크를 훑는다."""
    v = os.environ.get("HWPAI_EXPLORER_FOLDERS")
    if v is not None:
        return [x for x in v.split(os.pathsep) if x]
    if os.name != "nt" or os.environ.get("HWPAI_LOCATE_ROOTS"):
        return []
    import subprocess
    ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
          "$s=New-Object -ComObject Shell.Application;"
          "foreach($w in $s.Windows()){try{$p=$w.Document.Folder.Self.Path;if($p){$p}}catch{}}")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, timeout=8,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = []
        for line in r.stdout.decode("utf-8", "replace").splitlines():
            line = line.strip()
            if len(line) > 2 and line[1:3] == ":\\" or line.startswith("\\\\"):
                if line not in out:
                    out.append(line)
        return out
    except Exception:
        return []


def search_roots() -> list[str]:
    v = os.environ.get("HWPAI_LOCATE_ROOTS")
    roots = [x for x in v.split(os.pathsep) if x] if v else _known_folders() + _fixed_drives()
    seen, out = set(), []
    for r in roots:
        try:
            k = os.path.normcase(os.path.realpath(r))
        except OSError:
            continue
        if k not in seen and os.path.isdir(r):
            seen.add(k)
            out.append(os.path.abspath(r))
    return out


class Locator:
    """files: {상대경로: (크기, 수정시각ms)} — 끌어놓은 것들(한 폴더에서 온 것으로 본다).
    top: 폴더 하나를 끌어놓았으면 그 폴더 이름(상대경로는 그 폴더 기준), 아니면 None(상대경로는 놓은 것들의 부모 폴더 기준)."""

    def __init__(self, files: dict, top: str | None, exclude: list[str], cap: float = 120.0):
        self.files = {k.replace("\\", "/"): v for k, v in files.items()}
        self.top = top
        self.exclude = [os.path.normcase(os.path.abspath(x)) for x in exclude if x]
        self.cap = cap
        self.state = "찾는 중"          # 찾는 중 · 찾음 · 여러 곳 · 못 찾음 · 끔
        self.roots: list[str] = []      # 후보 원래 폴더(이름·크기·시각이 맞은 곳)
        self.root: str | None = None    # 확정된 원래 폴더(confirm 뒤)
        self.scanned = 0
        self.seconds = 0.0
        self.via = "디스크 훑기"
        self.windows: list[str] = []
        self.use_mtime = True
        self.searched: list[str] = []
        self._stop = False
        # 닻: 가장 큰 파일(같은 크기가 우연히 겹칠 일이 적다)
        self.anchor = max(self.files, key=lambda r: self.files[r][0])
        self._t = None
        if os.environ.get("HWPAI_LOCATE", "1") == "0":
            self.state = "끔"
        else:
            self._t = threading.Thread(target=self._run, daemon=True)
            self._t.start()

    # ---- 후보 확인(이름·크기·시각만 — 빠르다)
    def _match(self, path: str, size: int, mt: int) -> bool:
        try:
            st = os.stat(path)
        except OSError:
            return False
        if not os.path.isfile(path) or st.st_size != size:
            return False
        return not mt or abs(st.st_mtime * 1000 - mt) <= MTIME_SLACK_MS

    def _root_ok(self, root: str, use_mt: bool = True) -> bool:
        n = 0
        for rel, (size, mt) in self.files.items():
            if not self._match(os.path.join(root, *rel.split("/")), size, mt if use_mt else 0):
                return False
            n += 1
            if n >= 40:   # 큰 폴더는 앞의 40개만 — 확정 때 파일마다 해시를 다시 본다
                break
        return True

    def _run(self):
        t0 = time.time()
        a_parts = self.anchor.split("/")
        a_name = a_parts[-1].casefold()
        a_size, a_mt = self.files[self.anchor]
        up = len(a_parts) - 1
        seen = set()
        hits, loose, hitkeys = [], [], set()
        key = lambda p: os.path.normcase(os.path.abspath(p))
        # ⓪ 열려 있는 탐색기 창의 폴더부터: 그 폴더(폴더를 넣었으면 그 안의 같은 이름 폴더)에 넣은 파일이 그대로 있으면 바로 그곳이다
        self.windows = explorer_folders()
        for use_mt in (True, False):          # 시각까지 맞는 창이 없으면 이름·크기만 맞는 창(확정은 SHA-256)
            for w in self.windows:
                c = w if self.top is None else os.path.join(w, self.top)
                try:
                    if key(c) not in hitkeys and os.path.isdir(c) and self._root_ok(c, use_mt):
                        hitkeys.add(key(c))
                        hits.append(c)
                except OSError:
                    pass
            if hits:
                self.use_mtime = use_mt
                break
        if hits:
            self.roots, self.via = hits, "탐색기 창"
            self.seconds = round(time.time() - t0, 1)
            self.state = "찾음" if len(hits) == 1 else "여러 곳"
            return
        roots = search_roots()
        self.searched = roots
        # 차례로 훑는다: ① 자주 쓰는 폴더(바탕 화면·다운로드·문서)의 바로 아래 ② 그 폴더들을 끝까지 ③ 모든 곳을 얕게(4단계) ④ 모든 곳을 끝까지.
        # 디스크 뿌리 가까이에 둔 문서가 깊은 시스템 폴더 뒤로 밀리지 않게 한다. 한 번 본 폴더는 다시 보지 않는다.
        drives = {key(d) for d in _fixed_drives()}
        home = key(os.path.expanduser("~"))
        quick = [r for r in roots if key(r) not in drives and key(r) != home]
        passes = [(quick, 1), (quick, 99), (roots, 4), (roots, 99)] if not os.environ.get("HWPAI_LOCATE_ROOTS") else [(roots, 99)]
        if not os.environ.get("HWPAI_LOCATE_ROOTS"):
            other = _other_drives()
            if other:
                passes += [(other, 4), (other, 99)]
        for plist, maxdepth in passes:
            if loose and plist is not roots and plist is not quick:
                break                               # 고정 디스크에서 이름·크기가 맞는 것을 찾았으면 USB·네트워크까지 가지 않는다
            q = collections.deque((r, 0) for r in plist)
            cur = set()
            while q and not self._stop and time.time() - t0 < self.cap and len(hits) < MAX_HITS:
                d, depth = q.popleft()
                k = key(d)
                if k in seen or k in cur or any(k == e or k.startswith(e + os.sep) for e in self.exclude):
                    continue
                cur.add(k)
                if maxdepth >= 99:
                    seen.add(k)                    # 끝까지 훑은 폴더는 다음 차례에 다시 보지 않는다
                try:
                    ents = list(os.scandir(d))
                except OSError:
                    continue
                for e in ents:
                    self.scanned += 1
                    try:
                        if e.is_dir(follow_symlinks=False):
                            low = e.name.casefold()
                            if low in SKIP_NAMES or low.startswith(".") or low.endswith(SKIP_SUFFIX) or e.is_symlink():
                                continue
                            if depth + 1 <= maxdepth:
                                q.append((e.path, depth + 1))
                        elif e.name.casefold() == a_name:
                            # 수정 시각까지 맞으면 「딱 맞음」, 이름·크기만 맞으면 「느슨히 맞음」으로 따로 모은다.
                            # 브라우저가 알려 준 시각이 디스크와 어긋나는 경우(일부 네트워크·옛 파일 시스템)에 대비 — 확정은 어느 쪽이든 SHA-256.
                            exact = self._match(e.path, a_size, a_mt)
                            if not exact and not self._match(e.path, a_size, 0):
                                continue
                            root = e.path
                            for _ in range(up + 1):
                                root = os.path.dirname(root)
                            if self.top is not None and os.path.basename(root).casefold() != self.top.casefold():
                                continue
                            rk = key(root)
                            if rk in hitkeys:
                                continue
                            if exact and self._root_ok(root):
                                hitkeys.add(rk)
                                hits.append(root)
                            elif not exact and len(loose) < MAX_HITS and self._root_ok(root, False):
                                hitkeys.add(rk)
                                loose.append(root)
                    except OSError:
                        continue
            if hits:
                break
        if not hits and loose:
            hits, self.use_mtime = loose, False
        self.roots = hits
        self.seconds = round(time.time() - t0, 1)
        self.state = "찾음" if len(hits) == 1 else ("여러 곳" if hits else "못 찾음")

    def wait(self, timeout: float) -> str:
        if self._t:
            self._t.join(timeout)
        return self.state

    def stop(self):
        self._stop = True

    def confirm(self, staged_anchor: str) -> str | None:
        """받은 사본과 SHA-256 이 같은 후보가 정확히 하나일 때만 그 폴더를 돌려준다."""
        if self._t and self._t.is_alive():
            return None
        try:
            want = _sha(staged_anchor)
        except OSError:
            return None
        ok = []
        for r in self.roots:
            try:
                if _sha(os.path.join(r, *self.anchor.split("/"))) == want:
                    ok.append(r)
            except OSError:
                pass
        if len(ok) == 1:
            self.root, self.state = ok[0], "찾음"
        elif len(ok) > 1:
            self.roots, self.state = ok, "여러 곳"
        else:
            self.state = "못 찾음"
        return self.root
