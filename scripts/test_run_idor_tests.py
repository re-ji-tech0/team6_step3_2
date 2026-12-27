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
        """手本は通り、範囲や役割の確認の抜け・スキップ・動かないテスト・requirements.txt 無しで止まる。"""
        sql, test, mark = "app/customers_db.py", "tests/test_idor.py", '@pytest.mark.idor("GET /customers")\n'
        skip = "def test_list_shows_only_own_dept(login):\n"
        cases = {
            "合格: IDOR": (),
            "test_cannot_read_other_dept": ((sql, 'WHERE id = ? AND {where}", (customer_id, *args)).fetchone()',
                                             'WHERE id = ?", (customer_id,)).fetchone()'),),
            "test_cannot_change_other_dept": ((sql, 'sql = f"UPDATE customers SET name = ? WHERE id = ? AND {where}"\n    return _change(sql, (name, customer_id, *args)',
                                               'sql = "UPDATE customers SET name = ? WHERE id = ?"\n    return _change(sql, (name, customer_id)'),),
            "test_only_admin_can_delete": (("app/main.py", "admin: AdminUser", "admin: CurrentUser"),),
            "FAILED tests/test_idor.py::test_list_shows_only_own_dept": ((sql, 'return "1 = 0", ()', 'return "1 = 1", ()'),),
            "test_list_shows_only_own_dept がスキップされました": ((test, mark, mark + "@pytest.mark.skip\n"),),
            "スキップされました": ((test, skip, skip + "    pytest.skip()\n"),),
            "が動いていません": ((test, mark + "def test_list", "if False:\n  " + mark + "  def test_list"),
                                (test, "    assert [c[", "      assert [c["),
                                (test, "    assert login(UNKNOWN)", "      assert login(UNKNOWN)")),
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
