"""scripts/run-idor-tests.py（IDOR のテストを動かす）と、手順書 08 の手本のテスト。

実行: python -m pytest scripts/test_run_idor_tests.py -q
手本を土台にし、1 か所ずつ穴を開けて、止まることを確かめる。
"""
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUIDE = (ROOT / "03_手順書" / "08_IDORを防ぐ作り方.md").read_text(encoding="utf-8")


def sample() -> dict:
    return dict(re.findall(r"<!-- sample: (\S+\.py) -->\n```python\n(.*?)```", GUIDE, re.S))


def write(root: str, files: dict):
    for name, body in files.items():
        p = Path(root, name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")


class RunIdorTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("fastapi") and importlib.util.find_spec("httpx"), "fastapi が無い")
    def test_run_idor_tests(self):
        """手本は通り、SQL の条件の抜け・スキップ・動かないテスト・requirements.txt 無しで止まる。"""
        sql, test, mark = "app/records_db.py", "tests/test_idor.py", '@pytest.mark.idor("GET /records")\n'
        skip = "def test_list_shows_only_own(login):\n"
        cases = {
            "合格: IDOR": (),
            "test_cannot_read_others": ((sql, 'AND owner_id = ?", (record_id, owner_id)', '", (record_id,)'),),
            "test_list_shows_only_own がスキップされました": ((test, mark, mark + "@pytest.mark.skip\n"),),
            "スキップされました": ((test, skip, skip + "    pytest.skip()\n"),),
            "が動いていません": ((test, mark + "def test_list", "if False:\n  " + mark + "  def test_list"),
                                (test, "    assert [r[", "      assert [r[")),
            "requirements.txt がない": None,
        }
        for word, change in cases.items():
            files = {f"src/api/{k}": v for k, v in sample().items()}
            if change is not None:
                files["src/api/requirements.txt"] = "fastapi\nhttpx\npytest\n"
            for name, old, new in change or ():
                self.assertIn(old, files["src/api/" + name])
                files["src/api/" + name] = files["src/api/" + name].replace(old, new)
            with self.subTest(word), tempfile.TemporaryDirectory() as t:
                write(t, files)
                r = subprocess.run([sys.executable, str(ROOT / "scripts" / "run-idor-tests.py"), t],
                                   capture_output=True, text=True, encoding="utf-8",
                                   env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})
                self.assertIn(word, r.stdout, r.stderr)
                self.assertEqual(r.returncode, 0 if change == () else 1, r.stdout)


if __name__ == "__main__":
    unittest.main()
