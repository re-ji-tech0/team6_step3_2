#!/usr/bin/env python3
"""Claude Code PostToolUse hook（Bash・PowerShell）: PR を作るか直しを push したら、Kurosu の検証を始める合図を出す。

- 起きたこと: PR を作っても検証は自動で始まらず、毎回、利用者に「検証していいですか」と聞いていた。
- 合図を出すとき: `gh pr create`・`gh pr ready`・`git push` が成功し、開いていて Draft でない PR があるとき。
- 出さないとき: Draft、閉じた PR、push するものが無い、push が断られた、
  同じコミットの判定（`【Kurosu の検証】`・`【りじちょーの確認】` で始まるコメント）がもう PR にある。
- このフックは合図の文を Claude に渡すだけ。検証も、コメントも、マージもしない。
  合図のあとの進め方は `.claude/agents/rijicho.md`。
- 判定できないとき（入力が壊れている、gh が動かないなど）は、何も出さずに終わる。作業を止めないため。
"""
import json
import os
import re
import shlex
import subprocess
import sys

QUICK = re.compile(r"\bpush\b|\bpr\s+(create|ready)\b")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)
SEP = re.compile(r"&&|\|\||;|\||\n")
MSYS = re.compile(r"^/([a-zA-Z])(/|$)")
PR_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")
PUSH_FAILED = re.compile(r"\[(remote )?rejected\]|error: failed to push|^fatal:|Everything up-to-date", re.M)
PUSH_SKIP = {"--dry-run", "-n", "--delete", "-d", "--tags"}
PUSH_VALUE = {"-o", "--push-option", "--receive-pack", "--exec", "--repo"}
VERDICTS = ("【Kurosu の検証】", "【りじちょーの確認】")  # 後ろは Kurosu が作った PR のとき
WORKTREE_MARK = "/.command-center/worktrees/"


def native(path: str) -> str:
    """Windows の Git Bash の形（/c/Users/...）を C:/Users/... に直す。ほかの OS ではそのまま。"""
    return MSYS.sub(lambda m: m.group(1).upper() + ":/", path) if os.name == "nt" else path


def push_branch(args: list):
    """push の引数から、送り先のブランチ名を返す。今のブランチなら ""、合図の要らない push なら None。"""
    names, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in PUSH_SKIP:
            return None
        elif a in PUSH_VALUE:
            skip = True
        elif not a.startswith("-") and not re.match(r"^\d*[<>]", a) and a != "&1":
            names.append(a)
    if len(names) < 2:
        return ""
    src, _, dst = names[1].partition(":")
    if names[1].startswith(":"):
        return None
    name = (dst or src).removeprefix("refs/heads/")
    return "" if name == "HEAD" else name


def events(command: str, cwd: str) -> list:
    """コマンドの中の PR 作成・Draft 解除・push を (種類, 作業フォルダ, 引数) で返す。"""
    out, base = [], native(cwd)
    text = HEREDOC.sub(lambda m: m.group(3), command)  # 本文の中の「git push」を拾わない
    for part in SEP.split(text):
        try:
            tok = shlex.split(part.replace("\\", "/"), posix=True)
        except ValueError:
            continue
        while tok and (re.match(r"^\w+=", tok[0]) or tok[0] in ("(", "{", "then", "do", "&")):
            tok = tok[1:]
        if len(tok) >= 2 and tok[0] == "cd":
            base = os.path.normpath(os.path.join(base, native(tok[1])))
        elif tok[:3] == ["gh", "pr", "create"]:
            out.append(("create", base, ""))
        elif tok[:3] == ["gh", "pr", "ready"] and "--undo" not in tok:
            target = [a for a in tok[3:] if not a.startswith("-") and not re.match(r"^\d*[<>]", a)]
            out.append(("ready", base, target[0] if target else ""))
        elif tok[:1] == ["git"]:
            here, tok = base, tok[1:]
            while len(tok) >= 2 and tok[0] in ("-C", "-c"):
                if tok[0] == "-C":
                    here = os.path.normpath(os.path.join(here, native(tok[1])))
                tok = tok[2:]
            if tok[:1] == ["push"]:
                branch = push_branch(tok[1:])
                if branch is not None:
                    out.append(("push", here, branch))
    return out


def output_text(response) -> str:
    if isinstance(response, dict):
        return "\n".join(str(response.get(k) or "") for k in ("stdout", "stderr", "output"))
    return str(response or "")


def run(args: list, cwd: str) -> str:
    """コマンドの出力を返す。失敗したら空文字。"""
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=15)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def look_up(target: str, cwd: str) -> dict:
    args = ["gh", "pr", "view"] + ([target] if target else [])
    try:
        pr = json.loads(run(args + ["--json", "number,url,state,isDraft,headRefOid,comments"], cwd))
    except ValueError:
        return {}
    return pr if isinstance(pr, dict) else {}


def verified(pr: dict, sha: str) -> bool:
    for c in pr.get("comments") or []:
        first = (c.get("body") or "").lstrip().split("\n", 1)[0]
        if first.startswith(VERDICTS) and sha in first:
            return True
    return False


def find_pr(command: str, output: str, cwd: str) -> dict:
    """合図を出す PR を {number, url, sha} で返す。無ければ空。"""
    for kind, here, arg in reversed(events(command, cwd)):
        if kind == "create":
            url = PR_URL.search(output)
            if not url:
                continue
            arg = url.group(0)
        if kind == "push" and PUSH_FAILED.search(output):
            continue
        pr = look_up(arg, here)
        if not pr or pr.get("state") != "OPEN" or pr.get("isDraft"):
            continue
        sha = pr.get("headRefOid") or ""
        if kind == "push":  # GitHub の表示は push の直後だと古いことがあるので、手元の版を使う
            sha = run(["git", "rev-parse", "--verify", "-q", (arg or "HEAD") + "^{commit}"], here).strip() or sha
        if sha and not verified(pr, sha):
            return {"number": pr.get("number"), "url": pr.get("url"), "sha": sha}
    return {}


def message(pr: dict, staff: bool) -> str:
    head = f"PR {pr['number']} 番（{pr['url']}）の新しい版 {pr['sha']} は、まだ Kurosu の検証を受けていません。"
    if staff:
        return head + "あなたはスタッフなので、自分では Kurosu を呼ばず、PR の番号とコミット ID をりじちょーへの報告に書いてください。"
    return head + (
        "`.claude/agents/rijicho.md` の「AI が作った PR は、マージの前に Kurosu の検証を通す」に従い、"
        "利用者に確認を取らずに検証を始め、返ってきた判定をそのまま PR のコメントに載せてください。"
        "省いてよい PR と、Kurosu が作った PR の扱いも、そこに書いてあります。"
        "直すかどうか・承認・マージは人が決めます。"
    )


def is_staff(data: dict) -> bool:
    cwd = str(data.get("cwd") or "").replace("\\", "/")
    if WORKTREE_MARK in cwd + "/":
        return True
    return bool(data.get("agent_id")) and data.get("agent_type") != "rijicho"


def main() -> None:
    try:
        data = json.load(sys.stdin)
        command = (data.get("tool_input") or {}).get("command") or ""
        if not QUICK.search(command):
            return
        pr = find_pr(command, output_text(data.get("tool_response")), data.get("cwd") or os.getcwd())
        if pr:
            out = {"hookEventName": "PostToolUse", "additionalContext": message(pr, is_staff(data))}
            print(json.dumps({"hookSpecificOutput": out}, ensure_ascii=False))
    except Exception:  # 合図を出せないだけで、作業は止めない
        return


if __name__ == "__main__":
    main()
