"""hwpai gui — 내 컴퓨터 안(127.0.0.1)에서만 열리는 화면.

  python -m hwpai gui [--port 8765] [--no-browser]

처음 화면 전체가 끌어놓기 자리다. 폴더(하위 폴더 포함)·여러 파일을 놓거나 「폴더 선택」으로 고른다.
브라우저는 실제 경로를 알려 주지 않으므로, 받은 .hwp/.hwpx 만 이 컴퓨터의 작업 폴더
(HWPAI_WORKDIR, 기본 문서\\hwpai_work\\〈폴더 이름〉)에 상대 경로 그대로 복사한 뒤 일괄 변환한다.
결과는 〈작업 폴더〉\\〈폴더 이름〉_hwpx변환. 사용자의 원본 파일은 읽기만 한다.
같은 폴더를 다시 놓으면 크기·수정 시각이 같은 파일은 다시 옮기지 않고, 이관대장으로 이어서 한다.
경로를 직접 고르는 방식(「경로로 고르기」)은 복사 없이 원본 옆 〈원본〉_hwpx변환 에 쓴다.

보안: 127.0.0.1 에만 열고, 접속 열쇠(token)·Host·Origin 이 맞지 않으면 응답하지 않는다.
올리는 경로는 상대 경로만 받고(../·절대 경로·드라이브 문자 거부), 파일 크기·개수·디스크 여유를 먼저 본다.
외부 라이브러리·인터넷 없이 파이썬 표준 http.server 로 돈다.
"""
from __future__ import annotations

import filecmp
import json
import os
import re
import secrets
import shutil
import string
import subprocess
import threading
import time
import urllib.parse
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .batch import SRC_EXT, OLD_EXT, BatchConverter, OUT_SUFFIX, default_out, is_src

STATE = {"job": None, "uploads": {}}
LOCK = threading.Lock()
MAX_FILE_MB = int(os.environ.get("HWPAI_UPLOAD_MAX_MB", "200"))      # 파일 하나 상한
MAX_FILES = int(os.environ.get("HWPAI_UPLOAD_MAX_FILES", "20000"))    # 한 번에 받는 파일 수 상한
POLICY_UI = {"기본": ("review", None), "공개": ("review", "공개"), "엄격": ("pii-strict", None)}
_BAD = re.compile(r'[<>:"|?*\x00-\x1f]')


def work_root() -> str:
    w = os.environ.get("HWPAI_WORKDIR")
    if not w:
        docs = os.path.join(os.path.expanduser("~"), "Documents")
        w = os.path.join(docs if os.path.isdir(docs) else os.path.expanduser("~"), "hwpai_work")
    return os.path.abspath(w)


def show(p: str) -> str:
    """화면에 보일 경로 — 사용자 폴더 앞부분은 「내 폴더」로 줄인다(캡처·화면 공유 때 계정 이름이 덜 드러나게)."""
    h = os.path.expanduser("~")
    return ("내 폴더" + p[len(h):]) if p and h and h != os.sep and p.startswith(h) else p


def safe_name(name: str) -> str:
    """작업 폴더 이름(한 단계) — 위험한 글자는 _ 로."""
    n = _BAD.sub("_", (name or "").replace("/", "_").replace("\\", "_")).strip(" .")
    return n[:80] or "끌어놓은_파일"


_RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)", re.I)


def safe_rel(rel: str) -> str | None:
    """브라우저가 준 상대 경로 → 안전한 상대 경로. 탈출(../)·절대 경로·드라이브·예약 글자·HWP 아님이면 None."""
    if not rel or len(rel) > 400:
        return None
    r = rel.replace("\\", "/")
    if r.startswith("/") or re.match(r"^[A-Za-z]:", r):
        return None
    parts = r.split("/")
    if any(p in ("", ".", "..") or _BAD.search(p) or p != p.rstrip(" .") for p in parts):
        return None
    if any(_RESERVED.match(p) for p in parts):   # 윈도우 장치 이름(CON·NUL·COM1 …)은 확장자가 붙어도 파일이 아니다
        return None
    if not parts[-1].lower().endswith(SRC_EXT + OLD_EXT):
        return None
    return os.path.join(*parts)


def inside(root: str, path: str) -> bool:
    root, path = os.path.realpath(root), os.path.realpath(path)
    return path.startswith(root + os.sep)


class Upload:
    """끌어놓은 파일을 작업 폴더로 옮기는 한 번의 묶음."""

    def __init__(self, name: str, files: list, top: str | None = None, settle: bool = False):
        self.id = uuid.uuid4().hex
        self.settle, self.loc = bool(settle), None
        self.name = safe_name(name)
        self.stage = os.path.join(work_root(), self.name)
        self.out = self.stage + OUT_SUFFIX
        self.man_path = os.path.join(self.stage, ".hwpai_upload.json")
        self.files = {}   # rel → (size, mtime)
        for f in files:
            rel = safe_rel(str(f.get("rel", "")))
            if rel is None:
                raise ValueError(f"받을 수 없는 경로: {f.get('rel')!r}")
            size = int(f.get("size", -1))
            if size < 0 or size > MAX_FILE_MB * 1024 * 1024:
                raise ValueError(f"파일 크기 상한({MAX_FILE_MB}MB) 초과: {f.get('rel')}")
            self.files[rel] = (size, int(f.get("mtime", 0)))
        if not self.files:
            raise ValueError("HWP·HWPX 파일이 없습니다")
        if len(self.files) > MAX_FILES:
            raise ValueError(f"한 번에 {MAX_FILES}개까지 받습니다")
        os.makedirs(self.stage, exist_ok=True)
        need = sum(s for s, _ in self.files.values()) * 3  # 사본 + 변환본 + 여유
        if shutil.disk_usage(self.stage).free < need + 200 * 1024 * 1024:
            raise ValueError("작업 폴더 디스크 여유 공간이 부족합니다")
        try:
            with open(self.man_path, encoding="utf-8") as fh:
                self.manifest = json.load(fh)
        except (OSError, json.JSONDecodeError):
            self.manifest = {}
        self.received = set()
        if self.settle:   # 제자리 교체: 끌어놓은 것이 이 컴퓨터 어디에 있던 것인지 찾는다(읽기만). 화면에 놓는 순간 미리 시작해 둔 것이 있으면 그것을 쓴다
            self.loc = prelocate({r.replace(os.sep, "/"): v for r, v in self.files.items()}, top or None)

    def have(self) -> list[str]:
        """이미 같은 크기·수정 시각으로 받아 둔 파일(다시 옮기지 않는다)."""
        out = []
        for rel, (size, mt) in self.files.items():
            p = os.path.join(self.stage, rel)
            key = rel.replace(os.sep, "/")
            if os.path.isfile(p) and os.path.getsize(p) == size and self.manifest.get(key) == [size, mt]:
                out.append(key)
                self.received.add(rel)
        return out

    def put(self, rel_raw: str, stream, length: int):
        rel = safe_rel(rel_raw)
        if rel is None or rel not in self.files:
            raise ValueError("이 묶음에 없는 파일입니다")
        size, mt = self.files[rel]
        if length != size:
            raise ValueError("크기가 알린 값과 다릅니다")
        dst = os.path.join(self.stage, rel)
        if not inside(self.stage, dst):
            raise ValueError("작업 폴더 밖으로 쓸 수 없습니다")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = dst + ".part"
        left = length
        with open(tmp, "wb") as fh:
            while left > 0:
                b = stream.read(min(left, 1 << 20))
                if not b:
                    break
                fh.write(b)
                left -= len(b)
        if left:
            os.remove(tmp)
            raise ValueError("전송이 끊겼습니다")
        os.replace(tmp, dst)
        with LOCK:
            self.received.add(rel)
            self.manifest[rel.replace(os.sep, "/")] = [size, mt]
            with open(self.man_path, "w", encoding="utf-8") as fh:
                json.dump(self.manifest, fh, ensure_ascii=False)


def prelocate(files: dict, top):
    """같은 묶음(파일 이름·크기·시각)을 이미 찾고 있으면 그 찾기를 돌려주고, 아니면 새로 시작한다."""
    from .locate import Locator
    sig = (top, tuple(sorted((k, tuple(v)) for k, v in files.items())))
    with LOCK:
        old = STATE.get("preloc")
        if old and old[0] == sig:
            return old[1]
        if old:
            old[1].stop()
        loc = Locator(files, top, [work_root()])
        STATE["preloc"] = (sig, loc)
        return loc


def _settle_js() -> str:
    """웹판과 같은 제자리 교체 코드(File System Access) — 끌어놓은 폴더에 브라우저가 직접 쓴다."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "settle_web.js"), encoding="utf-8") as fh:
            return fh.read().replace("</script", "<\\/script")
    except OSError:
        return ""


class Job:
    def __init__(self, src, out, jobs, policy="기본", only=None, dropped=False, settle=None, place=None):
        self.src, self.out, self.jobs, self.only, self.dropped = src, out, jobs, only, dropped
        self.place_up = place   # 끌어놓기 묶음(Upload) — 원래 자리를 찾아 제자리 교체할 때
        self.place = None       # 그 결과(화면에 보여 줌)
        self.place_root = ""
        self.phase = ""
        self.settle = settle   # Settler 또는 None — 변환 뒤 제자리 교체·원본 보관(선택 기능)
        self.policy = policy if policy in POLICY_UI else "기본"
        self.done = self.total = 0
        self.rows: list[dict] = []
        self.status = "실행 중"
        self.stats = None
        self.error = ""
        self.started = time.time()
        threading.Thread(target=self.run, daemon=True).start()

    def on_row(self, done, total, row):
        with LOCK:
            if done is not None:
                self.done = done
            self.total = total
            self.rows.append({k: row.get(k, "") for k in ("원본", "상태", "판정", "검증점수", "판정_이유", "검증서", "변환_소요ms", "제자리교체",
                                                       "원본_SHA256", "변환본_SHA256", "변환본")})

    def run(self):
        try:
            # 화면에서도 명령줄과 같은 개인정보 게이트를 쓴다. 화면의 보안등급 선택이 정책을 정한다
            # (기본=pii · 공개=모든 파일 「공개」 지정 · 엄격=pii-strict). 등급 파일: HWPAI_GRADE_FILE
            from . import grade as _grade
            pol, default = POLICY_UI[self.policy]
            pol = os.environ.get("HWPAI_GRADE_POLICY", pol) if self.policy == "기본" else pol
            gf = os.environ.get("HWPAI_GRADE_FILE")
            gate = _grade.Gate(grades=_grade.load_grades(gf), default=default, exception=None, mode="gui",
                               logdir=self.out, policy=pol)
            _grade.set_active(gate, tool="gui")
            bc = BatchConverter(self.src, self.out, jobs=self.jobs, log=lambda *a, **k: None, on_row=self.on_row,
                                gate=gate, only=self.only, settle=self.settle)
            self.stats = bc.run()
            if self.place_up is not None and self.place_up.loc is not None:
                self.phase = "원래 자리를 찾는 중"
                try:
                    self._place(self.place_up.loc)
                except Exception as e:   # 제자리 교체가 안 돼도 변환 결과는 그대로다
                    self.place = {"state": "오류", "done": 0, "why": {f"{type(e).__name__}: {e}"[:120]: 1}}
                self.phase = ""
            self.status = "완료"
        except Exception as e:
            self.status, self.error = "오류", f"{type(e).__name__}: {e}"


def _job_place(self, loc):
    """끌어놓은 문서의 원래 폴더를 찾았으면(해시로 확인) 검증 통과 문서를 그 자리에 .hwpx 로 두고 원본은 그 폴더 안 「_원본보관」으로.
    「확인 필요」 문서는 .hwpx 를 옆에 두기만 한다(원본 그대로). 내용이 같은 사본이 여러 폴더에 있으면 그 폴더 모두에 둔다."""
    loc.wait(90)
    loc.stop()
    loc.wait(5)
    loc.confirm(os.path.join(self.src, *loc.anchor.split("/")))
    roots = [loc.root] if loc.root else (list(loc.roots) if loc.state == "여러 곳" else [])
    self.place_root = roots[0] if roots else ""
    info = {"state": loc.state, "root": show(roots[0]) if roots else "", "roots": [show(r) for r in roots[:5]],
            "done": 0, "beside": 0, "many": len(roots) > 1, "why": {}, "rows": {}, "scanned": loc.scanned, "seconds": loc.seconds, "searched": [show(r) for r in loc.searched[:8]]}
    info["via"] = loc.via
    if not roots:
        # 원래 자리를 찾지 못함(USB 를 뽑았거나 다른 컴퓨터·압축 파일에서 바로 끌어온 경우): 결과 폴더에만 두지 않고
        # 눈에 띄는 다운로드 폴더의 「HWPX_변환결과」에 변환본을 모아 두고 화면에서 바로 열 수 있게 한다.
        try:
            from .locate import downloads_dir
            dest = os.path.join(downloads_dir(), "HWPX_변환결과")
            n = 0
            with LOCK:
                rows = list(self.rows)
            for row in rows:
                if row.get("상태") != "변환완료" or str(row.get("판정")).upper() not in ("PASS", "WARN") or not row.get("변환본"):
                    continue
                src = os.path.join(self.out, row["변환본"])
                dst = os.path.join(dest, row["변환본"])
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                base, ext = os.path.splitext(dst)
                k = 2
                while os.path.exists(dst) and not filecmp.cmp(src, dst, shallow=False):
                    dst = f"{base} ({k}){ext}"
                    k += 1
                if not os.path.exists(dst):
                    shutil.copyfile(src, dst)
                n += 1
            if n:
                info["fallback"], info["fallback_n"] = show(dest), n
                self.place_root = dest
        except OSError as e:
            info["why"][f"다운로드 폴더에 두지 못함: {type(e).__name__}"] = 1
    from .settle import Settler
    many = len(roots) > 1   # 내용이 같은 사본이 여러 폴더에 있으면 어느 것을 넣었는지 알 수 없다 — 원본은 옮기지 않고 .hwpx 만 옆에 둔다
    for root in roots:
        st = (Settler(os.path.join(root, "_원본보관"), keep_days=30, log=lambda *a, **k: None, verdicts=(), beside=("PASS", "WARN")) if many
              else Settler(os.path.join(root, "_원본보관"), keep_days=30, log=lambda *a, **k: None, beside=("WARN",)))
        with LOCK:
            rows = list(self.rows)
        for row in rows:
            if row.get("상태") != "변환완료":
                continue
            r = st.settle(root, row["원본"], self.out, row)
            msg = r.get("제자리교체", "")
            if not msg:
                continue
            key = row["원본"].replace(os.sep, "/")
            if many and msg.startswith("옆에 둠"):
                msg = r["제자리교체"] = "옆에 둠 — 같은 파일이 여러 폴더에 있어 원본은 그대로"
            if root == roots[0] or msg == "완료":
                with LOCK:
                    row.update(r)
                info["rows"][key] = msg
            if msg == "완료":
                info["done"] += 1
            elif msg.startswith("옆에 둠"):
                info["beside"] += 1
            else:
                k = msg.split("(")[0].strip()[:60]
                info["why"][k] = info["why"].get(k, 0) + 1
    self.place = info


Job._place = _job_place


def _drives():
    if os.name == "nt":
        return [f"{d}:\\" for d in string.ascii_uppercase if os.path.exists(f"{d}:\\")]
    return ["/"]


def _scan_preview(p: str) -> dict:
    n = size = skip = 0
    dirs = set()
    for dp, dns, fns in os.walk(p):
        dns[:] = [d for d in dns if not d.startswith(".")]
        for f in fns:
            if is_src(os.path.join(dp, f)):
                n += 1
                size += os.path.getsize(os.path.join(dp, f))
                dirs.add(os.path.relpath(dp, p))
            elif not f.startswith("."):
                skip += 1
    dirs.discard(".")
    return {"hwp": n, "bytes": size, "subdirs": len(dirs), "skipped": skip}


def _open_path(path: str) -> bool:
    if os.environ.get("HWPAI_NO_OPEN"):
        return False
    try:
        if os.name == "nt":
            os.startfile(path)  # noqa: S606 — 이번 작업의 결과 폴더·대장만 연다
            return True
        opener = shutil.which("xdg-open") or shutil.which("open")
        if opener:
            subprocess.Popen([opener, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    except Exception:
        pass
    return False


class Handler(BaseHTTPRequestHandler):
    token = ""
    port = 0

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        b = body if isinstance(body, bytes) else (json.dumps(body, ensure_ascii=False) if not isinstance(body, str) else body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(b)

    def _ok(self, q):
        hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        if self.headers.get("Host") not in hosts:
            return False
        org = self.headers.get("Origin")
        if org and org not in {"http://" + h for h in hosts}:
            return False
        return secrets.compare_digest(q.get("t", [""])[0], self.token)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if not self._ok(q):
            return self._send(403, {"오류": "접속 열쇠가 맞지 않습니다. 명령창에 나온 주소로 여세요."})
        if u.path == "/":
            return self._send(200, PAGE.replace("__TOKEN__", self.token).replace("__WORK__", show(work_root()))
                              .replace("/*__SETTLE_JS__*/", _settle_js()),
                              "text/html; charset=utf-8")
        if u.path == "/api/ls":
            p = q.get("p", [""])[0]
            if not p:
                return self._send(200, {"path": "", "dirs": _drives(), "hwp": 0})
            try:
                ents = sorted(os.scandir(p), key=lambda e: e.name)
                dirs = [e.name for e in ents if e.is_dir() and not e.name.startswith(".")]
                files = [e.name for e in ents if e.is_file() and is_src(os.path.join(p, e.name))]
                return self._send(200, {"path": os.path.abspath(p), "parent": os.path.dirname(os.path.abspath(p)),
                                        "dirs": dirs[:500], "hwp": len(files), "files": files[:500]})
            except OSError as e:
                return self._send(400, {"오류": str(e)})
        if u.path == "/api/preview":
            p = q.get("p", [""])[0]
            if not os.path.isdir(p):
                return self._send(400, {"오류": "폴더가 없습니다"})
            return self._send(200, {**_scan_preview(p), "out": default_out(p)})
        if u.path == "/api/autowatch":   # 폴더 자동 변환 — 등록 목록·상태
            from . import autowatch as AW
            return self._send(200, AW.status())
        if u.path == "/api/purge":   # 기한 지난 보관 원본 미리보기(아무것도 지우지 않음)
            a = q.get("p", [""])[0]
            if not os.path.isfile(os.path.join(a, "보관대장.csv")):
                return self._send(400, {"오류": "그 폴더에 보관대장.csv 가 없습니다"})
            from .settle import Settler
            r = Settler(a).purge(dry_run=True)
            return self._send(200, {k: r[k] for k in ("대상", "삭제", "보류", "아직")} | {"내역": r["내역"][:200]})
        if u.path == "/api/result":   # 끌어놓기 제자리 교체: 브라우저가 원본 폴더에 쓸 변환본(.hwpx)을 받아 간다
            j = STATE["job"]
            rel = q.get("rel", [""])[0]
            if not j or not j.dropped or not rel.lower().endswith(".hwpx"):
                return self._send(404, {"오류": "없음"})
            p = os.path.join(j.out, rel.replace("/", os.sep))
            if not inside(j.out, p) or not os.path.isfile(p):
                return self._send(404, {"오류": "없음"})
            with open(p, "rb") as fh:
                return self._send(200, fh.read(), "application/octet-stream")
        if u.path == "/api/status":
            j = STATE["job"]
            if not j:
                return self._send(200, {"status": "대기"})
            since = int(q.get("since", ["0"])[0] or 0)
            with LOCK:
                return self._send(200, {"status": j.status, "done": j.done, "total": j.total, "rows": j.rows[since:],
                                        "nrows": len(j.rows), "out": j.out, "out_show": show(j.out), "stats": j.stats, "error": j.error,
                                        "elapsed": round(time.time() - j.started, 1), "policy": j.policy,
                                        "dropped": j.dropped, "phase": j.phase, "place": j.place})
        if u.path == "/api/locate":   # 끌어놓은 것의 원래 자리를 찾았는지(변환 시작 전에 화면이 묻는다)
            up = STATE["uploads"].get(q.get("id", [""])[0])
            if not up or up.loc is None:
                return self._send(200, {"state": "끔"})
            return self._send(200, {"state": up.loc.state, "n": len(up.loc.roots), "scanned": up.loc.scanned})
        if u.path == "/sens":
            j = STATE["job"]
            if not j:
                return self._send(404, {"오류": "작업이 없습니다"})
            from . import sens
            from .sens_view import render_review_html
            store = sens.Store(j.out)
            files = [os.path.join(j.src, r) for r in j.only] if j.only else sens._files(j.src)
            docs = []
            for f in files:
                st = sens.scan_file(f, store)
                if st["state"] is None or not st["items"]:
                    continue
                rec = store.load(st["sha256"]) or {}
                decs = {r["key"]: r["decision"] for r in rec.get("items", []) if r.get("decision")}
                docs.append({"name": os.path.relpath(f, j.src) if os.path.isdir(j.src) else os.path.basename(f), "sha256": st["sha256"],
                             "text": st["text"], "items": st["items"], "decisions": decs, "policy": rec.get("policy")})
            return self._send(200, render_review_html(docs, reviewer=sens._whoami(), api=f"/api/sens/save?t={self.token}"),
                              "text/html; charset=utf-8")
        if u.path == "/api/review":
            from . import review as rv
            try:
                return self._send(200, rv._load(q.get("p", [""])[0]))
            except Exception as e:
                return self._send(400, {"오류": str(e)})
        if u.path == "/api/audit":
            j = STATE["job"]
            rel = q.get("p", [""])[0]
            if not j or not rel:
                return self._send(404, {"오류": "없음"})
            full = os.path.abspath(os.path.join(j.out, rel))
            if not full.startswith(os.path.abspath(j.out) + os.sep) or not full.endswith(".md") or not os.path.isfile(full):
                return self._send(404, {"오류": "검증서가 없습니다"})
            with open(full, encoding="utf-8") as f:
                return self._send(200, {"md": f.read()})
        return self._send(404, {"오류": "없음"})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if not self._ok(q):
            return self._send(403, {"오류": "접속 열쇠 불일치"})
        n = int(self.headers.get("Content-Length") or 0)
        if u.path == "/api/upload/file":   # 본문은 파일 바이트 그대로
            up = STATE["uploads"].get(q.get("id", [""])[0])
            if not up:
                return self._send(404, {"오류": "올리기 묶음이 없습니다"})
            try:
                up.put(q.get("rel", [""])[0], self.rfile, n)
            except ValueError as e:
                self.close_connection = True
                return self._send(400, {"오류": str(e)})
            return self._send(200, {"ok": True, "received": len(up.received)})
        if n > 8 * 1024 * 1024:
            return self._send(413, {"오류": "요청이 너무 큽니다"})
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, {"오류": "요청 형식"})
        if u.path == "/api/locate/start":   # 화면에 놓는 순간: 원래 자리 찾기를 미리 시작한다(읽기만, 아무것도 바꾸지 않는다)
            try:
                files = {}
                for f in (data.get("files") or [])[:MAX_FILES]:
                    rel = safe_rel(str(f.get("rel", "")))
                    if rel is not None:
                        files[rel.replace(os.sep, "/")] = (int(f.get("size", -1)), int(f.get("mtime", 0)))
                if files:
                    prelocate(files, data.get("top") or None)
            except (ValueError, TypeError, OSError):
                pass
            return self._send(200, {"ok": True})
        if u.path == "/api/upload/begin":
            j = STATE["job"]
            if j and j.status == "실행 중":
                return self._send(409, {"오류": "이미 변환 중입니다"})
            try:
                up = Upload(data.get("name", ""), data.get("files") or [], top=data.get("top"), settle=bool(data.get("settle")))
            except (ValueError, OSError) as e:
                return self._send(400, {"오류": str(e)})
            STATE["uploads"] = {up.id: up}
            return self._send(200, {"id": up.id, "have": up.have(), "stage": up.stage, "out": up.out, "out_show": show(up.out)})
        if u.path == "/api/open":
            j = STATE["job"]
            if not j:
                return self._send(404, {"오류": "작업이 없습니다"})
            what = data.get("what")
            target = {"out": j.out, "ledger": os.path.join(j.out, "이관대장.xlsx"),
                      "summary": os.path.join(j.out, "요약.md"), "place": getattr(j, "place_root", "") or ""}.get(what)
            if not target or not os.path.exists(target):
                return self._send(404, {"오류": "아직 만들어지지 않았습니다"})
            return self._send(200, {"path": show(target), "opened": _open_path(target)})
        if u.path == "/api/export":
            j = STATE["job"]
            if not j:
                return self._send(404, {"오류": "작업이 없습니다"})
            from . import grade
            from .export import export_many
            ai = bool(data.get("ai"))
            outd = os.path.join(j.out, "내보내기_AI폴더" if ai else "내보내기")
            saved = grade.active()
            grade.set_active(grade.Gate(default=None, mode="cli", policy="review", logdir=j.out), tool="export")
            try:
                srcs = [os.path.join(j.src, r) for r in j.only] if j.only else [j.src]
                r = export_many(srcs, outd, ("md", "json", "chunks"), ai, log=lambda *a, **k: None)
            finally:
                grade.set_active(saved, tool="export")
            msg = f"{r['written']}개 문서를 Markdown·JSON·청크로 내보냈습니다." + (f" 확인 대기 {r['waiting']}개는 쓰지 않았습니다(민감정보 확인 후 다시 내보내세요)." if r["waiting"] else "")
            return self._send(200, {"msg": msg, "out": outd, "written": r["written"], "waiting": r["waiting"], "failed": r["failed"], "opened": _open_path(outd)})
        if u.path == "/api/sens/save":
            j = STATE["job"]
            if not j:
                return self._send(404, {"오류": "작업이 없습니다"})
            from . import sens
            store = sens.Store(j.out)
            files = [os.path.join(j.src, r) for r in j.only] if j.only else sens._files(j.src)
            n = sens.apply_decisions(store, data, {sens.sha256_file(f): f for f in files})
            return self._send(200, {"msg": f"{n}개 문서의 확인 결과를 저장했습니다. 이 문서들은 AI 질의에 쓸 수 있는지 다시 판정됩니다."})
        if u.path.startswith("/api/review/"):
            from . import review as rv
            try:
                pth = data.get("path", "")
                if u.path == "/api/review/make":
                    msg = rv.make(data.get("doc", ""))
                    base = os.path.splitext(os.path.basename(data.get("doc", "")))[0]
                    rpath = os.path.join(os.path.dirname(os.path.abspath(data.get("doc", ""))) + "_가림검토", base, "검토.json")
                    return self._send(200, {"msg": msg, "path": rpath})
                elif u.path == "/api/review/decide":
                    msg = rv.decide(pth, data.get("ids"), data.get("decision"), data.get("all"))
                elif u.path == "/api/review/add":
                    msg = rv.add(pth, data.get("text", ""), data.get("kind", "기타"))
                elif u.path == "/api/review/apply":
                    msg = rv.apply(pth, data.get("by", ""))
                else:
                    return self._send(404, {"오류": "없음"})
                return self._send(200, {"msg": msg})
            except SystemExit as e:
                return self._send(400, {"오류": str(e)})
            except Exception as e:
                return self._send(400, {"오류": f"{type(e).__name__}: {e}"})
        if u.path == "/api/autowatch":   # 폴더 자동 변환 — 등록·빼기·끄기·켜기
            from . import autowatch as AW
            op = data.get("op", "")
            try:
                if op == "add":
                    p = data.get("path", "")
                    if p == "place":
                        p = getattr(STATE.get("job"), "place_root", "") or ""
                    kd = data.get("keep_days", 30)
                    AW.add(p, keep_days=(int(kd) or None) if kd is not None else 30, settle=bool(data.get("settle", True)),
                           autostart=bool(data.get("autostart", True)))
                    AW.start()
                elif op == "remove":
                    AW.remove(data.get("path", ""))
                elif op == "off":
                    AW.off()
                elif op == "on":
                    AW.on()
                else:
                    return self._send(400, {"오류": "알 수 없는 요청"})
            except SystemExit as e:
                return self._send(400, {"오류": str(e)})
            return self._send(200, AW.status())
        if u.path == "/api/purge":   # 실제 삭제 — 화면에서 확인을 거친 뒤에만 호출된다
            a = data.get("archive", "")
            if not os.path.isfile(os.path.join(a, "보관대장.csv")):
                return self._send(400, {"오류": "그 폴더에 보관대장.csv 가 없습니다"})
            from .settle import Settler
            r = Settler(a).purge(dry_run=False)
            return self._send(200, {k: r[k] for k in ("대상", "삭제", "보류", "아직")} | {"내역": r["내역"][:200]})
        if u.path == "/api/start":
            j = STATE["job"]
            if j and j.status == "실행 중":
                return self._send(409, {"오류": "이미 변환 중입니다"})
            jobs = max(1, min(8, int(data.get("jobs", 2) or 2)))
            policy = data.get("policy", "기본")
            if data.get("upload"):   # 끌어놓기: 작업 폴더로 받은 파일만 변환
                up = STATE["uploads"].get(data["upload"])
                if not up:
                    return self._send(404, {"오류": "올리기 묶음이 없습니다"})
                missing = [r for r in up.files if r not in up.received]
                if missing:
                    return self._send(400, {"오류": f"아직 받지 못한 파일 {len(missing)}개"})
                STATE["job"] = Job(up.stage, up.out, jobs, policy, only=list(up.files), dropped=True, place=up if up.settle else None)
                return self._send(200, {"out": up.out, "out_show": show(up.out)})
            src = os.path.abspath(data.get("src", ""))
            if not os.path.isdir(src):
                return self._send(400, {"오류": "원본 폴더가 없습니다"})
            out = os.path.abspath(data.get("out") or default_out(src))
            if out == src or out.startswith(src + os.sep):
                return self._send(400, {"오류": "결과 폴더는 원본 폴더 밖이어야 합니다(원본 불변)"})
            settle = None
            st = data.get("settle")
            if st and st.get("on"):   # 선택 기능: 변환 뒤 제자리 교체 + 원본 보관(+기한 뒤 삭제)
                from .batch import outside_out
                from .settle import Settler
                arc = os.path.abspath(st.get("archive") or outside_out(src, "_원본보관"))
                if arc == src or arc.startswith(src + os.sep) or src.startswith(arc + os.sep):
                    return self._send(400, {"오류": "보관 폴더는 원본 폴더 밖이어야 합니다(서로 포함하면 안 됨)"})
                try:
                    kd = int(st.get("keep_days") if st.get("keep_days") not in (None, "") else 30) or None   # 비우면 30일, 0=무기한
                except (TypeError, ValueError):
                    return self._send(400, {"오류": "보관 기간(일)은 숫자여야 합니다"})
                settle = Settler(arc, keep_days=kd, beside=("WARN",))
            STATE["job"] = Job(src, out, jobs, policy, settle=settle)
            return self._send(200, {"out": out, **({"archive": settle.archive, "keep_days": settle.keep_days} if settle else {})})
        return self._send(404, {"오류": "없음"})


class _Server(ThreadingHTTPServer):
    """Windows 는 SO_REUSEADDR 이면 이미 열린 화면과 같은 번호에 또 묶인다 — 그러면 새 화면의 요청이 옛 화면으로 가서
    「접속 열쇠 불일치」가 난다(화면을 두 번 띄운 경우). 혼자만 쓰게 묶어, 번호가 쓰이고 있으면 실패하게 한다."""
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            import socket
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except (OSError, AttributeError):
                pass
        super().server_bind()


def serve(port: int = 8765, open_browser: bool = True):
    Handler.token = secrets.token_urlsafe(16)
    try:
        srv = _Server(("127.0.0.1", port), Handler)
    except OSError:   # 그 번호를 다른 프로그램(또는 이미 열린 화면)이 쓰면 빈 번호로 연다
        srv = _Server(("127.0.0.1", 0), Handler)
    Handler.port = srv.server_address[1]
    url = f"http://127.0.0.1:{srv.server_address[1]}/?t={Handler.token}"
    print(f"HWP AI 어댑터 화면: {url}\n(이 컴퓨터에서만 열립니다. 끝내려면 이 창에서 Ctrl+C)")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return srv


PAGE = r"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>HWP AI 어댑터</title><style>
:root{--bg:#fff;--fg:#1f2328;--mut:#6b7280;--line:#e6e8ec;--acc:#03c75a;--acc2:#02b150;--soft:#f4f6f8;
--pass:#dff5e6;--pass-f:#17794a;--warn:#fff1c7;--warn-f:#8a5b00;--fail:#fde0e0;--fail-f:#b42318;--gray:#eceef2;--gray-f:#475467}
*{box-sizing:border-box}
html,body{height:100%;margin:0}
body{font:14px/1.5 "Malgun Gothic","맑은 고딕",system-ui,sans-serif;background:var(--bg);color:var(--fg);overflow:hidden}
.screen{display:none;height:100vh;flex-direction:column}
.screen.on{display:flex}
/* top bar */
.top{display:flex;align-items:center;gap:12px;padding:12px 20px;border-bottom:1px solid var(--line);min-height:56px}
.top .back{background:none;color:var(--fg);border:0;font-size:22px;padding:2px 8px;border-radius:8px;cursor:pointer;line-height:1}
.top .back:hover{background:var(--soft)}
.top .ttl{font-weight:800;font-size:17px}
.top .logo{font-weight:900;color:var(--acc);margin-right:2px}
.top .sp{flex:1}
/* home */
#home{align-items:center;justify-content:center;padding:24px;gap:0}
.hero{text-align:center;margin-bottom:26px}
.hero .big{font-size:44px;font-weight:900;letter-spacing:-1px;color:var(--fg)}
.hero .big b{color:var(--acc)}
.hero p{margin:8px 0 0;color:var(--mut);font-size:15px}
.start{display:flex;align-items:center;justify-content:space-between;width:min(560px,92vw);padding:18px 22px;border:1px solid var(--line);border-radius:999px;box-shadow:0 1px 6px rgba(0,0,0,.08);cursor:pointer;background:#fff;font-size:16px;color:var(--mut);font-family:inherit;text-align:left}
.start:hover{box-shadow:0 2px 12px rgba(0,0,0,.14)}
.start b{color:var(--acc);font-weight:800}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;width:min(640px,92vw);margin-top:34px}
.tile{border:0;background:none;cursor:pointer;text-align:center;font-family:inherit;color:var(--fg);padding:14px 6px;border-radius:16px}
.tile:hover{background:var(--soft)}
.tile .ic{width:64px;height:64px;margin:0 auto 10px;border-radius:20px;display:grid;place-items:center;font-size:28px;background:#eefbf3}
.tile .nm{font-weight:800;font-size:15px}
.tile .st{font-size:12px;color:var(--mut);margin-top:3px;min-height:18px}
.tile .st.hot{color:var(--acc2);font-weight:700}
.foot{position:absolute;bottom:14px;left:0;right:0;text-align:center;color:var(--mut);font-size:12px}
/* work area */
.work{flex:1;min-height:0;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:16px;padding:16px 20px;overflow:hidden}
.pane{min-height:0;display:flex;flex-direction:column;border:1px solid var(--line);border-radius:14px;overflow:hidden}
.pane .h{padding:12px 16px;border-bottom:1px solid var(--line);font-weight:800;display:flex;align-items:center;gap:8px}
.pane .b{padding:14px 16px;flex:1;min-height:0;display:flex;flex-direction:column;gap:10px;overflow:hidden}
.num{display:inline-grid;place-items:center;width:22px;height:22px;border-radius:50%;background:var(--acc);color:#fff;font-size:12px;font-weight:800}
.path{display:flex;gap:8px;align-items:center}
input[type=text],select{width:100%;padding:10px 12px;border:1px solid var(--line);border-radius:10px;font:inherit;background:#fbfcfe;min-width:0}
input[type=text]:focus,select:focus{outline:none;border-color:var(--acc);box-shadow:0 0 0 3px #d9f7e5}
button{white-space:nowrap;background:var(--acc);color:#fff;border:0;border-radius:10px;padding:10px 16px;font:inherit;font-weight:700;cursor:pointer}
button:hover{background:var(--acc2)}
button.sub{background:#fff;color:#02823b;border:1px solid #cfeee0}button.sub:hover{background:#f1faf5}
button.big{padding:14px 20px;font-size:15px;border-radius:14px}
.mut{color:var(--mut);font-size:12.5px}
.list{flex:1;min-height:0;overflow:auto;border:1px solid var(--line);border-radius:10px}
.list .it{padding:9px 12px;cursor:pointer;border-bottom:1px solid #f1f3f6;display:flex;gap:8px;align-items:center}
.list .it:last-child{border-bottom:0}
.list .it:hover{background:#f1faf5}
.list .it.sel{background:#e3f7ec;font-weight:700}
.list .empty{padding:24px;text-align:center;color:var(--mut)}
.bar{height:10px;background:var(--gray);border-radius:999px;overflow:hidden}
.bar i{display:block;height:100%;background:linear-gradient(90deg,var(--acc2),var(--acc));width:0;transition:width .3s}
.chips{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.chips span{display:block;padding:12px 8px;border-radius:12px;text-align:center;font-weight:800;font-size:22px}
.chips span::before{content:attr(data-k);display:block;font-size:12px;font-weight:600;opacity:.85;margin-bottom:2px}
.chips .pass{background:var(--pass);color:var(--pass-f)}.chips .warn{background:var(--warn);color:var(--warn-f)}.chips .fail{background:var(--fail);color:var(--fail-f)}.chips .gray{background:var(--gray);color:var(--gray-f)}
.filters{display:flex;gap:8px;flex-wrap:wrap}
.filters button{background:#fff;color:var(--fg);border:1px solid var(--line)}
.filters button.on{background:var(--fg);color:#fff;border-color:var(--fg)}
table{width:100%;border-collapse:separate;border-spacing:0;font-size:13px}
th,td{border-bottom:1px solid #eef1f6;padding:9px 10px;text-align:left;vertical-align:top}
th{background:#fafbfc;position:sticky;top:0;color:var(--mut);font-weight:700;font-size:12.5px;z-index:1}
td.v{font-weight:800}
.md{padding:6px 10px;line-height:1.7}.md h2,.md h3,.md h4{margin:18px 0 8px}.md table{border-collapse:collapse;width:100%;margin:8px 0}.md th,.md td{border:1px solid #d9dde3;padding:8px 10px;text-align:left;vertical-align:top}.md th{background:#f3f5f8}.md code{background:#eef1f5;padding:1px 5px;border-radius:4px}.md hr{margin:22px 0;border:0;border-top:2px solid #d9dde3}
tr.PASS td.v{color:var(--pass-f)}tr.WARN td.v{color:var(--warn-f)}tr.FAIL td.v{color:var(--fail-f)}tr.GRAY td.v{color:var(--gray-f)}
tbody tr{cursor:pointer}tbody tr:hover{background:#f8fdf9}
.tbox{flex:1;min-height:0;overflow:auto;border:1px solid var(--line);border-radius:12px}
pre{flex:1;min-height:0;margin:0;white-space:pre-wrap;font:13px/1.65 Consolas,"Malgun Gothic",monospace;background:#fbfcfe;border:1px solid var(--line);padding:16px;border-radius:12px;overflow:auto}
.steps{display:flex;gap:8px;flex-wrap:wrap}
.steps span{padding:6px 12px;border-radius:999px;background:var(--soft);font-size:12.5px;color:var(--mut);font-weight:700}
.steps span.on{background:#e3f7ec;color:#02823b}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.guide{display:grid;gap:12px;overflow:auto}
.guide div{border:1px solid var(--line);border-radius:14px;padding:16px 18px}
.guide h3{margin:0 0 6px;font-size:15px}
.guide p{margin:0;color:#374151}
.msg{font-size:13px;min-height:18px}
.ok{color:#02823b}.bad{color:#b42318}
.dropwrap{flex:1;overflow:auto;display:flex;flex-direction:column;align-items:center;padding:18px 20px 28px;gap:16px}
.drop{width:min(860px,94vw);min-height:230px;border:3px dashed #9fdcb9;border-radius:24px;background:#f6fdf9;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;text-align:center;padding:24px;cursor:pointer;transition:background .15s,border-color .15s}
.drop:hover{background:#eefbf3}
.drop .dz-ic{font-size:54px;line-height:1}
.drop .dz-t{font-size:26px;font-weight:900;letter-spacing:-.5px}
.drop .dz-s{font-size:15px;color:var(--mut)}
body.dragging .drop{background:#dff5e8;border-color:var(--acc)}
#overlay{display:none;position:fixed;inset:0;background:rgba(3,199,90,.12);border:6px solid var(--acc);z-index:50;align-items:center;justify-content:center;font-size:30px;font-weight:900;color:#02823b;pointer-events:none}
body.dragging #overlay{display:flex}
#overlay span{background:#fff;padding:20px 34px;border-radius:20px;box-shadow:0 6px 30px rgba(0,0,0,.15)}
.panel{width:min(860px,94vw);display:flex;flex-direction:column;gap:12px}
.seg{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:15px}
.seg label{display:flex;align-items:center;gap:6px;padding:9px 14px;border:1px solid var(--line);border-radius:999px;cursor:pointer;font-weight:700}
.seg input{accent-color:var(--acc);width:18px;height:18px}
.seg label:has(input:checked){background:#e3f7ec;border-color:#8fdcae;color:#02823b}
.pv{font-size:17px;padding:14px 18px;border-radius:14px;background:var(--soft);display:none}
.pv b{font-size:20px}
.acts{display:flex;gap:12px;flex-wrap:wrap}
.acts button{font-size:18px;padding:16px 26px;border-radius:14px}
.acts button:disabled{background:#c9d2cc;cursor:not-allowed}
#lprog{font-size:16px;font-weight:700}
.live{max-height:340px;overflow:auto;border:1px solid var(--line);border-radius:12px;display:none}
.live td{font-size:14px}
.links{display:flex;gap:16px;font-size:14px}
.links a{color:var(--mut);text-decoration:none;font-weight:700;cursor:pointer}.links a:hover{color:var(--acc2)}
.big-note{font-size:14px;color:var(--mut)}
@media(max-width:820px){body{overflow:auto}.screen{height:auto;min-height:100vh}.work{grid-template-columns:1fr;overflow:visible}.pane{min-height:340px}.tiles{grid-template-columns:repeat(2,1fr)}.hero .big{font-size:34px}.chips{grid-template-columns:repeat(2,1fr)}.foot{position:static;padding:20px}}
/* 큰 글씨(남녀노소 누구나): --k 배율 — 글자 크기 단추(크게 1.25·더 크게 1.5·아주 크게 1.8)로 바꾼다 */
:root{--k:1.25}
body{font-size:calc(14px*var(--k))}
.top{min-height:calc(56px*var(--k))}
.top .back{font-size:calc(26px*var(--k));padding:4px 14px}
.top .ttl{font-size:calc(17px*var(--k))}
.hero .big{font-size:calc(44px*var(--k))}.hero p{font-size:calc(15px*var(--k))}
.start{font-size:calc(16px*var(--k));padding:calc(18px*var(--k)) calc(22px*var(--k))}
.tile .ic{width:calc(64px*var(--k));height:calc(64px*var(--k));font-size:calc(28px*var(--k))}
.tile .nm{font-size:calc(15px*var(--k))}.tile .st{font-size:calc(12px*var(--k))}
.num{width:calc(22px*var(--k));height:calc(22px*var(--k));font-size:calc(12px*var(--k))}
input[type=text],select{font-size:calc(14px*var(--k));padding:calc(10px*var(--k)) calc(12px*var(--k));min-height:calc(44px*var(--k))}
button{font-size:calc(14px*var(--k));padding:calc(10px*var(--k)) calc(18px*var(--k));min-height:calc(44px*var(--k))}
button.big{font-size:calc(15px*var(--k));padding:calc(14px*var(--k)) calc(22px*var(--k))}
.mut{font-size:calc(12.5px*var(--k))}
.msg{font-size:calc(13px*var(--k))}
.list .it{padding:calc(9px*var(--k)) calc(12px*var(--k))}
table{font-size:calc(13px*var(--k))}th{font-size:calc(12.5px*var(--k))}
.steps span{font-size:calc(12.5px*var(--k))}
.guide h3{font-size:calc(15px*var(--k))}.guide p{font-size:calc(14px*var(--k))}
.chips span{font-size:calc(22px*var(--k))}.chips span::before{font-size:calc(12px*var(--k))}
.drop .dz-ic{font-size:calc(54px*var(--k))}.drop .dz-t{font-size:calc(26px*var(--k))}.drop .dz-s{font-size:calc(15px*var(--k))}
.seg{font-size:calc(15px*var(--k))}.seg label{padding:calc(9px*var(--k)) calc(14px*var(--k))}.seg input{width:calc(18px*var(--k));height:calc(18px*var(--k))}
.pv{font-size:calc(17px*var(--k))}.pv b{font-size:calc(20px*var(--k))}
.acts button{font-size:calc(18px*var(--k));padding:calc(16px*var(--k)) calc(26px*var(--k))}
#lprog{font-size:calc(16px*var(--k))}.live td{font-size:calc(14px*var(--k))}
.links{font-size:calc(14px*var(--k))}.big-note{font-size:calc(14px*var(--k))}
.foot{font-size:calc(12px*var(--k))}
#fsz{position:fixed;right:16px;top:8px;z-index:60;display:flex;gap:6px;align-items:center;background:#fff;border:2px solid var(--acc);border-radius:999px;padding:4px 8px;box-shadow:0 2px 10px rgba(0,0,0,.15)}
#fsz span{font-size:14px;font-weight:800;color:#02823b;padding:0 4px}
#fsz button{min-height:0;padding:6px 12px;font-size:15px;border-radius:999px;background:#fff;color:#02823b;border:1px solid #cfeee0}
#fsz button.on{background:var(--acc);color:#fff}
@media(max-width:820px){:root{--k:1.2}}
.top{padding-right:300px}
#fsz{padding:2px 6px}#fsz button{padding:4px 10px;font-size:14px}
@media(max-width:820px){.top{padding-right:20px;padding-top:56px}}

/* 구글·네이버 첫 화면 꼴 */
#home{flex-direction:column;align-items:stretch;justify-content:flex-start;padding:0}
#home .top{border:0}
.gwrap{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:safe center;padding:0 20px 24px;gap:18px;overflow:auto}
#home .foot{position:static;padding:10px 0 14px}
.glogo{font-size:calc(52px*var(--k));font-weight:900;letter-spacing:-1.5px;line-height:1.1}.glogo .logo{color:var(--acc)}
.gsub{color:var(--mut);font-size:calc(15px*var(--k));margin-top:-8px;text-align:center}
.gbox{display:flex;align-items:center;gap:14px;width:min(680px,94vw);padding:calc(16px*var(--k)) calc(24px*var(--k));border:1px solid #dfe1e5;border-radius:999px;box-shadow:0 1px 6px rgba(32,33,36,.2);background:#fff;cursor:pointer;font-size:calc(16px*var(--k));color:var(--mut)}
.gbox:hover,.gbox:focus{box-shadow:0 2px 12px rgba(32,33,36,.3);outline:none}
.gbox .gtxt{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.gbox.has .gtxt{color:var(--fg);font-weight:700}
.gic{font-size:calc(20px*var(--k))}
body.dragging .gbox{border-color:var(--acc);box-shadow:0 0 0 4px #d9f7e5}
.gbtns{display:flex;gap:12px;justify-content:center;flex-wrap:wrap}
.gb{background:#f8f9fa;color:#3c4043;border:1px solid #f8f9fa;border-radius:8px;padding:calc(10px*var(--k)) calc(18px*var(--k));font-weight:600}
.gb:hover{border-color:#dadce0;box-shadow:0 1px 1px rgba(0,0,0,.1);background:#f8f9fa}
.gb:disabled{color:#a0a4a8;cursor:not-allowed;box-shadow:none;border-color:#f8f9fa}
.gb.pri{background:var(--acc);color:#fff;border-color:var(--acc)}.gb.pri:hover{background:var(--acc2)}
.gbtns.wrap{max-width:760px}
#home .pv{display:none;background:none;padding:0;text-align:center;font-size:calc(15px*var(--k));color:var(--mut)}
#home .more{font-size:calc(13px*var(--k));color:var(--mut)}#home .more summary{cursor:pointer;text-align:center}
#home .more .seg{margin-top:8px;justify-content:center}
.run{display:none;width:min(720px,94vw);flex-direction:column;align-items:center;gap:10px}
body.running .run,body.finished .run{display:flex}
body.running .gbox,body.running #acts1,body.running #gset,body.running #pv,body.finished .gbox,body.finished #acts1,body.finished #gset,body.finished #pv{display:none!important}
body.running .glogo,body.finished .glogo{font-size:calc(30px*var(--k))}body.running .gsub,body.finished .gsub{display:none}
.phase{font-size:calc(16px*var(--k));font-weight:700;color:var(--mut)}
.pct{font-size:calc(84px*var(--k));font-weight:900;letter-spacing:-3px;line-height:1;color:var(--fg);font-variant-numeric:tabular-nums}
body.finished .pct{color:var(--acc2)}
.bar.big{width:100%;height:14px}
.bar.big i{background:linear-gradient(90deg,var(--acc2),var(--acc),var(--acc2));background-size:200% 100%}
body.running .bar.big i{animation:flow 1.4s linear infinite}
@keyframes flow{to{background-position:-200% 0}}
.meta{display:flex;flex-wrap:wrap;gap:6px 22px;justify-content:center;font-size:calc(15px*var(--k));color:var(--fg);font-weight:700;font-variant-numeric:tabular-nums}
.meta span:empty{display:none}
.cur{font-size:calc(13px*var(--k));color:var(--mut);max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-height:1.4em}
.run .chips{width:100%}
.run .live{display:none;width:100%;max-height:min(260px,28vh)}
body.running .run .live,body.finished .run .live{display:block}
body.finished .run .live{max-height:14vh}
</style></head><body>
<div id="fsz" role="group" aria-label="글자 크기"><span>글자</span><button type="button" data-k="1.25" onclick="fsz(1.25)">크게</button><button type="button" data-k="1.5" onclick="fsz(1.5)">더 크게</button><button type="button" data-k="1.8" onclick="fsz(1.8)">아주 크게</button></div>
<script>function fsz(k){document.documentElement.style.setProperty("--k",k);try{localStorage.setItem("hwpai.k",k)}catch(e){}document.querySelectorAll("#fsz button").forEach(b=>b.classList.toggle("on",+b.dataset.k===+k))}
(function(){let k=1.25;try{k=+localStorage.getItem("hwpai.k")||1.25}catch(e){}fsz(k)})()</script>

<!-- 처음 화면 = 끌어놓기 -->
<div id="overlay"><span>놓으면 HWP 목록을 만듭니다</span></div>
<div class="screen on" id="home">
  <div class="top"><span class="sp"></span>
    <nav class="links"><a onclick="go('results')">결과 표</a><a onclick="go('convert')">폴더 지정</a><a onclick="go('auto')">자동 변환</a><a onclick="go('review')">가림 검토</a><a onclick="go('help')">사용법</a></nav></div>
  <div class="gwrap" id="gwrap">
    <div class="glogo"><span class="logo">HWP</span> AI 어댑터</div>
    <div class="gsub">HWP를 AI가 바로 읽고 HWPX로 바꾸는 어댑터</div>
    <div class="gbox" id="drop" onclick="document.getElementById('pick').click()" role="button" tabindex="0">
      <span class="gic">📂</span><span class="gtxt" id="gtxt">HWP 파일이나 폴더를 끌어놓으세요 (누르면 폴더를 고릅니다)</span><span class="gic">⌕</span></div>
    <input type="file" id="pick" webkitdirectory directory multiple style="display:none">
    <div class="pv" id="pv"></div>
    <div class="gbtns" id="acts1"><button class="gb" onclick="document.getElementById('pick').click()">폴더 선택</button><button class="gb" id="go" onclick="dropStart()" disabled>변환 시작</button></div>
    <div class="seg" id="hst" style="display:none;justify-content:center"><label><input type="checkbox" id="hst-on" checked> 변환 뒤 원래 자리에 .hwpx 두기 — 원본(.hwp·.hml 등)은 그 폴더 안 「_원본보관」으로 옮김(지우지 않음)</label></div>
    <details class="more" id="gset"><summary>설정</summary><div class="seg"><b>개인정보 처리</b>
        <label><input type="radio" name="pol" value="기본" checked>기본</label>
        <label><input type="radio" name="pol" value="공개">공개 자료</label>
        <label><input type="radio" name="pol" value="엄격">엄격</label></div></details>
    <div class="run" id="run">
      <div class="phase" id="phase">준비 중</div>
      <div class="pct" id="bigpct">0%</div>
      <div class="bar big"><i id="lbar"></i></div>
      <div class="meta"><span id="m-cnt">–</span><span id="m-eta">남은 시간 계산 중</span><span id="m-spd"></span><span id="m-el"></span></div>
      <div class="cur" id="m-cur"></div>
      <div class="chips" id="lchips"></div>
      <div class="live" id="live"><table><thead><tr><th>파일</th><th>결과</th><th>설명</th></tr></thead><tbody id="ltb"></tbody></table></div>
    </div>
    <div id="lprog" class="mut" style="text-align:center"></div>
    <div class="gbtns wrap" id="acts2" style="display:none"><button class="gb pri" id="placebtn" style="display:none" onclick="openIt('place')">.hwpx 가 생긴 폴더 열기</button><button class="gb pri" onclick="openIt('out')">결과 폴더 열기</button><button class="gb" id="autobtn" style="display:none" onclick="awAdd('place')">이 폴더 자동 변환 켜기</button><button class="gb" onclick="openIt('ledger')">이관대장 열기</button><button class="gb" id="failbtn" onclick="toggleFail()">문제 있는 것만 보기</button><button class="gb" id="sensbtn" onclick="window.open('/sens?t='+T,'_blank')">개인정보 확인</button><button class="gb" onclick="exportIt(false)">AI용 글 내보내기</button><button class="gb" onclick="exportIt(true)">AI 폴더용 내보내기</button><button class="gb" onclick="homeReset()">새로 시작</button></div>
    <div class="big-note" id="lout" style="text-align:center"></div>
  </div>
  <div class="foot">이 컴퓨터 안에서만 처리합니다 · 넣은 문서가 있던 자리에 같은 이름의 .hwpx 를 두고, 원본은 그 폴더의 「_원본보관」으로 옮깁니다(지우지 않음)</div>
</div>

<!-- 변환 -->
<div class="screen" id="convert">
  <div class="top"><button class="back" onclick="go('home')" aria-label="처음으로">‹</button><span class="ttl"><span class="logo">HWP</span>변환</span><span class="sp"></span><span class="mut" id="cv-orig"></span></div>
  <div class="work">
    <div class="pane">
      <div class="h"><span class="num">1</span>원본 폴더 고르기</div>
      <div class="b">
        <div class="path"><input id="src" type="text" placeholder="폴더를 누르거나 경로를 적으세요"><button class="sub" onclick="ls('cv', document.getElementById('src').value)">열기</button></div>
        <div class="row"><button class="sub" onclick="up('cv')">위 폴더</button><button class="sub" onclick="useHere()">이 폴더 선택</button><button class="sub" onclick="awAdd(cur.cv)">이 폴더 자동 변환</button><span class="mut" id="cv-n"></span></div>
        <div class="list" id="cv-list"></div>
      </div>
    </div>
    <div class="pane">
      <div class="h"><span class="num">2</span>변환 시작</div>
      <div class="b">
        <div class="mut">결과 폴더</div><div class="mut" id="cv-pv"></div>
        <input id="out" type="text">
        <div class="seg"><b>보안등급</b><label><input type="radio" name="pol2" value="기본" checked>기본</label><label><input type="radio" name="pol2" value="공개">공개 자료</label><label><input type="radio" name="pol2" value="엄격">엄격</label></div>
        <div style="display:flex;flex-direction:column;align-items:flex-start;gap:6px;margin:8px 0"><div class="seg"><label><input type="checkbox" id="st-on" checked onchange="stToggle()"> 변환 뒤 제자리 교체</label></div>
          <div id="st-box" style="display:block;width:100%"><div class="mut">보관 폴더</div><input id="st-arc" type="text">
          <div class="row"><span class="mut">보관 기간</span><select id="st-days" style="width:auto"><option value="30" selected>30일</option><option value="90">3개월</option><option value="180">6개월</option><option value="0">계속 보관</option></select></div></div></div>
        <div class="row"><span class="mut">동시에</span><input id="jobs" type="text" value="2" style="width:70px"><button class="big" onclick="start()">변환 시작</button></div>
        <div class="bar"><i id="bar"></i></div>
        <div class="row"><span id="prog" class="mut">대기</span></div>
        <div class="chips" id="chips"></div>
        <div class="mut" id="outs"></div>
        <div class="row"><button class="sub" onclick="go('results')">결과 자세히 보기 →</button></div>
        <details style="margin-top:8px"><summary class="mut">보관 원본 정리 (기한 지난 .hwp 삭제)</summary>
          <div class="path"><input id="pg-arc" type="text" placeholder="보관 폴더 경로(안에 보관대장.csv)"><button class="sub" onclick="pgPreview()">미리보기</button></div>
          <div class="mut" id="pg-out"></div><div class="row"><button class="sub" id="pg-do" style="display:none" onclick="pgRun()">기한 지난 원본 삭제 실행</button></div></details>
      </div>
    </div>
  </div>
</div>

<!-- 결과 -->
<div class="screen" id="results">
  <div class="top"><button class="back" onclick="go('home')" aria-label="처음으로">‹</button><span class="ttl">결과</span><span class="sp"></span><span class="mut" id="rs-sum"></span></div>
  <div class="work" style="grid-template-columns:minmax(0,1fr)">
    <div class="pane">
      <div class="b" style="flex:1">
        <div class="filters" id="filters">
          <button class="on" data-f="전체">전체</button><button data-f="PASS">정상 변환</button><button data-f="WARN">확인 필요</button><button data-f="실패">변환 실패</button>
        </div>
        <div class="tbox"><table><thead><tr><th>파일</th><th>진행</th><th>결과</th><th>설명</th></tr></thead><tbody id="tb"><tr><td colspan="4" class="mut" style="text-align:center;padding:30px">아직 변환 결과가 없습니다. 변환을 먼저 시작하세요.</td></tr></tbody></table></div>
        
      </div>
    </div>
  </div>
</div>

<!-- 검증서 -->
<div class="screen" id="audit">
  <div class="top"><button class="back" onclick="back()" aria-label="뒤로">‹</button><span class="ttl">검증서</span><span class="sp"></span><span class="mut" id="au-name"></span></div>
  <div class="work" style="grid-template-columns:minmax(0,1fr)"><div id="auditbox" class="md">검증서를 불러오는 중…</div></div>
</div>

<!-- 가림 검토 -->
<div class="screen" id="review">
  <div class="top"><button class="back" onclick="go('home')" aria-label="처음으로">‹</button><span class="ttl">개인정보 가림 검토</span><span class="sp"></span></div>
  <div class="work">
    <div class="pane">
      <div class="h"><span class="num">1</span>문서 고르기</div>
      <div class="b">
        <div class="path"><input id="rsrc" type="text" placeholder="폴더를 누르거나 경로를 적으세요"><button class="sub" onclick="ls('rv', document.getElementById('rsrc').value)">열기</button></div>
        <div class="row"><button class="sub" onclick="up('rv')">위 폴더</button><span class="mut" id="rv-n"></span></div>
        <div class="list" id="rv-list"></div>
        <div class="row"><span class="mut">검토할 문서:</span><b id="rdoc">아직 없음</b></div>
        <div class="row"><button class="big" onclick="rMake()">검토 목록 만들기</button><span class="msg" id="rmsg"></span></div>
      </div>
    </div>
    <div class="pane">
      <div class="h"><span class="num">2</span>후보 확인 · 확정<span class="mut" id="rcount" style="margin-left:auto;font-weight:600"></span></div>
      <div class="b">
        <div class="row"><button class="sub" onclick="rAll('가림')">모두 가림</button><button class="sub" onclick="rAll('남김')">모두 남김</button></div>
        <div class="tbox"><table><thead><tr><th style="width:44px">번호</th><th>종류</th><th>글자</th><th>횟수</th><th>주변 글</th><th style="width:150px">결정</th></tr></thead><tbody id="rtb"><tr><td colspan="6" class="mut" style="text-align:center;padding:24px">검토 목록이 여기에 나옵니다</td></tr></tbody></table></div>
        <div class="row"><span class="mut">놓친 항목 추가:</span><input id="addtext" type="text" placeholder="원문 글자 그대로" style="flex:2;min-width:160px"><select id="addkind" style="width:auto"><option>성명</option><option>전화</option><option>이메일</option><option>주소</option><option>주민등록번호</option><option>계좌번호</option><option>기타</option></select><button onclick="rAdd()">추가</button></div>
        <div class="row" style="padding-top:10px;border-top:1px solid var(--line)"><span class="mut">확정자 이름:</span><input id="by" type="text" style="width:160px"><button onclick="rApply()">확정본 만들기</button><span class="msg" id="rmsg2"></span></div>
      </div>
    </div>
  </div>
</div>

<!-- 사용법 -->
<div class="screen" id="auto">
  <div class="top"><button class="back" onclick="go('home')" aria-label="처음으로">‹</button><span class="ttl">폴더 자동 변환</span><span class="sp"></span><span class="mut" id="aw-st"></span></div>
  <div class="work" style="grid-template-columns:minmax(0,1fr)">
    <div class="pane"><div class="b">
      <p style="font-size:1.05em;margin:0 0 10px">등록한 폴더에 HWP 가 들어오면 저절로 HWPX 로 바꾸고 검증합니다. 창을 닫아도, 컴퓨터를 다시 켜도 계속됩니다.</p>
      <div class="path"><input id="aw-path" type="text" placeholder="지켜볼 폴더 경로 (예: D:\받은문서)"><button class="big" onclick="awAdd(document.getElementById('aw-path').value)">등록</button></div>
      <div class="row"><span class="mut">보관 기간</span><select id="aw-days" style="width:auto"><option value="30" selected>30일</option><option value="90">3개월</option><option value="180">6개월</option><option value="0">계속 보관</option></select>
        <label class="mut"><input type="checkbox" id="aw-settle" checked> 원래 자리에 .hwpx 두기(원본은 폴더 옆 「_원본보관」)</label></div>
      <div class="list" id="aw-list" style="margin-top:10px"></div>
      <div class="row" style="margin-top:12px"><label style="font-weight:700"><input type="checkbox" id="aw-boot" onchange="awBoot(this.checked)"> 컴퓨터를 켤 때마다 자동으로 시작</label></div>
      <div class="mut" id="aw-msg" style="margin-top:6px"></div>
    </div></div>
  </div>
</div>

<div class="screen" id="help">
  <div class="top"><button class="back" onclick="go('home')" aria-label="처음으로">‹</button><span class="ttl">사용법</span></div>
  <div class="work" style="grid-template-columns:minmax(0,1fr)">
    <div class="guide" style="overflow:auto">
      <div><h3>① 끌어놓기</h3><p>처음 화면에 HWP 폴더(하위 폴더 포함)나 파일 여러 개를 끌어다 놓고 「변환 시작」. 끌어놓기가 안 되는 브라우저는 「폴더 선택」. 받은 HWP·HWPX만 작업 폴더로 복사해 변환하고, 결과는 「〈폴더〉_hwpx변환」에 생깁니다. 같은 폴더를 다시 놓으면 끝난 파일은 건너뛰고 이어서 합니다.</p></div><div><h3>보안등급</h3><p>기본: 등급이 없는 문서에서 휴대전화·주민번호·계좌·이메일·성명 표기가 나오면 변환은 하고 이관대장에 「확인 필요」로 적습니다. 사람이 변환 뒤 「개인정보 확인」 단추의 화면에서 확인하기 전에는 AI(질의·MCP·AI용 내보내기)로 보내지 않습니다. 공개 자료: 사람이 공개 자료라고 판단한 묶음 — 개인정보 점검을 하지 않습니다. 엄격: 개인정보 꼴(유선·070 번호 포함)이 나오면 변환하지 않습니다.</p></div><div><h3>경로로 고르기</h3><p>복사 없이 원본 옆 「원본폴더_hwpx변환」에 쓰려면 첫 화면 위쪽 「폴더 지정」에서 폴더를 골라 「이 폴더 선택」 → 「변환 시작」.</p></div>
      <div><h3>② 결과</h3><p>「정상 변환」은 그대로 쓰셔도 됩니다. 「확인 필요」는 한번 열어 보세요. 「변환 실패」는 쓰지 마세요. 줄을 누르면 자세히 볼 수 있습니다.</p></div>
      <div><h3>③ 가림 검토</h3><p>주민번호·전화·이메일 등 후보를 사람이 「가림/남김」으로 정합니다. 놓친 글자는 직접 추가할 수 있고, 확정본은 확정자 이름을 적어야 만들어집니다.</p></div>
      <div><h3>탐색기에서 바로</h3><p>폴더나 파일을 hwpai.bat 아이콘 위에 놓으면 화면 없이 바로 변환하고, 끝나면 결과 폴더와 요약을 엽니다.</p></div>
    </div>
  </div>
</div>

<script>
const T="__TOKEN__";
const api=(p,o)=>fetch(p+(p.includes("?")?"&":"?")+"t="+T,o).then(r=>r.json());
const enc=encodeURIComponent;
function esc(s){return String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]))}
const SCREENS=["home","convert","results","audit","review","auto","help"];
let hist=["home"];
function awDraw(d){
 if(d["오류"]){document.getElementById("aw-msg").textContent=d["오류"];return}
 document.getElementById("aw-st").textContent=d["도는중"]?"● 지켜보는 중":"○ 멈춤";
 document.getElementById("aw-boot").checked=!!d["시작등록"];
 const L=document.getElementById("aw-list");L.innerHTML="";
 if(!d["폴더"].length){L.innerHTML='<div class="mut">등록한 폴더가 없습니다.</div>';return}
 for(const f of d["폴더"]){const r=(d["최근"]||{})[f.path]||{};const el=document.createElement("div");el.className="row";
  el.innerHTML=`<b style="flex:1;word-break:break-all"></b><span class="mut"></span><button class="sub">빼기</button>`;
  el.children[0].textContent=f.path;el.children[1].textContent=`${r["상태"]||"대기"} · 처리 ${r["처리합계"]||0}건`;
  el.children[2].onclick=()=>api("/api/autowatch",{method:"POST",body:JSON.stringify({op:"remove",path:f.path})}).then(awDraw);L.appendChild(el)}}
function awLoad(){api("/api/autowatch").then(awDraw)}
function awAdd(p){if(!p){alert("폴더를 먼저 고르세요");return}
 const body={op:"add",path:p,keep_days:+(document.getElementById("aw-days")||{value:30}).value,settle:(document.getElementById("aw-settle")||{checked:true}).checked};
 api("/api/autowatch",{method:"POST",body:JSON.stringify(body)}).then(d=>{if(d["오류"]){alert(d["오류"]);return}
  go("auto");awDraw(d);document.getElementById("aw-msg").textContent="등록했습니다. 지금부터 이 폴더에 들어오는 HWP 는 저절로 HWPX 로 바뀝니다. 이 화면과 창은 닫아도 됩니다."})}
function awBoot(on){api("/api/autowatch",{method:"POST",body:JSON.stringify({op:on?"on":"off"})}).then(d=>{awDraw(d);
 document.getElementById("aw-msg").textContent=on?"컴퓨터를 켤 때마다 자동으로 시작합니다.":"자동 변환을 껐습니다(등록한 폴더 목록은 남겨 둠 — 다시 켜면 그대로)."})}
function go(s,push=true){SCREENS.forEach(x=>document.getElementById(x).classList.toggle("on",x===s));
 if(s==="auto")awLoad();
 if(push&&hist[hist.length-1]!==s)hist.push(s);
 if(s==="results")drawResults();
 if(s==="convert"&&!cur.cv)ls("cv","");
 if(s==="review"&&!cur.rv)ls("rv","");
 
 window.scrollTo(0,0)}
function back(){hist.pop();const prev=hist[hist.length-1]||"home";hist.pop();go(prev)}

/* 폴더 탐색 (변환·가림 검토 두 곳에서 같이 쓴다) */
const cur={cv:"",rv:""},par={cv:"",rv:""};
const SEP=p=>p.includes("\\")?"\\":"/";
function join(d,n){if(!d)return n;return d.replace(/[\\/]$/,"")+SEP(d)+n}
function ls(pre,p){api("/api/ls?p="+enc(p||"")).then(d=>{
 if(d["오류"]){alert(d["오류"]);return}
 cur[pre]=d.path||"";par[pre]=d.parent||"";
 const inp=document.getElementById(pre==="cv"?"src":"rsrc");inp.value=cur[pre];
 document.getElementById(pre+"-n").textContent=cur[pre]?("HWP·HWPX "+d.hwp+"개"):"드라이브";
 const list=document.getElementById(pre+"-list");
 const dirs=(d.dirs||[]).map(n=>`<div class="it" data-d="${esc(n)}">📁 ${esc(n)}</div>`).join("");
 const files=pre==="rv"?(d.files||[]).map(n=>`<div class="it" data-f="${esc(n)}">📄 ${esc(n)}</div>`).join(""):"";
 list.innerHTML=(dirs+files)||'<div class="empty">폴더가 비어 있습니다</div>';
});}
function up(pre){if(par[pre]&&par[pre]!==cur[pre])ls(pre,par[pre]);else ls(pre,"")}
function clickList(e,pre){const t=e.target.closest(".it");if(!t)return;
 if(t.dataset.d!==undefined)return ls(pre,join(cur[pre],t.dataset.d));
 if(t.dataset.f!==undefined){document.querySelectorAll("#rv-list .it").forEach(x=>x.classList.remove("sel"));t.classList.add("sel");
  rDoc=join(cur.rv,t.dataset.f);document.getElementById("rdoc").textContent=t.dataset.f;rShow("「검토 목록 만들기」를 누르세요",true)}}
document.getElementById("cv-list").onclick=e=>clickList(e,"cv");
document.getElementById("rv-list").onclick=e=>clickList(e,"rv");
function useHere(){document.getElementById("src").value=cur.cv;api("/api/preview?p="+enc(cur.cv)).then(d=>{document.getElementById("cv-pv").textContent=d["오류"]?"":`HWP·HWPX ${d.hwp}개 · ${mb(d.bytes)} · 하위 폴더 ${d.subdirs}개 · 건너뜀 ${d.skipped}개 → ${d.out}`})}
const pol=n=>(document.querySelector(`input[name=${n}]:checked`)||{}).value||"기본";
function mb(b){return b>=1048576?(b/1048576).toFixed(1)+"MB":Math.max(1,Math.round(b/1024))+"KB"}

/* 변환 */
function stToggle(){const on=document.getElementById("st-on").checked;document.getElementById("st-box").style.display=on?"block":"none";
 document.getElementById("cv-orig").textContent=on?"검증 통과한 문서는 원본을 보관 폴더로 옮깁니다":"원본은 바꾸지 않습니다"}
function start(){const on=document.getElementById("st-on").checked;
 if(on&&!confirm("제자리 교체를 켰습니다.\n잘 바뀐 문서는 원래 자리에 .hwpx 가 생기고, 원본은 보관 폴더로 옮겨집니다(지워지지 않습니다).\n계속할까요?"))return;
 api("/api/start",{method:"POST",body:JSON.stringify({src:document.getElementById("src").value,out:document.getElementById("out").value,jobs:+document.getElementById("jobs").value||2,policy:pol("pol2"),
  settle:{on:on,archive:document.getElementById("st-arc").value,keep_days:document.getElementById("st-days").value}})})
 .then(d=>{if(d["오류"]){alert(d["오류"]);return}document.getElementById("outs").textContent="결과 폴더: "+d.out+(d.archive?" · 원본 보관: "+d.archive+(d.keep_days?" ("+d.keep_days+"일 뒤 삭제 대상)":" (삭제 안 함)"):"");
  if(d.archive)document.getElementById("pg-arc").value=d.archive;rows=[];poll()})}
function pgShow(d){const o=document.getElementById("pg-out");if(d["오류"]){o.textContent=d["오류"];document.getElementById("pg-do").style.display="none";return}
 o.textContent=`기한 지난 ${d["대상"]}건 — 삭제 ${d["삭제"]} · 보류 ${d["보류"]} · 기한 전 ${d["아직"]}`+(d["내역"]||[]).slice(0,8).map(x=>"\n  "+x[1]+": "+x[0]+(x[2]?" — "+x[2]:"")).join("");o.style.whiteSpace="pre-wrap"}
function pgPreview(){api("/api/purge?p="+enc(document.getElementById("pg-arc").value)).then(d=>{pgShow(d);document.getElementById("pg-do").style.display=(!d["오류"]&&d["삭제"])?"inline-block":"none"})}
function pgRun(){const a=document.getElementById("pg-arc").value;if(!confirm("기한이 지난 보관 원본(.hwp)을 지웁니다. 되돌릴 수 없습니다.\n미리보기에서 본 항목만 지워지며, 해시가 어긋난 것은 건너뜁니다. 실행할까요?"))return;
 api("/api/purge",{method:"POST",body:JSON.stringify({archive:a})}).then(d=>{pgShow(d);document.getElementById("pg-do").style.display="none"})}
function cls(r){return ["변환실패","격리","건너뜀","등급차단"].includes(r["상태"])&&!r["판정"]?"GRAY":(r["판정"]||"GRAY")}
let rows=[],filt="전체",poller=null;
function rowsFiltered(){return rows.filter(r=>{
 if(filt==="전체")return true;
 if(filt==="실패")return ["변환실패","격리"].includes(r["상태"])||r["판정"]==="FAIL";
 return r["판정"]===filt})}
function vw(v){return {PASS:"✔ 정상 변환",WARN:"▲ 확인 필요",FAIL:"✖ 변환 실패"}[v]||esc(v||"")}
function drawResults(){
 const body=rowsFiltered();
 document.getElementById("rs-sum").textContent=rows.length?`전체 ${rows.length}개`:"";
 document.getElementById("tb").innerHTML=body.length?body.map(r=>`<tr class="${cls(r)}" data-a="${esc(r["검증서"])}"><td>${esc(r["원본"])}</td><td>${esc(r["상태"])}</td><td class="v">${vw(r["판정"])}</td><td>${esc((r["판정_이유"]||"").slice(0,160))}${r["제자리교체"]?'<br><span class="mut">제자리 교체: '+esc(r["제자리교체"])+'</span>':""}</td></tr>`).join("")
  :'<tr><td colspan="4" class="mut" style="text-align:center;padding:30px">해당하는 결과가 없습니다</td></tr>';
}
document.getElementById("filters").onclick=e=>{const b=e.target.closest("button");if(!b)return;filt=b.dataset.f;
 document.querySelectorAll("#filters button").forEach(x=>x.classList.toggle("on",x===b));drawResults()};
document.getElementById("tb").onclick=e=>{const tr=e.target.closest("tr");if(!tr||!tr.dataset.a)return;
 const a=tr.dataset.a;document.getElementById("au-name").textContent=tr.cells[0].textContent;
 if(!a.endsWith(".md")){document.getElementById("auditbox").textContent="검증서가 없습니다(변환하지 않았거나 격리된 파일)";go("audit");return}
 go("audit");
 api("/api/audit?p="+enc(a)).then(d=>{const b=document.getElementById("auditbox");if(d.md)b.innerHTML=mdh(d.md);else b.textContent=d["오류"]})};
function mdh(t){const e=x=>String(x).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
 const il=x=>e(x).replace(/\*\*(.+?)\*\*/g,"<b>$1</b>").replace(/`([^`]+)`/g,"<code>$1</code>");
 const L=t.split("\n");let o=[],i=0,ul=false,ol=false;const close=()=>{if(ul){o.push("</ul>");ul=false}if(ol){o.push("</ol>");ol=false}};
 while(i<L.length){const l=L[i];
  if(/^\|.*\|\s*$/.test(l)&&i+1<L.length&&/^\|[\s:|-]+\|\s*$/.test(L[i+1])){close();const cells=r=>r.trim().replace(/^\||\|$/g,"").split(/(?<!\\)\|/).map(c=>c.trim().replace(/\\\|/g,"|"));
   o.push("<table><thead><tr>"+cells(l).map(c=>"<th>"+il(c)+"</th>").join("")+"</tr></thead><tbody>");i+=2;
   while(i<L.length&&/^\|.*\|\s*$/.test(L[i])){o.push("<tr>"+cells(L[i]).map(c=>"<td>"+il(c)+"</td>").join("")+"</tr>");i++}o.push("</tbody></table>");continue}
  let m;if(m=l.match(/^(#{1,4})\s+(.*)$/)){close();o.push("<h"+(m[1].length+1)+">"+il(m[2])+"</h"+(m[1].length+1)+">")}
  else if(m=l.match(/^\s*-\s+(.*)$/)){if(!ul){close();o.push("<ul>");ul=true}o.push("<li>"+il(m[1])+"</li>")}
  else if(m=l.match(/^\d+\.\s+(.*)$/)){if(!ol){close();o.push("<ol>");ol=true}o.push("<li>"+il(m[1])+"</li>")}
  else if(/^---+\s*$/.test(l)){close();o.push("<hr>")}
  else if(l.trim()){close();o.push("<p>"+il(l)+"</p>")}else close();
  i++}
 close();return o.join("")}
function counts(){const c={PASS:0,WARN:0,FAIL:0,"실패·격리":0,"등급차단":0};
 rows.forEach(r=>{if(r["상태"]==="변환완료"&&r["판정"]in c)c[r["판정"]]++;else if(["변환실패","격리"].includes(r["상태"]))c["실패·격리"]++;else if(r["상태"]==="등급차단")c["등급차단"]++});return c}
function chipsHTML(c){return `<span class="pass" data-k="정상 변환">${c.PASS}</span><span class="warn" data-k="확인 필요">${c.WARN}</span><span class="fail" data-k="변환 실패">${c.FAIL+c["실패·격리"]}</span><span class="gray" data-k="차단">${c["등급차단"]}</span>`}
function fmtT(sec){sec=Math.max(0,Math.round(sec));const h=Math.floor(sec/3600),m=Math.floor(sec%3600/60),x=sec%60;return h?`${h}시간 ${m}분`:m?`${m}분 ${x}초`:`${x}초`}
let samp=[];
function rate(d){const now=d.elapsed;samp.push([now,d.done]);samp=samp.filter(x=>now-x[0]<=12);
 const f=samp[0];if(f&&now>f[0]&&d.done>f[1])return (d.done-f[1])/(now-f[0]);return d.done&&now?d.done/now:0}
function eta(d){return ""}
function runUI(d){
 const run=d.status==="실행 중",fin=d.status==="완료"||d.status==="오류";
 document.body.classList.toggle("running",run);document.body.classList.toggle("finished",fin);
 const tot=d.total||0,done=d.done||0,pc=tot?Math.floor(100*done/tot):(fin?100:0);
 document.getElementById("bigpct").textContent=(fin&&d.status==="완료"?100:pc)+"%";
 document.getElementById("phase").textContent=d.status==="오류"?"오류가 났습니다":fin?"변환이 끝났습니다":tot?"변환하는 중":"문서를 세는 중";
 document.getElementById("m-cnt").textContent=tot?`${done.toLocaleString()} / ${tot.toLocaleString()}개`:"";
 const r=run?rate(d):0;
 document.getElementById("m-eta").textContent=fin?"":(tot&&r&&done?`남은 시간 약 ${fmtT((tot-done)/r)}`:"남은 시간 계산 중");
 document.getElementById("m-spd").textContent=run&&r?`초당 ${r>=10?r.toFixed(0):r.toFixed(1)}개`:"";
 document.getElementById("m-el").textContent=d.elapsed!=null?`경과 ${fmtT(d.elapsed)}`:"";
 const last=rows.length?rows[rows.length-1]:null;
 document.getElementById("m-cur").textContent=run&&last?"방금 끝난 파일: "+last["원본"]:"";
}
let pollT=null;
function poll(){clearTimeout(pollT);api("/api/status?since="+rows.length).then(d=>{if(d.status==="대기")return;rows=rows.concat(d.rows||[]);const pc=d.total?Math.round(100*d.done/d.total):(d.status==="완료"?100:0);
 document.getElementById("bar").style.width=pc+"%";document.getElementById("lbar").style.width=pc+"%";
 const txt=(d.status==="실행 중"?"변환 중":d.status)+" · "+(d.done||0)+"/"+(d.total||0)+(d.error?" · "+d.error:"");
 document.getElementById("prog").textContent=txt+(d.status==="실행 중"&&d.total&&d.done?" · 남은 시간 약 "+fmtT(d.elapsed/d.done*(d.total-d.done)):"");
 const c=counts();document.getElementById("chips").innerHTML=chipsHTML(c);
 if(d.status==="완료")document.getElementById("outs").textContent="결과 폴더: "+d.out+" · 엑셀 보고서: 이관대장.xlsx · 요약: 요약.md";
 if(d.dropped||document.getElementById("home").classList.contains("on")){
  runUI(d);document.getElementById("lprog").textContent=d.error?"오류: "+d.error:(d.phase||"");
  document.getElementById("lchips").innerHTML=chipsHTML(c);drawLive();
  if(d.status==="완료"||d.status==="오류"){document.getElementById("acts2").style.display="flex";
   document.getElementById("lout").textContent="결과 폴더: "+(d.out_show||d.out)+" · 이관대장.xlsx 「사람확인목록」 시트에 확인할 문서가 모입니다.";
   if(d.status==="완료"){const pl=d.place,sp=stPending;stPending=null;
    if(pl&&pl.rows){for(const r of rows){const m=pl.rows[String(r["원본"]||"").replace(/\\/g,"/")];if(m)r["제자리교체"]=m}drawLive()}
    if(pl&&pl.root)placeMsg(pl);
    else if(sp&&sp.roots.length)settleDrop(sp);
    else if(pl)placeMsg(pl)}}}
 drawResults();refreshHome(d);
 if(d.status==="실행 중")pollT=setTimeout(poll,400)})}

/* 끌어놓기 */
let picked=[],pickName="",failOnly=false,busy=false;
const isHwp=n=>/\.(hwp|hwpx|hml|hwt|hwtx)$/i.test(n),isOld=n=>/\.(frm|h20|k20|bak)$/i.test(n);
async function srcOnly(list){const out=[];for(const x of list){if(isHwp(x.rel)){out.push(x);continue}
 if(isOld(x.rel)){try{const h=new Uint8Array(await x.file.slice(0,19).arrayBuffer());if(String.fromCharCode(...h)==="HWP Document File V")out.push(x)}catch(_){}}}return out}   // 옛 확장자는 머리 서명이 맞을 때만
async function walk(entry,prefix,out){
 if(entry.isFile){const f=await new Promise((res,rej)=>entry.file(res,rej));out.push({file:f,rel:prefix+entry.name});return}
 if(entry.isDirectory){if(prefix&&/^(\.|_원본보관$|_검증서$|_격리$)/.test(entry.name))return;const rd=entry.createReader();let b;do{b=await new Promise((res,rej)=>rd.readEntries(res,rej));for(const c of b)await walk(c,prefix+entry.name+"/",out)}while(b.length)}}
async function fromDrop(dt){
 const items=[...(dt.items||[])].filter(i=>i.kind==="file");
 const ents=items.map(i=>i.webkitGetAsEntry?i.webkitGetAsEntry():null);   // 비동기 전에 먼저 받아 둔다
 const out=[];
 if(!ents.length||ents.every(e=>!e)){for(const f of dt.files)out.push({file:f,rel:f.name});return {list:out,tops:[...dt.files].map(f=>({name:f.name,dir:false}))}}
 for(const e of ents)if(e)await walk(e,"",out);
 return {list:out,tops:ents.filter(Boolean).map(e=>({name:e.name,dir:e.isDirectory}))};
}
async function setPicked(list,tops){
 if(busy)return;
 let name="끌어놓은_파일",strip="";
 pickTop=null;
 if(tops.length===1&&tops[0].dir){name=tops[0].name;strip=name+"/";pickTop=name}
 const hw=await srcOnly(list),skip=list.length-hw.length;
 picked=hw.map(x=>({file:x.file,rel:strip&&x.rel.startsWith(strip)?x.rel.slice(strip.length):x.rel}));pickName=name;
 const dirs=new Set(picked.map(x=>x.rel.includes("/")?x.rel.slice(0,x.rel.lastIndexOf("/")):"").filter(Boolean));
 const bytes=picked.reduce((a,x)=>a+x.file.size,0);
 document.body.classList.remove("running","finished");samp=[];
 const gb=document.getElementById("drop");gb.classList.toggle("has",!!picked.length);document.getElementById("gtxt").textContent=picked.length?name:"HWP 파일이 없습니다 — 다시 고르세요";
 const pv=document.getElementById("pv");pv.style.display="block";
 pv.innerHTML=`<b>${esc(name)}</b> · 한글 문서 <b>${picked.length}</b>개 · ${mb(bytes)} · 하위 폴더 ${dirs.size}개 · 건너뜀 ${skip}개 (한글 문서 아님)`;
 document.getElementById("go").disabled=!picked.length;
 document.getElementById("acts1").style.display="flex";document.getElementById("acts2").style.display="none";
 document.getElementById("lprog").textContent="";document.getElementById("lprog").style.color="";document.getElementById("lprog").style.fontWeight="";document.getElementById("placebtn").style.display="none";document.getElementById("autobtn").style.display="none";
 document.getElementById("lchips").innerHTML="";document.getElementById("ltb").innerHTML="";document.getElementById("lout").textContent="";
 for(const id of ["lbar"])document.getElementById(id).style.width="0";
}
let dragDepth=0;
addEventListener("dragenter",e=>{if([...(e.dataTransfer?.types||[])].includes("Files")){e.preventDefault();dragDepth++;document.body.classList.add("dragging")}});
addEventListener("dragover",e=>{e.preventDefault();if(e.dataTransfer)e.dataTransfer.dropEffect="copy"});
addEventListener("dragleave",e=>{if(--dragDepth<=0){dragDepth=0;document.body.classList.remove("dragging")}});
let dropH=null;   // 끌어놓은 폴더의 쓰기 손잡이(File System Access) — 제자리 교체에 쓴다
addEventListener("drop",async e=>{e.preventDefault();dragDepth=0;document.body.classList.remove("dragging");
 if(!e.dataTransfer)return;
 const hps=(window.HwpaiSettle&&HwpaiSettle.supported())?[...(e.dataTransfer.items||[])].filter(i=>i.kind==="file"&&i.getAsFileSystemHandle).map(i=>i.getAsFileSystemHandle()):[];   // 동기 구간에서 먼저 받는다
 go("home");const r=await fromDrop(e.dataTransfer);
 try{dropH=(await Promise.all(hps)).filter(h=>h&&h.kind==="directory")}catch(_){dropH=[]}
 await setPicked(r.list,r.tops);hstShow();preLocate()});
function hstShow(){document.getElementById("hst").style.display=picked.length?"flex":"none"}
let pickTop=null;
function preLocate(){if(!picked.length||!document.getElementById("hst-on").checked)return;   // 놓는 순간부터 원래 자리를 찾기 시작한다(읽기만)
 api("/api/locate/start",{method:"POST",body:JSON.stringify({top:pickTop,files:picked.map(x=>({rel:x.rel,size:x.file.size,mtime:x.file.lastModified}))})}).catch(()=>{})}
let stPending=null;
document.getElementById("pick").onchange=async e=>{const fs=[...e.target.files];if(!fs.length)return;dropH=null;
 const top=(fs[0].webkitRelativePath||"").split("/")[0];
 await setPicked(fs.map(f=>({file:f,rel:f.webkitRelativePath||f.name})),top?[{name:top,dir:true}]:fs.map(f=>({name:f.name,dir:false})));hstShow();preLocate();e.target.value=""};
async function dropStart(){
 if(!picked.length||busy)return;busy=true;document.getElementById("go").disabled=true;
 const P=document.getElementById("lprog");stPending=null;const wantSt=document.getElementById("hst-on").checked;
 document.body.classList.add("running");document.getElementById("bigpct").textContent="0%";document.getElementById("phase").textContent="작업 폴더로 옮기는 중";
 document.getElementById("m-cnt").textContent="";document.getElementById("m-eta").textContent="";document.getElementById("m-spd").textContent="";document.getElementById("m-el").textContent="";
 try{
  const b=await api("/api/upload/begin",{method:"POST",body:JSON.stringify({name:pickName,top:pickTop,settle:wantSt,files:picked.map(x=>({rel:x.rel,size:x.file.size,mtime:x.file.lastModified}))})});
  if(b["오류"])throw new Error(b["오류"]);
  if(wantSt&&dropH&&dropH.length){   // 이 컴퓨터에서 원래 자리를 바로 찾으면 묻지 않는다. 못 찾을 때만 폴더 쓰기 허용을 묻는다(누른 직후에만 물을 수 있다)
   let found=false;for(let k=0;k<5&&!found;k++){const l=await api("/api/locate?id="+b.id);if(l.state==="찾음"){found=true;break}if(l.state!=="찾는 중")break;await new Promise(r=>setTimeout(r,450))}
   if(!found){const ok=[];for(const h of dropH){try{let s=await h.queryPermission({mode:"readwrite"});if(s!=="granted")s=await h.requestPermission({mode:"readwrite"});if(s==="granted")ok.push(h)}catch(_){}}
    stPending={roots:ok,single:pickName,denied:dropH.length-ok.length}}}
  const have=new Set(b.have),todo=picked.filter(x=>!have.has(x.rel));let i=0;
  for(const x of todo){i++;document.getElementById("m-cnt").textContent=`${i} / ${todo.length}개 옮김`+(have.size?` (이미 받은 ${have.size}개 건너뜀)`:"");
   document.getElementById("lbar").style.width=Math.round(100*i/todo.length)+"%";document.getElementById("bigpct").textContent=Math.round(100*i/todo.length)+"%";
   const r=await fetch(`/api/upload/file?t=${T}&id=${b.id}&rel=${enc(x.rel)}`,{method:"POST",body:x.file}).then(r=>r.json());
   if(r["오류"])throw new Error(x.rel+": "+r["오류"])}
  const s=await api("/api/start",{method:"POST",body:JSON.stringify({upload:b.id,policy:pol("pol"),jobs:2})});
  if(s["오류"])throw new Error(s["오류"]);
  rows=[];failOnly=false;document.getElementById("failbtn").textContent="문제 있는 것만 보기";
  document.getElementById("lout").textContent="";document.getElementById("lbar").style.width="0";samp=[];
  poll();
 }catch(err){document.body.classList.remove("running");P.textContent="오류: "+err.message;document.getElementById("go").disabled=false}
 busy=false}
function placeMsg(pl){
 const pb=document.getElementById("placebtn");pb.style.display=((pl.root&&(pl.done||pl.beside))||pl.fallback)?"":"none";
 document.getElementById("autobtn").style.display=(pl.root&&!pl.many)?"":"none";
 const L=document.getElementById("lprog");L.style.fontWeight="700";L.style.color=((pl.root&&(pl.done||pl.beside))||pl.fallback)?"#02823b":"#8a5b00";
 const w=Object.entries(pl.why||{}).map(([k,v])=>k+" "+v+"건").join(", ");
 if(pl.root&&pl.many)L.textContent=(pl.beside?`같은 파일이 여러 폴더에 있어 그 폴더마다 .hwpx 를 옆에 두었습니다(원본은 그대로) — ${pl.roots.join(" · ")}`:`같은 파일이 있는 폴더(${pl.roots.join(" · ")})에 둔 문서가 없습니다.`)+(w?` 안 한 것: ${w}`:"");
 else if(pl.root)L.textContent=((pl.done||pl.beside)?`넣은 문서가 있던 자리에 .hwpx ${pl.done+pl.beside}건이 생겼습니다 — ${pl.root}`+(pl.done?` · 원본은 그 폴더 안 「_원본보관」으로 옮겼습니다(지우지 않음, 30일 보관).`:"")+(pl.beside?` · 확인 필요 ${pl.beside}건은 원본을 그대로 두었습니다(검증서를 확인하세요).`:""):`원래 자리(${pl.root})에 둔 문서가 없습니다.`)+(w?` 안 한 것: ${w}`:"");
 else if(pl.fallback)L.textContent=`원래 자리를 찾지 못해(USB 를 뽑았거나 다른 컴퓨터·압축 파일에서 끌어온 경우) 다운로드 폴더의 「HWPX_변환결과」에 .hwpx ${pl.fallback_n}건을 두었습니다 — ${pl.fallback}`;
 else L.textContent="원래 자리를 찾지 못했고 둘 문서도 없습니다. 결과 폴더의 검증서를 확인하세요."}
async function settleDrop(sp){
 const L=document.getElementById("lprog");
 if(!sp.roots.length){L.textContent="제자리 교체 안 함 — 폴더 쓰기를 허용하지 않았습니다. 결과는 결과 폴더에 있습니다.";return}
 const byRoot=new Map();let skip=0;
 for(const r of rows){
  if(r["판정"]!=="PASS"||r["상태"]!=="변환완료"||!/\.(hwp|hml|hwt|hwtx|frm|h20|k20|bak)$/i.test(r["원본"]||""))continue;
  let rel=(r["원본"]||"").replace(/\\/g,"/"),root=null;
  if(sp.roots.length===1&&sp.roots[0].name===sp.single)root=sp.roots[0];
  else{const seg=rel.split("/");root=sp.roots.find(h=>h.name===seg[0])||null;if(root)rel=seg.slice(1).join("/")}
  if(!root){skip++;continue}
  if(!byRoot.has(root))byRoot.set(root,[]);byRoot.get(root).push({r,rel})}
 let done=0,not=0;const why={};
 for(const [root,list] of byRoot){
  const items=[];
  for(const {r,rel} of list){
   try{const parts=rel.split("/"),name=parts.pop();let dh=root;for(const p of parts)dh=await dh.getDirectoryHandle(p);
    const fh=await dh.getFileHandle(name);
    const blob=await fetch(`/api/result?t=${T}&rel=${enc(String(r["변환본"]||"").replace(/\\/g,"/"))}`).then(x=>{if(!x.ok)throw new Error("변환본을 받지 못함");return x.blob()});
    items.push({rel,name,fh,dh,row:r,hwpx:{blob}})}catch(e){not++;why[e.message||e.name]=(why[e.message||e.name]||0)+1}}
  const arch=await HwpaiSettle.autoArchive(root);
  const res=await HwpaiSettle.settle(items,root,arch,30,(n,t)=>{L.textContent=`제자리 교체 중 ${n} / ${t}`});
  for(const x of res){if(x.ok)done++;else{not++;why[x.msg]=(why[x.msg]||0)+1}
   const row=rows.find(z=>z===x.it.row);if(row)row["제자리교체"]=x.ok?"완료":x.msg}}
 const w=Object.entries(why).map(([k,v])=>`${k} ${v}건`).join(" · ");
 L.textContent=`제자리 교체 ${done}건 완료 — 원래 폴더에 .hwpx 를 두고 원본은 그 폴더 안 「_원본보관」으로 옮겼습니다(30일 보관).`+(not||skip?` 안 한 것 ${not+skip}건${w?": "+w:""}`:"")+(sp.denied?` · 쓰기 허용을 받지 못한 폴더 ${sp.denied}개`:"");
 drawLive()}
function liveRows(){return failOnly?rows.filter(r=>r["판정"]==="FAIL"||["변환실패","격리"].includes(r["상태"])):rows}
function drawLive(){const rs=liveRows().slice(-200).reverse();
 document.getElementById("ltb").innerHTML=rs.length?rs.map(r=>`<tr class="${cls(r)}" data-a="${esc(r["검증서"])}"><td>${esc(r["원본"])}</td><td class="v">${vw(r["판정"])||esc(r["상태"])}</td><td>${esc((r["판정_이유"]||"").slice(0,120))}</td></tr>`).join("")
  :`<tr><td colspan="4" class="mut" style="text-align:center;padding:18px">${failOnly?"문제 있는 것이 없습니다":"아직 없음"}</td></tr>`}
function homeReset(){document.body.classList.remove("running","finished");picked=[];pickName="";samp=[];rows=[];
 document.getElementById("drop").classList.remove("has");document.getElementById("gtxt").textContent="HWP 파일이나 폴더를 끌어놓으세요 (누르면 폴더를 고릅니다)";
 document.getElementById("pv").style.display="none";document.getElementById("go").disabled=true;document.getElementById("acts1").style.display="flex";document.getElementById("acts2").style.display="none";
 document.getElementById("lout").textContent="";document.getElementById("lprog").textContent="";document.getElementById("ltb").innerHTML="";document.getElementById("lchips").innerHTML=""}
function toggleFail(){failOnly=!failOnly;document.getElementById("failbtn").textContent=failOnly?"전체 보기":"문제 있는 것만 보기";drawLive()}
document.getElementById("ltb").onclick=e=>document.getElementById("tb").onclick(e);
function exportIt(ai){if(ai&&!confirm("AI가 읽을 폴더로 내보냅니다.\n\n· 내보낸 글을 상용 AI 서비스에 넣으면 그 내용이 외부로 전송됩니다.\n· 기밀·민감등급 업무정보와 개인정보는 넣지 않습니다(공개등급 업무정보만).\n· 개인정보 확인이 끝나지 않은 문서는 내보내지 않습니다.\n\n계속할까요?"))return;api("/api/export",{method:"POST",body:JSON.stringify({ai:ai})}).then(d=>alert(d["오류"]||d.msg))}
function openIt(w){api("/api/open",{method:"POST",body:JSON.stringify({what:w})}).then(d=>{if(d["오류"]){alert(d["오류"]);return}
 if(!d.opened)document.getElementById("lout").textContent="열 위치: "+d.path})}
const POLN={"기본":"개인정보 꼴이 나오면 변환은 하고 「확인 필요」로 표시 — 확인 전에는 AI로 안 보냄","공개":"공개 자료로 지정 — 개인정보 점검 안 함","엄격":"개인정보 꼴(유선·070 포함)이 나오면 변환하지 않음"};


/* 처음 화면의 타일 상태 */
function refreshHome(d){}

/* 가림 검토 */
let rDoc="",rFile="";
function rShow(m,ok){const e=document.getElementById("rmsg");e.textContent=m;e.className="msg "+(ok?"ok":"bad")}
function rShow2(m,ok){const e=document.getElementById("rmsg2");e.textContent=m;e.className="msg "+(ok?"ok":"bad")}
function rLoad(){if(!rFile)return;api("/api/review?p="+enc(rFile)).then(d=>{if(d["오류"]){rShow2(d["오류"],false);return}drawR(d)})}
function drawR(d){const items=d.items||[];
 document.getElementById("rcount").textContent=`후보 ${items.length}개 · 정한 항목 ${items.filter(x=>x.decision).length}개`;
 document.getElementById("rtb").innerHTML=items.length?items.map(x=>`<tr class="${x.decision==="가림"?"FAIL":x.decision==="남김"?"PASS":"GRAY"}"><td>${x.id}</td><td>${esc(x.kind)}${x.source?' <span class="mut">('+esc(x.source)+')</span>':''}</td><td><b>${esc(x.text)}</b></td><td>${x.count}</td><td class="mut">…${esc(x.context)}…</td><td><button class="sub" style="${x.decision==="가림"?"background:#fde0e0;color:#b42318;border-color:#f5b5b5":""}" onclick="rOne(${x.id},'가림')">가림</button> <button class="sub" style="${x.decision==="남김"?"background:#eefbf3;color:#02823b;border-color:#8fdcae":""}" onclick="rOne(${x.id},'남김')">남김</button></td></tr>`).join(""):'<tr><td colspan="6" class="mut" style="text-align:center;padding:24px">후보가 없습니다. 아래에서 직접 추가할 수 있습니다.</td></tr>'}
function rOne(id,dec){api("/api/review/decide",{method:"POST",body:JSON.stringify({path:rFile,ids:[id],decision:dec})}).then(d=>{d["오류"]?rShow2(d["오류"],false):rLoad()})}
function rAll(dec){if(!rFile){rShow2("먼저 검토 목록을 만드세요",false);return}api("/api/review/decide",{method:"POST",body:JSON.stringify({path:rFile,all:dec})}).then(d=>{d["오류"]?rShow2(d["오류"],false):rLoad()})}
function rMake(){if(!rDoc){rShow("먼저 왼쪽 목록에서 HWP 파일을 고르세요",false);return}
 api("/api/review/make",{method:"POST",body:JSON.stringify({doc:rDoc})}).then(d=>{if(d["오류"]){rShow(d["오류"],false);return}
 rFile=d.path;rShow(d.msg.split("\n")[0],true);rLoad()})}
function rAdd(){const t=document.getElementById("addtext").value;if(!rFile){rShow2("먼저 검토 목록을 만드세요",false);return}
 api("/api/review/add",{method:"POST",body:JSON.stringify({path:rFile,text:t,kind:document.getElementById("addkind").value})}).then(d=>{if(d["오류"]){rShow2(d["오류"],false);return}
 document.getElementById("addtext").value="";rShow2(d.msg,true);rLoad()})}
function rApply(){const by=document.getElementById("by").value.trim();if(!by){rShow2("확정자 이름을 적으세요",false);return}
 api("/api/review/apply",{method:"POST",body:JSON.stringify({path:rFile,by:by})}).then(d=>{d["오류"]?rShow2(d["오류"],false):rShow2(d.msg.replace(/\n/g," · "),true)})}

stToggle();
poll();
</script><script>/*__SETTLE_JS__*/</script></body></html>
"""
