"""scripts/run-sca.py（部品の既知の穴を調べる）のテスト。外にはつながない。

実行: python -m pytest scripts/test_run_sca.py -q
"""
import datetime
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("run_sca", Path(__file__).with_name("run-sca.py"))
sca = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sca)


def pip(fix, **extra):
    return {"dependencies": [{"name": "demo", "version": "1.0", "vulns": [
        {"id": "PYSEC-1", "aliases": ["CVE-1", "GHSA-aaaa"], "fix_versions": fix}]} | extra]}


def npm(severity, fix):
    via = {"url": "https://github.com/advisories/GHSA-bbbb", "severity": severity, "range": "<2"}
    return {"vulnerabilities": {"demo": {"via": [via], "fixAvailable": fix}, "parent": {"via": ["demo"], "fixAvailable": fix}}}


def day(n):
    return (datetime.date.today() + datetime.timedelta(days=n)).isoformat()


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    def _run(files, output="{}"):
        for name, body in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
        out = output if isinstance(output, str) else json.dumps(output)
        monkeypatch.setattr(sca.shutil, "which", lambda _: "npm")
        monkeypatch.setattr(sca.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, out, "つながりません"))
        monkeypatch.setattr(sys, "argv", ["run-sca.py", str(tmp_path)])
        monkeypatch.setattr(sys.stdout, "reconfigure", lambda **k: None, raising=False)
        return sca.main(), capsys.readouterr().out
    return _run


REQ, LOCK, IGN = "app/requirements.txt", "web/package-lock.json", ".github/sca-ignore.txt"


@pytest.mark.parametrize("files, output, code, word", [
    ({}, "", 0, "まだありません"),
    ({REQ: ""}, {"dependencies": [{"name": "demo", "version": "1.0", "vulns": []}]}, 0, "合格"),
    ({REQ: ""}, pip(["1.1"]), 1, "直した版: 1.1"),
    ({REQ: ""}, pip([]), 0, "知らせるだけ"),
    ({"requirements-dev.txt": ""}, pip(["1.1"]), 1, "requirements-dev.txt"),
    ({LOCK: ""}, npm("high", True), 1, "GHSA-bbbb"),
    ({LOCK: ""}, npm("critical", {"name": "parent", "version": "3.0"}), 1, "parent を 3.0"),
    ({LOCK: ""}, npm("moderate", True), 0, "知らせるだけ"),
    ({LOCK: ""}, npm("high", False), 0, "直した版はまだ"),
    # 調べられなかったときは、合格にしない
    ({REQ: ""}, "", 1, "つながりません"),
    ({REQ: ""}, {"dependencies": [{"name": "demo", "skip_reason": "PyPI に無い"}]}, 1, "PyPI に無い"),
    ({LOCK: ""}, {"error": {"summary": "x"}}, 1, "不合格"),
    ({"web/package.json": "{}"}, "", 1, "package-lock.json がありません"),
    ({"uv.lock": ""}, "", 1, "調べられない形"),
    ({"node_modules/x/package.json": "{}"}, "", 0, "まだありません"),
    # 除外は、期限と理由があり、期限の中のときだけ効く
    ({REQ: "", IGN: f"ghsa-aaaa {day(0)} 使っていない"}, pip(["1.1"]), 0, "除外中"),
    ({REQ: "", IGN: f"GHSA-aaaa {day(-1)} 使っていない"}, pip(["1.1"]), 1, "期限"),
    ({REQ: "", IGN: f"GHSA-aaaa {day(9)}"}, pip(["1.1"]), 1, "1 行目"),
    ({REQ: "", IGN: "GHSA-aaaa 使っていない"}, pip(["1.1"]), 1, "1 行目"),
])
def test_result(run, files, output, code, word):
    got, out = run(files, output)
    assert (got, word in out) == (code, True), out
