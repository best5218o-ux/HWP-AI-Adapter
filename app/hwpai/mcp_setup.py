"""AI 앱에 hwpai MCP 서버를 승인 후 등록·해제한다.

대상
- claude  : Claude 데스크톱 설정 (claude_desktop_config.json, JSON)
- chatgpt : ChatGPT 데스크톱 설정 (~/.codex/config.toml, TOML의 [mcp_servers.hwpai])

원칙
- 등록·해제 전에 반드시 사용자 승인을 받는다 (--yes 없이는 질문을 띄운다).
- 기존 설정 파일은 .bak 으로 보관한다. hwpai 항목 외의 설정은 건드리지 않는다.
"""
from __future__ import annotations

import json
import os
import sys

NAME = "hwpai"


def _codex_config() -> str:
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return os.path.join(home, ".codex", "config.toml")


OPTS = {"roots": None, "policy": None}   # 명령줄(mcp-setup install --roots … --policy …)이 채운다

GRADE_TEMPLATE = """# hwpai 등급 파일 — AI 앱 연결(MCP)이 이 파일을 읽습니다. 사람이 적습니다(AI 는 바꿀 수 없습니다).
# 한 줄에:  파일 이름 또는 경로,등급      등급은 공개 / 민감 / 기밀
# 「공개」로 적은 문서만 AI 도구가 읽을 수 있습니다(정책 deny). 민감·기밀은 AI 로 보내지 않습니다.
# 국가 사이버보안 기본지침의 공개등급 업무정보인지 사람이 확인한 뒤에 적으세요. 이 프로그램은 등급을 스스로 판단하지 않습니다.
# 예)
# 2027년 주요업무계획(공개용).hwpx,공개
"""


def default_roots() -> str:
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(docs if os.path.isdir(docs) else os.path.expanduser("~"), "hwpai_AI폴더")


def _env_and_cmd() -> tuple[str, list[str], dict]:
    """AI 앱 설정에 넣을 실행 정보. 2026-11-27: AI 가 다룰 수 있는 폴더(HWPAI_MCP_ROOTS)와 등급 미표기 문서 정책을 반드시 함께 적는다.
    정책 기본값은 deny(등급 파일에 「공개」로 적힌 문서만) — 상용 AI 서비스에는 공개등급 업무정보만 쓴다는 지침에 맞춘 값이다."""
    from .mcp import server_entry
    e = server_entry()
    env = dict(e.get("env", {}))
    roots = [os.path.abspath(os.path.expanduser(r.strip().strip('"'))) for r in (OPTS.get("roots") or []) if r and r.strip().strip('"')] or [default_roots()]
    for r in roots:
        os.makedirs(r, exist_ok=True)
    policy = OPTS.get("policy") or "deny"
    gf = os.path.join(roots[0], "hwpai_등급.csv")
    if not os.path.exists(gf):
        with open(gf, "w", encoding="utf-8-sig", newline="\r\n") as f:
            f.write(GRADE_TEMPLATE)
    env.update({"HWPAI_MCP_ROOTS": os.pathsep.join(roots), "HWPAI_GRADE_POLICY": policy, "HWPAI_GRADE_FILE": gf,
                "HWPAI_GRADE_LOG": roots[0]})
    return e["command"], e["args"], env


def _toml_lit(s: str) -> str:
    # TOML 리터럴 문자열(작은따옴표): 백슬래시를 그대로 둔다 (Windows 경로)
    return "'" + s.replace("'", "") + "'"


def _toml_block(command: str, args: list[str], env: dict) -> str:
    lines = [f"[mcp_servers.{NAME}]", f"command = {_toml_lit(command)}",
             "args = [" + ", ".join(_toml_lit(a) for a in args) + "]", "",
             f"[mcp_servers.{NAME}.env]"]
    for k, v in env.items():
        lines.append(f"{k} = {_toml_lit(str(v))}")
    return "\n".join(lines) + "\n"


def _strip_toml_block(text: str) -> str:
    out, skip = [], False
    for line in text.splitlines(keepends=True):
        st = line.strip()
        if st.startswith("["):
            skip = st == f"[mcp_servers.{NAME}]" or st.startswith(f"[mcp_servers.{NAME}.")
        if not skip:
            out.append(line)
    return "".join(out).rstrip() + "\n" if out else ""


def target_path(target: str) -> str:
    if target == "claude":
        from .mcp import config_path
        return config_path()
    if target == "chatgpt":
        return _codex_config()
    raise SystemExit(f"알 수 없는 대상: {target} (claude | chatgpt)")


def status(target: str) -> str:
    p = target_path(target)
    if not os.path.exists(p):
        return f"{target}: 설정 파일 없음 ({p}) — 등록 안 됨"
    txt = open(p, encoding="utf-8-sig").read()
    if target == "claude":
        cfg = json.loads(txt) if txt.strip() else {}
        on = NAME in cfg.get("mcpServers", {})
    else:
        on = f"[mcp_servers.{NAME}]" in txt
    return f"{target}: {'등록됨' if on else '등록 안 됨'} ({p})"


def install(target: str, yes: bool = False) -> str:
    p = target_path(target)
    if not yes and not _ask(f"{target} 설정에 hwpai를 등록합니다 ({p}). 승인하시겠습니까?"):
        return "취소했습니다. 아무것도 바꾸지 않았습니다."
    cmd, args, env = _env_and_cmd()   # 승인 뒤에만 허용 폴더·등급 파일을 만든다
    old = open(p, encoding="utf-8-sig").read() if os.path.exists(p) else ""
    if old and not os.path.exists(p + ".bak"):   # 처음 상태의 보관본은 다시 등록해도 덮어쓰지 않는다
        open(p + ".bak", "w", encoding="utf-8").write(old)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if target == "claude":
        cfg = json.loads(old) if old.strip() else {}
        cfg.setdefault("mcpServers", {})[NAME] = {"command": cmd, "args": args, "env": env}
        new = json.dumps(cfg, ensure_ascii=False, indent=2)
    else:
        base = _strip_toml_block(old)
        new = (base + "\n" if base.strip() else "") + _toml_block(cmd, args, env)
    open(p + ".part", "w", encoding="utf-8").write(new)
    os.replace(p + ".part", p)
    how = ("등급 파일에 「공개」로 적은 문서만 AI 가 읽습니다" if env.get("HWPAI_GRADE_POLICY") == "deny"
           else "개인정보 꼴이 있는 문서는 사람이 확인한 뒤에만 AI 가 읽습니다")
    return (f"등록했습니다: {p} (기존 설정은 .bak 로 보관). {target} 앱을 다시 시작하세요.\n"
            f"  AI 가 다룰 수 있는 폴더: {env.get('HWPAI_MCP_ROOTS')}\n"
            f"  등급 없는 문서: {how}\n"
            f"  등급 파일: {env.get('HWPAI_GRADE_FILE')} · 기록: {os.path.join(env.get('HWPAI_GRADE_LOG', ''), 'hwpai_등급기록')}")


def remove(target: str, yes: bool = False) -> str:
    p = target_path(target)
    if not os.path.exists(p):
        return "설정 파일이 없어 할 일이 없습니다."
    if not yes and not _ask(f"{target} 설정에서 hwpai를 해제합니다 ({p}). 승인하시겠습니까?"):
        return "취소했습니다. 아무것도 바꾸지 않았습니다."
    old = open(p, encoding="utf-8-sig").read()
    open(p + ".removed.bak", "w", encoding="utf-8").write(old)
    if target == "claude":
        cfg = json.loads(old) if old.strip() else {}
        cfg.get("mcpServers", {}).pop(NAME, None)
        new = json.dumps(cfg, ensure_ascii=False, indent=2)
    else:
        new = _strip_toml_block(old)
    open(p + ".part", "w", encoding="utf-8").write(new)
    os.replace(p + ".part", p)
    return f"해제했습니다: {p} (해제 직전 설정은 .removed.bak 로 보관)."


def _ask(msg: str) -> bool:
    if not sys.stdin.isatty():
        return False
    ans = input(msg + " [y/N] ").strip().lower()
    return ans in ("y", "yes", "예", "네")
