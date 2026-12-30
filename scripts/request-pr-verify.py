#!/usr/bin/env python3
"""Claude Code PostToolUse hook（Bash・PowerShell）: PR を作るか直しを push したら、Kurosu の検証を始めるよう知らせる。

- 起きたこと: PR を作っても検証は自動で始まらず、毎回、利用者に「検証していいですか」と聞いていた。
- 知らせるとき: `gh pr create`・`gh pr ready`・`git push` が成功し、開いていて Draft でない PR があるとき。
- 知らせないとき: Draft、閉じた PR、push するものが無い、push が断られた、
  同じコミットの判定（`【Kurosu の検証】`・`【りじちょーの確認】` で始まるコメント）がもう PR にある。
- このフックは Claude に文を渡すだけ。検証も、コメントも、マージもしない。
  知らせたあとの進め方は `.claude/agents/rijicho.md`。
- 対応していない形: 別名（alias）やスクリプトの中での push、`bash -c "git push"`、裏で動かしたコマンド、
  フルパスの `gh.exe`、`git --no-pager push`、`gh pr new`、PowerShell の `$url = gh pr create` と `try { git push }`。
  1 つのコマンドの中で、push に一度失敗してからやり直したときや、push のあとの別のコマンドが失敗したときも知らせない。
  これらの PR は、りじちょーが自分で気づいて検証を始める（`rijicho.md`）。
- 判定できないとき（入力が壊れている、引用符が閉じていない、gh が動かないなど）も、作業を止めずにすぐ終わる。
"""
import json
import os
import re
import subprocess
import sys

QUICK = re.compile(r"\bpush\b|\bpr\s+(create|ready)\b")
MSYS = re.compile(r"^/([a-zA-Z])(/|$)")
PR_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")
PUSH_FAILED = re.compile(r"\[(remote )?rejected\]|error: failed to push|^fatal:|Everything up-to-date", re.M)
HEREDOC = re.compile(r"<<(-?)[ \t]*(['\"]?)([\w.-]+)\2")
PUSH_SKIP = {"--dry-run", "-n", "--delete", "-d"}
PUSH_VALUE = {"-o", "--push-option", "--receive-pack", "--exec", "--repo"}
KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "{", "!", "time", "command", "nohup", "exec", "env"}
VERDICTS = ("【Kurosu の検証】", "【りじちょーの確認】")  # 後ろは Kurosu が作った PR のとき
WORKTREE_MARK = "/.command-center/worktrees/"
OPEN, CLOSE = "(", ")"  # かっこの中の cd を、外に影響させないための印


def native(path: str) -> str:
    """\\ を / に、Git Bash の形（/c/Users/...）を C:/Users/... に直す（後ろは Windows だけ）。"""
    path = path.replace("\\", "/")
    return MSYS.sub(lambda m: m.group(1).upper() + ":/", path) if os.name == "nt" else path


class Splitter:
    """コマンドを、引用符・ヒアドキュメント・$( ) を読み分けて、1 つずつの単語の並びに切る。"""

    def __init__(self, text: str):
        self.s = text.replace("\r\n", "\n")
        self.i = 0
        self.out = []

    def parse(self, closing: bool = False) -> list:
        """閉じかっこか終わりまで読む。結果は self.out に足す。"""
        s, words, word, skip_next, pending = self.s, [], None, False, []

        def end_word():
            nonlocal word, skip_next
            if word is not None:
                if skip_next:
                    skip_next = False
                else:
                    words.append(word)
            word = None

        def end_command():
            nonlocal words, skip_next
            end_word()
            if words:
                self.out.append(words)
            words, skip_next = [], False

        while self.i < len(s):
            c, rest = s[self.i], s[self.i : self.i + 2]
            if rest in ("\\\n", "`\n"):  # 行の続き（後ろは PowerShell）
                self.i += 2
            elif word is None and rest in ("@'", '@"') and s[self.i + 2 : self.i + 3] == "\n":  # PowerShell の複数行の文字列
                end = s.find("\n" + rest[1] + "@", self.i + 2)
                word, self.i = "", (len(s) if end < 0 else end + 3)
            elif c == "'":
                end = s.find("'", self.i + 1)
                end = len(s) if end < 0 else end
                word, self.i = (word or "") + s[self.i + 1 : end], end + 1
            elif c == '"':
                word = (word or "") + self.double_quoted()
            elif rest == "$(":
                self.i += 2
                self.nested()
                word = (word or "") + "$()"
            elif c == "`":
                end = s.find("`", self.i + 1)
                word, self.i = (word or "") + "$()", (len(s) if end < 0 else end + 1)
            elif c == "\\":
                nxt = s[self.i + 1 : self.i + 2]
                word = (word or "") + ("\\" + nxt if nxt.isalnum() or nxt == "." else nxt)
                self.i += 2
            elif c == "#" and word is None:
                end = s.find("\n", self.i)
                self.i = len(s) if end < 0 else end
            elif rest == "<<" and s[self.i : self.i + 3] != "<<<" and HEREDOC.match(s, self.i):
                m = HEREDOC.match(s, self.i)
                end_word()
                pending.append(m.group(3))
                self.i = m.end()
            elif c in "<>" or rest == "&>":  # 出力先の指定。次の単語はファイル名か番号なので読み飛ばす
                if word is not None and word.isdigit():
                    word = None
                end_word()
                while self.i < len(s) and s[self.i] in "<>&|":
                    self.i += 1
                skip_next = True
            elif c == "\n":
                end_command()
                self.i += 1
                for mark in pending:
                    self.skip_heredoc(mark)
                pending = []
            elif c in ";|&":
                end_command()
                self.i += 1
            elif c == "(" and word is None:
                end_command()
                self.i += 1
                self.nested()
            elif c == ")":
                self.i += 1
                if closing:
                    break
                end_command()
            elif c.isspace():
                end_word()
                self.i += 1
            else:
                word = (word or "") + c
                self.i += 1
        end_command()
        return self.out

    def nested(self) -> None:
        self.out.append(OPEN)
        self.parse(closing=True)
        self.out.append(CLOSE)

    def double_quoted(self) -> str:
        s, text = self.s, ""
        self.i += 1
        while self.i < len(s) and s[self.i] != '"':
            if s[self.i] == "\\" and s[self.i + 1 : self.i + 2] in tuple('"\\$`\n'):
                text += s[self.i + 1]
                self.i += 2
            elif s.startswith("$(", self.i):
                self.i += 2
                self.nested()
                text += "$()"
            else:
                text += s[self.i]
                self.i += 1
        self.i += 1
        return text

    def skip_heredoc(self, mark: str) -> None:
        while self.i < len(self.s):
            end = self.s.find("\n", self.i)
            end = len(self.s) if end < 0 else end
            line, self.i = self.s[self.i : end], end + 1
            if line.strip() == mark:
                return


def strip_prefix(tok: list) -> list:
    """`if`・`VAR=値`・`timeout 60` など、本当のコマンドの前に付くものを外す。"""
    while tok:
        if tok[0] in KEYWORDS or re.match(r"^\w+=", tok[0]):
            tok = tok[1:]
        elif tok[0] == "timeout":
            tok = tok[1:]
            while tok and tok[0].startswith("-"):
                tok = tok[2:] if tok[0] in ("-k", "-s") else tok[1:]
            tok = tok[1:]
        else:
            break
    return [re.sub(r"\.exe$", "", tok[0])] + tok[1:] if tok else tok


def move(bases: list, path: str, cd: bool = True) -> list:
    """cd や -C の先の候補を、多くても 2 つ返す。

    フックに渡る cwd は、cd する前の場所のことも、したあとの場所のこともある。
    そこで「cwd から順に動いた先」と「cwd そのもの」の 2 つを候補にし、git の作業フォルダである方を使う。
    `git -C` は cwd を変えないので、それぞれの候補から動いた先だけにする。
    """
    path = os.path.expanduser(os.path.expandvars(path))
    if "$" in path or path in ("", "-"):
        return bases
    path = native(path)
    if os.path.isabs(path) or re.match(r"^[a-zA-Z]:/", path):
        return [os.path.normpath(path)]
    if not cd:
        return [os.path.normpath(os.path.join(b, path)) for b in bases]
    moved = os.path.normpath(os.path.join(bases[0], path))
    return [moved] + [b for b in bases[-1:] if b != moved]


def push_refs(args: list) -> list:
    """push の引数から [(送り元, 送り先のブランチ)] を返す。送り先が "" なら今のブランチ。送り元が "" なら分からない。"""
    names, skip, tags = [], False, False
    for a in args:
        if skip:
            skip = False
        elif a in PUSH_SKIP:
            return []
        elif a in PUSH_VALUE:
            skip = True
        elif a == "--tags":
            tags = True
        elif not a.startswith("-"):
            names.append(a)
    if len(names) < 2:
        return [] if tags else [("HEAD", "")]
    refs = []
    for ref in names[1:]:
        src, colon, dst = ref.lstrip("+").partition(":")
        dst = (dst if colon else src).removeprefix("refs/heads/")
        if not src or not dst or dst.startswith("refs/tags/"):
            continue
        if dst == "HEAD" or "$" in dst:
            refs.append(("HEAD" if not colon or "$" not in src else "", ""))
        else:
            refs.append(("" if "$" in src else src, dst))
    return refs


def events(command: str, cwd: str) -> list:
    """コマンドの中の PR 作成・Draft 解除・push を {kind, dirs, target, src, repo} で返す。"""
    out, bases, stack = [], [native(cwd)], []
    for tok in Splitter(command).parse():
        if tok == OPEN:
            stack.append(bases)
            continue
        if tok == CLOSE:
            bases = stack.pop() if stack else bases
            continue
        tok = strip_prefix(tok)
        if len(tok) >= 2 and tok[0] in ("cd", "Set-Location"):
            bases = move(bases, tok[1])
        elif tok[:1] == ["gh"]:
            args, repo, k = [], "", 1
            while k < len(tok):
                if tok[k] in ("-R", "--repo") and k + 1 < len(tok):
                    repo, k = tok[k + 1], k + 1
                else:
                    args.append(tok[k])
                k += 1
            if args[:2] == ["pr", "create"] and "--dry-run" not in args:
                out.append({"kind": "create", "dirs": bases, "target": "", "src": "", "repo": ""})
            elif args[:2] == ["pr", "ready"] and "--undo" not in args:
                names = [a for a in args[2:] if not a.startswith("-") and "$" not in a]
                out.append({"kind": "ready", "dirs": bases, "target": names[0] if names else "", "src": "", "repo": repo})
        elif tok[:1] == ["git"]:
            here, tok = bases, tok[1:]
            while len(tok) >= 2 and tok[0] in ("-C", "-c"):
                here = move(here, tok[1], cd=False) if tok[0] == "-C" else here
                tok = tok[2:]
            if tok[:1] == ["push"]:
                for src, dst in push_refs(tok[1:]):
                    out.append({"kind": "push", "dirs": here, "target": dst, "src": src, "repo": ""})
    return out


def output_text(response) -> str:
    if isinstance(response, dict):
        return "\n".join(str(response.get(k) or "") for k in ("stdout", "stderr", "output"))
    return str(response or "")


def run(args: list, cwd: str) -> str:
    """コマンドの出力を返す。失敗したら空文字。"""
    try:
        r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def pick_dir(dirs: list) -> str:
    for d in dirs:
        if run(["git", "rev-parse", "--is-inside-work-tree"], d).strip() == "true":
            return d
    return ""


def look_up(target: str, repo: str, cwd: str) -> dict:
    args = ["gh", "pr", "view"] + ([target] if target else []) + (["-R", repo] if repo else [])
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
    """検証を始める PR を {number, url, sha} で返す。無ければ空。"""
    for e in reversed(events(command, cwd)):
        target = e["target"]
        if e["kind"] == "create":
            urls = PR_URL.findall(output)
            if not urls:
                continue
            target = urls[-1]
        if e["kind"] == "push" and PUSH_FAILED.search(output):
            continue
        here = pick_dir(e["dirs"])
        if not here:
            continue
        pr = look_up(target, e["repo"], here)
        if not pr or pr.get("state") != "OPEN" or pr.get("isDraft"):
            continue
        sha = pr.get("headRefOid") or ""
        if e["src"]:  # GitHub の表示は push の直後だと古いことがあるので、送り元のコミットを使う
            sha = run(["git", "rev-parse", "--verify", "-q", e["src"] + "^{commit}"], here).strip() or sha
        if sha and not verified(pr, sha):
            return {"number": pr.get("number"), "url": pr.get("url"), "sha": sha}
    return {}


def message(pr: dict, staff: bool) -> str:
    head = f"PR {pr['number']}番（{pr['url']}）の新しいコミット {pr['sha']} は、まだ Kurosu の検証を受けていません。"
    if staff:
        return head + "あなたはスタッフなので、自分では Kurosu を呼ばず、PR の番号とコミット ID をりじちょーへの報告に書いてください。"
    return head + (
        "`.claude/agents/rijicho.md` の「AI が作った PR は、マージの前に Kurosu の検証を通す」に従い、"
        "利用者に確認を取らずに検証を始め、返ってきた判定をそのまま PR のコメントに載せてください。"
        "検証を省いてよい PR と、Kurosu が作った PR の扱いも、そこに書いてあります。"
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
    except Exception:  # 知らせられないだけで、作業は止めない
        return


if __name__ == "__main__":
    main()
