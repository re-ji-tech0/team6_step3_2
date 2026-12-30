"""PR を作るか push したときの、Kurosu の検証の知らせ（request-pr-verify.py）のテスト。GitHub には触らない。

実行: python -m pytest scripts/test_request_pr_verify.py -q
"""
import importlib.util
import io
import json
import os
import subprocess
import sys

import pytest

D = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("request_pr_verify", os.path.join(D, "request-pr-verify.py"))
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

URL = "https://github.com/example/app/pull/7"
OLD, NEW = "a" * 40, "b" * 40


@pytest.fixture
def call(monkeypatch, capsys):
    """フックを 1 回動かし、知らせる文（無ければ空）と、git・gh に渡した引数を返す。"""

    def _call(command, output="", pr=None, local=NEW, repos=None, stderr="", **extra):
        asked = []
        info = {"number": 7, "url": URL, "state": "OPEN", "isDraft": False, "headRefOid": OLD, "comments": []}
        info.update(pr or {})

        def fake_run(args, cwd):
            if args[:3] == ["git", "rev-parse", "--is-inside-work-tree"]:
                return "true\n" if repos is None or os.path.normpath(cwd) in repos else ""
            asked.append((args, cwd))
            if args[0] == "git":
                return local + "\n"
            wanted = args[args.index("--json") + 1].split(",")  # 本物の gh と同じく、頼まれた項目だけを返す
            return "" if pr is False else json.dumps({k: info[k] for k in wanted})

        monkeypatch.setattr(hook, "run", fake_run)
        data = {"cwd": "/repo", "tool_input": {"command": command}, "tool_response": {"stdout": output, "stderr": stderr}}
        data.update(extra)
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data)))
        hook.main()
        out = capsys.readouterr().out
        if not out:
            return "", asked
        result = json.loads(out)["hookSpecificOutput"]
        assert result["hookEventName"] == "PostToolUse"  # 違うと Claude Code が文を受け取らない
        return result["additionalContext"], asked

    return _call


# 知らせる
def test_create_url_in_stderr(call):
    assert "PR 7番" in call("gh pr create --fill", stderr=URL)[0]


def test_create(call):
    msg, asked = call("gh pr create --title x --body-file b.md", URL + "\n")
    assert "PR 7番" in msg and OLD in msg and "確認を取らずに" in msg
    assert URL in asked[0][0]


def test_push_uses_local_commit(call):  # GitHub の表示が古くても、手元のコミットで知らせる
    msg, _ = call("git push", "a..b  feat -> feat")
    assert NEW in msg and OLD not in msg


def test_ready(call):
    msg, asked = call("gh pr ready 7")
    assert OLD in msg and "7" in asked[0][0]


def test_push_and_create_in_one_command(call):
    msg, _ = call("git push -u origin feat 2>&1 | tail -3 && gh pr create --fill", URL)
    assert msg.count("PR 7番") == 1


def test_create_after_push_with_nothing_to_send(call):  # push の「送るものが無い」を、PR の作成の失敗と取り違えない
    assert "PR 7番" in call("git push; gh pr create --fill", "Everything up-to-date\n" + URL)[0]


def test_old_verdict_does_not_count(call):  # 前のコミットの合格は使わない
    msg, _ = call("git push", pr={"comments": [{"body": f"【Kurosu の検証】合格（対象 {OLD}）"}]})
    assert NEW in msg


# 知らせない
@pytest.mark.parametrize("command", [
    "git status", "git push --dry-run", "git push origin --delete feat", "git push origin :feat", "git push --tags",
    "gh pr view 7", "gh pr ready 7 --undo", "echo 'git push'", "git commit -m 'git push の説明'",
    "git commit -F - <<'EOF'\ngit push\ngh pr create\nEOF",
    'grep -rnE "foo|git push|bar" docs', 'echo "a && git push && b"', 'git commit -m "題\n\ngit push\n"',
    "echo x # git push", "ls # 説明; git push", "cat <<EOF\n$(date)\ngit push\nEOF", "git push origin tag:refs/tags/v1", "gh pr create --dry-run",
])
def test_not_a_push(call, command):
    msg, asked = call(command, URL)
    assert msg == "" and asked == []


@pytest.mark.parametrize("output", [
    "Everything up-to-date", " ! [rejected]  feat -> feat (fetch first)", " ! [remote rejected] main -> main",
    "error: failed to push some refs", "fatal: unable to access",
])
def test_push_failed(call, output):  # `| tail` で成功に見えるときも含む
    assert call("git push 2>&1 | tail -3", output)[0] == ""
    assert call("git push || true", stderr=output)[0] == ""


@pytest.mark.parametrize("pr", [{"isDraft": True}, {"state": "MERGED"}, {"state": "CLOSED"}, False])
def test_no_target_pr(call, pr):
    assert call("git push", pr=pr)[0] == ""


@pytest.mark.parametrize("head", ["【Kurosu の検証】", "【りじちょーの確認】"])  # 決まりの文書と同じ文字。コードからは読まない
def test_already_verified(call, head):
    done = {"comments": [{"body": f"{head}不合格（対象 {NEW}）\n\n本文"}]}
    assert call("git push", pr=done)[0] == ""


@pytest.mark.parametrize("body", ["【要人レビュー】対象 {}", "{} を直しました", "【Kurosu の検証】合格\n対象 {}"])
def test_other_comment_is_not_a_verdict(call, body):  # 判定の見出しと、1 行目のコミット ID がそろったものだけを数える
    assert NEW in call("git push", pr={"comments": [{"body": body.format(NEW)}]})[0]


# PR の本文や題名を、コマンドに直接書く形
@pytest.mark.parametrize("command", [
    "gh pr create --title \"t\" --body \"$(cat <<'EOF'\n## a\n- it's | b; (c) && \"d\"\nEOF\n)\"",
    'gh pr create --title "a; b && c" --body "1 行目\n\n| 表 | x |"',
    "gh pr create --title t --body @'\nit's | a\ngit status\n'@",
    "gh pr create `\n  --title t `\n  --body b",
    "gh pr create \\\n  --title t \\\n  --body b",
    "gh pr create --title t --body-file - <<'EOF'\n本文 \"\nEOF",
    "URL=$(gh pr create --fill) && echo $URL",
    "gh.exe pr create --fill",
])
def test_create_forms(call, command):
    assert "PR 7番" in call(command, URL)[0]


@pytest.mark.parametrize("command", [
    "git commit -m x\ngit push", "if git push; then echo ok; fi", "timeout 60 git push", "timeout -k 5 60 git push", "GIT_TRACE=1 git push", "(git push)",
    "git push 2>&1 | tail -3", "git push > log.txt", "git push &> log.txt", "git status; git push", "git push origin feat --tags",
])
def test_push_forms(call, command):
    assert NEW in call(command)[0]


def test_create_without_url(call):
    assert call("gh pr create --web", "Opening in your browser")[0] == ""


# どこの、どのブランチか
@pytest.mark.parametrize("command,cwd,branch", [
    ("git -C sub push", "/repo/sub", None),
    ("cd sub && git push", "/repo/sub", None),
    ("(cd sub && git push)", "/repo/sub", None),
    ("cd a && cd b && git push", "/repo/a/b", None),
    ("cd a && git -C b push", "/repo/a/b", None),
    ("(cd sub && ls) && git push", "/repo", None),
    ('cd "$NO_SUCH_DIR_X" && git push', "/repo", None),
    ("git push origin HEAD", "/repo", None),
    ("git push -u origin feat/x", "/repo", "feat/x"),
    ("git push origin HEAD:refs/heads/feat/x", "/repo", "feat/x"),
    ("git push origin feat/x 2>&1", "/repo", "feat/x"),
    ('git push -u origin "$(git branch --show-current)"', "/repo", None),
])
def test_where(call, command, cwd, branch):
    _, asked = call(command)
    args, where = next(a for a in asked if a[0][0] == "gh")
    assert os.path.normpath(where) == os.path.normpath(cwd)
    assert args[3] == (branch or "--json")


def test_cwd_is_already_moved(call):  # cd のあとの場所が cwd として渡ったとき
    here = os.path.normpath("/repo/sub")
    msg, asked = call("cd sub && git push", cwd=here, repos=[here])
    assert NEW in msg and {os.path.normpath(where) for _, where in asked} == {here}


def test_cwd_is_already_moved_with_dash_c(call):
    here = os.path.normpath("/repo/sub/x")
    msg, asked = call("cd sub && git -C x push", cwd="/repo/sub", repos=[here])
    assert NEW in msg and {os.path.normpath(where) for _, where in asked} == {here}


def test_many_cd_does_not_explode():  # 候補が cd のたびに倍になり、時間切れになったことがある
    found = hook.events("".join(f"cd d{i} && " for i in range(200)) + "git push", "/repo")
    assert len(found) == 1 and len(found[0]["dirs"]) == 2


def test_project_dir_variable(call, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/other")
    _, asked = call('cd "$CLAUDE_PROJECT_DIR" && git push')
    assert os.path.normpath(asked[0][1]) == os.path.normpath("/other")


@pytest.mark.parametrize("command,src", [
    ("git push", "HEAD"), ("git push origin HEAD:feat/x", "HEAD"), ("git push origin +tmp:feat/x", "tmp"), ("git push origin feat/x", "feat/x"),
])
def test_commit_comes_from_source(call, command, src):  # 送り先と同じ名前の、手元の古いブランチを見ない
    _, asked = call(command)
    assert [a[-1] for a, _ in asked if a[0] == "git"] == [src + "^{commit}"]


def test_unknown_source_uses_github(call):  # 送り元が変数で分からないときは、GitHub の表示を使う
    msg, asked = call('git push origin "$SHA:feat/x"')
    assert OLD in msg and "feat/x" in asked[0][0]


@pytest.mark.parametrize("os_name,path,want", [
    ("nt", "/c/work/app", "C:/work/app"), ("nt", "C:\\work\\app", "C:/work/app"), ("posix", "/c/work/app", "/c/work/app"),
])
def test_native(monkeypatch, os_name, path, want):
    monkeypatch.setattr(hook.os, "name", os_name)
    got = hook.native(path)
    monkeypatch.undo()
    assert got == want


def test_windows_path_in_cd():
    assert hook.events("cd 'C:\\work\\app' && git push", "/repo")[0]["dirs"] == [os.path.normpath("C:/work/app")]


# だれに出すか
@pytest.mark.parametrize("extra", [
    {"agent_id": "x", "agent_type": "terao"},
    {"cwd": "/repo/.command-center/worktrees/7-terao"},
    {"cwd": "C:\\repo\\.command-center\\worktrees\\7-terao"},
])
def test_staff_reports_to_rijicho(call, extra):
    msg, _ = call("git push", **extra)
    assert "自分では Kurosu を呼ばず" in msg and "確認を取らずに" not in msg


def test_rijicho_as_agent_starts(call):
    assert "確認を取らずに" in call("git push", agent_id="x", agent_type="rijicho")[0]


# 壊れても止めない
@pytest.mark.parametrize("stdin", ["{", "[]", "null", '{"tool_input": null}', '{"tool_input": {"command": "git push"}, "cwd": 1}'])
def test_broken_input(monkeypatch, capsys, stdin):
    monkeypatch.setattr(hook, "run", lambda *a: "")
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    hook.main()
    assert capsys.readouterr().out == ""


# git や gh を動かすところ（run を置き換えずに試す）
def test_run_returns_output(tmp_path):
    assert hook.run([sys.executable, "-c", "print('ok')"], str(tmp_path)).strip() == "ok"


def test_run_ignores_output_of_failed_command(tmp_path):
    assert hook.run([sys.executable, "-c", "print('x'); raise SystemExit(1)"], str(tmp_path)) == ""


def test_run_without_command(tmp_path):
    assert hook.run(["no-such-command-x"], str(tmp_path)) == ""


def test_run_gives_up_when_slow(monkeypatch, tmp_path):
    limits = []

    def slow(args, **kw):
        limits.append(kw.get("timeout"))
        raise subprocess.TimeoutExpired(args, kw.get("timeout"))

    monkeypatch.setattr(hook.subprocess, "run", slow)
    assert hook.run(["gh"], str(tmp_path)) == "" and limits == [10]


@pytest.mark.parametrize("command", [
    "git push 'x", 'git push "x', "git push $(x", "git push `x", "git push <<EOF\nx", "git push @'\nx", "git push (x", "git push \\",
])
def test_unclosed_input_ends(tmp_path, command):  # 終わらなくなると、作業が止まる
    data = json.dumps({"cwd": str(tmp_path), "tool_input": {"command": command}, "tool_response": {}})
    r = subprocess.run([sys.executable, hook.__file__], input=data, capture_output=True, text=True, encoding="utf-8",
                       timeout=10, env={**os.environ, "PYTHONUTF8": "1", "GIT_CEILING_DIRECTORIES": str(tmp_path.parent)})
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


def test_registered():
    with open(os.path.join(D, "..", ".claude", "settings.json"), encoding="utf-8") as f:
        post = json.load(f)["hooks"]["PostToolUse"]
    assert any("request-pr-verify.py" in h["command"] for e in post for h in e["hooks"])
    assert {t for e in post for t in e["matcher"].split("|")} == {"Bash", "PowerShell"}
