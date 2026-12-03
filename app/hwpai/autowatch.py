"""폴더 자동 변환을 계속 켜 두기 — 등록한 폴더를 화면 없이 뒤에서 지켜보고, 컴퓨터를 켤 때마다 다시 시작한다.

설치·관리자 권한 없이 한다:
  - 등록 목록: 사용자 설정 폴더(Windows %APPDATA%\\HWP_AI\\자동변환.json)
  - 뒤에서 도는 감시: 창 없는 pythonw 로 `hwpai watch-daemon` 하나만(잠금 파일로 둘째 것은 바로 끝남), 낮은 우선순위
  - 켤 때 자동 시작: 현재 사용자 시작 프로그램(HKCU\\...\\Run) 한 줄. 쓰지 못하면 시작프로그램 폴더에 .cmd 한 개
  - 끄기: `hwpai watch --off` 또는 화면의 「자동 변환 끄기」 — 시작 등록을 지우고 감시를 멈춘다

시험·점검용 환경변수: HWPAI_WATCH_HOME(설정 폴더), HWPAI_AUTOSTART_DIR(시작 등록을 레지스트리 대신 이 폴더의 .cmd 로).
"""
from __future__ import annotations

import json
import os
import sys
import time

APP = "HWP_AI"
RUN_NAME = "HWP_AI_폴더자동변환"
CONF = "자동변환.json"
STATUS = "자동변환_상태.json"
LOG = "자동변환_기록.log"
LOCK = "자동변환.lock"
STOP = "자동변환.stop"


# ---- 설정 폴더·목록
def home() -> str:
    d = os.environ.get("HWPAI_WATCH_HOME")
    if not d:
        if os.name == "nt":
            d = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP)
        else:
            d = os.path.join(os.path.expanduser("~"), ".config", "hwpai")
    os.makedirs(d, exist_ok=True)
    return d


def _path(name: str) -> str:
    return os.path.join(home(), name)


def _key(p: str) -> str:
    return os.path.normcase(os.path.abspath(p))


def load() -> dict:
    try:
        with open(_path(CONF), encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        c = {}
    c.setdefault("folders", [])
    c.setdefault("autostart", True)
    c.setdefault("interval", 30)
    return c


def save(c: dict) -> None:
    tmp = _path(CONF + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path(CONF))


def add(path: str, keep_days: int | None = 30, settle: bool = True, interval: float | None = None,
        autostart: bool | None = None) -> dict:
    """폴더를 등록한다(이미 있으면 설정만 바꿈). 등록하면 켤 때 자동 시작도 기본으로 켠다."""
    p = os.path.abspath(path)
    if not os.path.isdir(p):
        raise SystemExit(f"폴더가 없습니다: {p}")
    c = load()
    c["folders"] = [f for f in c["folders"] if _key(f["path"]) != _key(p)]
    c["folders"].append({"path": p, "keep_days": keep_days, "settle": bool(settle), "added": time.strftime("%Y-%m-%d %H:%M")})
    if interval:
        c["interval"] = max(5, float(interval))
    if autostart is not None:
        c["autostart"] = bool(autostart)
    save(c)
    set_autostart(c["autostart"] and bool(c["folders"]))
    return c


def remove(path: str) -> dict:
    c = load()
    before = len(c["folders"])
    c["folders"] = [f for f in c["folders"] if _key(f["path"]) != _key(path)]
    if len(c["folders"]) == before:
        raise SystemExit(f"등록된 폴더가 아닙니다: {path}")
    save(c)
    if not c["folders"]:
        set_autostart(False)
        stop()
    return c


def off() -> dict:
    """모두 끈다: 시작 등록을 지우고 감시를 멈춘다(등록한 폴더 목록은 남겨 둔다 — 다시 켜면 그대로)."""
    c = load()
    c["autostart"] = False
    save(c)
    set_autostart(False)
    stop()
    return c


def on() -> dict:
    c = load()
    if not c["folders"]:
        raise SystemExit("등록한 폴더가 없습니다. 먼저 폴더를 등록하세요.")
    c["autostart"] = True
    save(c)
    set_autostart(True)
    start()
    return c


# ---- 켤 때 자동 시작
def _launcher() -> tuple[str, list]:
    """창 없이 감시를 띄우는 실행 파일과 인자. 휴대용 폴더의 pythonw 를 쓴다."""
    exe = sys.executable
    if os.name == "nt":
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(w):
            exe = w
    return exe, ["-m", "hwpai", "watch-daemon"]


def _cmdline() -> str:
    exe, args = _launcher()
    return " ".join(f'"{x}"' if (" " in x or not x) else x for x in [exe, *args])


def autostart_where() -> str | None:
    """지금 어디에 시작 등록이 되어 있나(없으면 None)."""
    alt = os.environ.get("HWPAI_AUTOSTART_DIR")
    if alt:
        p = os.path.join(alt, RUN_NAME + ".cmd")
        return p if os.path.isfile(p) else None
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _run_key()) as k:
                winreg.QueryValueEx(k, RUN_NAME)
                return "HKCU\\" + _run_key() + "\\" + RUN_NAME
        except OSError:
            pass
        p = os.path.join(_startup_dir(), RUN_NAME + ".cmd")
        return p if os.path.isfile(p) else None
    return None


def _run_key() -> str:
    # 시험용으로만 다른 키를 쓸 수 있다(HWPAI_RUN_KEY) — 기본은 현재 사용자 시작 프로그램
    return os.environ.get("HWPAI_RUN_KEY") or r"Software\Microsoft\Windows\CurrentVersion\Run"


def _startup_dir() -> str:
    return os.path.join(os.environ.get("APPDATA") or "", r"Microsoft\Windows\Start Menu\Programs\Startup")


def _write_cmd(folder: str) -> str:
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, RUN_NAME + ".cmd")
    exe, args = _launcher()
    with open(p, "w", encoding="utf-8") as f:
        f.write("@echo off\r\nrem HWP AI 어댑터 — 폴더 자동 변환(끄기: 화면의 「자동 변환 끄기」 또는 hwpai.bat watch --off)\r\n"
                f'start "" "{exe}" {" ".join(args)}\r\n')
    return p


def set_autostart(enable: bool) -> str | None:
    """켜면 등록한 곳을, 끄면 None 을 돌려준다."""
    alt = os.environ.get("HWPAI_AUTOSTART_DIR")
    if alt:
        p = os.path.join(alt, RUN_NAME + ".cmd")
        if enable:
            return _write_cmd(alt)
        if os.path.isfile(p):
            os.remove(p)
        return None
    if os.name != "nt":
        return None
    import winreg
    run = _run_key()
    cmdfile = os.path.join(_startup_dir(), RUN_NAME + ".cmd")
    if enable:
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, run, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, _cmdline())
            return "HKCU\\" + run + "\\" + RUN_NAME
        except OSError:
            return _write_cmd(_startup_dir())           # 레지스트리를 못 쓰는 PC: 시작프로그램 폴더
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, RUN_NAME)
    except OSError:
        pass
    if os.path.isfile(cmdfile):
        try:
            os.remove(cmdfile)
        except OSError:
            pass
    return None


# ---- 뒤에서 도는 감시
class _Lock:
    """한 번에 하나만 돈다. 잡았으면 True."""

    def __init__(self):
        self.f = None

    def acquire(self) -> bool:
        self.f = open(_path(LOCK), "a+")
        try:
            if os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.f.close()
            self.f = None
            return False

    def release(self):
        if self.f:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.f.seek(0)
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            self.f.close()
            self.f = None


def running() -> bool:
    lk = _Lock()
    if lk.acquire():
        lk.release()
        return False
    return True


def start() -> bool:
    """감시가 돌지 않으면 창 없이 띄운다. 띄웠거나 이미 돌면 True."""
    if running():
        return True
    try:
        os.remove(_path(STOP))
    except OSError:
        pass
    exe, args = _launcher()
    import subprocess
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
          "cwd": home(), "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000     # DETACHED · 새 그룹 · 창 없음
    else:
        kw["start_new_session"] = True
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # -m hwpai 가 어디서든 찾게
    env["PYTHONPATH"] = pkg_parent + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    subprocess.Popen([exe, *args], env=env, **kw)
    for _ in range(50):
        if running():
            return True
        time.sleep(0.1)
    return running()


def stop(wait: float = 15.0) -> bool:
    """멈춤 표시를 두고 감시가 끝나기를 기다린다. 멈췄으면 True."""
    if not running():
        return True
    with open(_path(STOP), "w") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
    t = time.time()
    while time.time() - t < wait:
        if not running():
            return True
        time.sleep(0.2)
    return not running()


def _log(msg: str) -> None:
    p = _path(LOG)
    try:
        if os.path.isfile(p) and os.path.getsize(p) > 1_000_000:
            os.replace(p, p + ".1")
        with open(p, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def status() -> dict:
    try:
        with open(_path(STATUS), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    c = load()
    return {"폴더": c["folders"], "자동시작": c["autostart"], "시작등록": autostart_where(), "도는중": running(),
            "간격초": c["interval"], "최근": st.get("folders", {}), "확인시각": st.get("at"), "설정폴더": home()}


def _low_priority():
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)   # 보통 아래
        else:
            os.nice(10)
    except Exception:
        pass


def daemon(rounds: int | None = None) -> int:
    """등록한 폴더를 차례로 한 바퀴씩 돈다. 목록·간격은 바퀴마다 다시 읽는다(화면에서 바꾸면 바로 반영)."""
    lk = _Lock()
    if not lk.acquire():
        return 0                                         # 이미 돌고 있음
    try:
        try:
            os.remove(_path(STOP))
        except OSError:
            pass
        _low_priority()
        from .batch import BatchConverter, default_out, outside_out
        from .settle import Settler
        _log("자동 변환 시작")
        try:                                             # 처리 합계는 다시 켜도 이어 센다
            with open(_path(STATUS), encoding="utf-8") as fh:
                state = json.load(fh).get("folders", {}) or {}
        except (OSError, ValueError):
            state = {}
        n = 0
        while rounds is None or n < rounds:
            n += 1
            c = load()
            if not c["folders"]:
                _log("등록한 폴더가 없어 끝냄")
                break
            for f in c["folders"]:
                p = f["path"]
                rec = state.setdefault(p, {"처리합계": 0})
                rec["확인"] = time.strftime("%Y-%m-%d %H:%M:%S")
                if not os.path.isdir(p):
                    rec["상태"] = "폴더 없음(이동식 디스크·네트워크 폴더면 연결되면 다시 봄)"
                    continue
                try:
                    st = None
                    if f.get("settle", True):
                        kd = f.get("keep_days", 30)
                        st = Settler(outside_out(p, "_원본보관"), keep_days=(kd or None), verdicts=("PASS",), log=None)
                    s = BatchConverter(p, default_out(p), log=lambda *a, **k: None, quick_resume=True, settle=st).run()
                    new = s["files"] - s.get("resumed", 0) - s.get("status", {}).get("건너뜀", 0)   # 이미 .hwpx 인 것은 세지 않음
                    rec["상태"] = "지켜보는 중"
                    if new:
                        rec["처리합계"] += new
                        rec["마지막처리"] = rec["확인"]
                        rec["마지막판정"] = s.get("verdict")
                        _log(f"{p}: 새로 처리 {new}개 — 판정 {s.get('verdict')}")
                except Exception as e:                   # 한 폴더의 문제로 감시 전체가 멈추지 않는다
                    rec["상태"] = f"오류: {type(e).__name__}: {e}"[:300]
                    _log(f"{p}: {rec['상태']}")
            try:
                tmp = _path(STATUS + ".tmp")
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "pid": os.getpid(), "folders": state}, fh, ensure_ascii=False)
                os.replace(tmp, _path(STATUS))
            except OSError:
                pass
            if rounds is not None and n >= rounds:
                break
            t = time.time()
            while time.time() - t < float(c.get("interval", 30)):
                if os.path.exists(_path(STOP)):
                    _log("멈춤 요청으로 끝냄")
                    return 0
                time.sleep(0.5)
            if os.path.exists(_path(STOP)):
                _log("멈춤 요청으로 끝냄")
                return 0
        return 0
    finally:
        lk.release()
