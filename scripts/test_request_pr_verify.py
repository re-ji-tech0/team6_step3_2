"""PR を作るか push したときの、Kurosu の検証の合図（request-pr-verify.py）のテスト。GitHub には触らない。

実行: python -m pytest scripts/test_request_pr_verify.py -q
"""
import importlib.util
import io
import json
import os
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
    """フックを 1 回動かし、合図の文（無ければ空）と、gh に渡した引数を返す。"""

    def _call(command, output="", pr=None, local=NEW, **extra):
        asked = []
        info = {"number": 7, "url": URL, "state": "OPEN", "isDraft": False, "headRefOid": OLD, "comments": []}
        info.update(pr or {})

        def fake_run(args, cwd):
            asked.append((args, cwd))
            return local + "\n" if args[0] == "git" else ("" if pr is False else json.dumps(info))

        monkeypatch.setattr(hook, "run", fake_run)
        data = {"cwd": "/repo", "tool_input": {"command": command}, "tool_response": {"stdout": output, "stderr": ""}}
        data.update(extra)
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(data)))
        hook.main()
        out = capsys.readouterr().out
        return (json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""), asked

    return _call


# 合図を出す
def test_create(call):
    msg, asked = call("gh pr create --title x --body-file b.md", URL + "\n")
    assert "PR 7 番" in msg and OLD in msg and "確認を取らずに" in msg
    assert URL in asked[0][0]


def test_push_uses_local_commit(call):  # GitHub の表示が古くても、手元の版で合図を出す
    msg, _ = call("git push", "a..b  feat -> feat")
    assert NEW in msg and OLD not in msg


def test_ready(call):
    msg, asked = call("gh pr ready 7")
    assert OLD in msg and "7" in asked[0][0]


def test_push_and_create_in_one_command(call):
    msg, _ = call("git push -u origin feat 2>&1 | tail -3 && gh pr create --fill", URL)
    assert msg.count("PR 7 番") == 1


def test_old_verdict_does_not_count(call):  # 前の版の合格は使わない
    msg, _ = call("git push", pr={"comments": [{"body": f"【Kurosu の検証】合格（対象 {OLD}）"}]})
    assert NEW in msg


# 合図を出さない
@pytest.mark.parametrize("command", [
    "git status", "git push --dry-run", "git push origin --delete feat", "git push origin :feat", "git push --tags",
    "gh pr view 7", "gh pr ready 7 --undo", "echo 'git push'", "git commit -m 'git push の説明'",
    "git commit -F - <<'EOF'\ngit push\ngh pr create\nEOF",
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


@pytest.mark.parametrize("pr", [{"isDraft": True}, {"state": "MERGED"}, {"state": "CLOSED"}, False])
def test_no_target_pr(call, pr):
    assert call("git push", pr=pr)[0] == ""


@pytest.mark.parametrize("head", ["【Kurosu の検証】", "【りじちょーの確認】"])
def test_already_verified(call, head):
    done = {"comments": [{"body": f"{head}不合格（対象 {NEW}）\n\n本文"}]}
    assert call("git push", pr=done)[0] == ""


def test_create_without_url(call):
    assert call("gh pr create --web", "Opening in your browser")[0] == ""


# どこの、どのブランチか
@pytest.mark.parametrize("command,cwd,branch", [
    ("git -C sub push", "/repo/sub", None),
    ("cd sub && git push", "/repo/sub", None),
    ("git push origin HEAD", "/repo", None),
    ("git push -u origin feat/x", "/repo", "feat/x"),
    ("git push origin HEAD:refs/heads/feat/x", "/repo", "feat/x"),
    ("git push origin feat/x 2>&1", "/repo", "feat/x"),
])
def test_where(call, command, cwd, branch):
    _, asked = call(command)
    args, where = asked[0]
    assert os.path.normpath(where) == os.path.normpath(cwd)
    assert args[3] == (branch or "--json")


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


def test_registered():
    with open(os.path.join(D, "..", ".claude", "settings.json"), encoding="utf-8") as f:
        post = json.load(f)["hooks"]["PostToolUse"]
    assert any("request-pr-verify.py" in h["command"] for e in post for h in e["hooks"])
    assert {t for e in post for t in e["matcher"].split("|")} == {"Bash", "PowerShell"}
