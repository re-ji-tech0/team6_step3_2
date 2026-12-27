#!/usr/bin/env python3
"""IDOR のテスト（@pytest.mark.idor）を集めて動かす。PR のたびに CI が動かす。

使い方: python scripts/run-idor-tests.py [--install] [リポジトリの場所]   （0＝合格、1＝直す所がある）

- テストのファイルから上にたどり、最初に requirements.txt があるフォルダをアプリの場所とみなし、そこで動かす。
- --install（CI 用）: アプリごとに使い捨ての環境を作り、requirements.txt を入れてから動かす。
- テストが書かれていない API は見つけられない。API 表との見比べは、PR とリリース前に人か Kurosu がする。
- 失敗だけでなく、スキップされたテストと、書いてあるのに動かなかったテストも不合格にする。
"""
import ast
import os
import subprocess
import sys
import tempfile
import venv
import xml.etree.ElementTree as ET
from pathlib import Path

SKIP = {".git", ".venv", "venv", "node_modules", "site-packages", "__pycache__", ".next", "dist", "build", ".work"}


def idor_tests(path: Path) -> set:
    """@pytest.mark.idor(…) の付いたテストの関数名"""
    found = set()
    for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith("test"):
            marks = [d.func if isinstance(d, ast.Call) else d for d in fn.decorator_list]
            if any(isinstance(m, ast.Attribute) and m.attr == "idor" for m in marks):
                found.add(fn.name)
    return found


def find_apps(root: Path, errors: list) -> dict:
    """{アプリの場所: {(テストのファイル, 関数名)}}"""
    apps = {}
    for folder, dirs, files in os.walk(root):
        # 直下の scripts/ はキット自身の道具なので見ない
        dirs[:] = [d for d in dirs if d not in SKIP and not (Path(folder) == root and d in ("scripts", ".claude"))]
        for path in (Path(folder, f) for f in files if f.endswith(".py") and (f.startswith("test_") or f.endswith("_test.py"))):
            rel = path.relative_to(root).as_posix()
            try:
                names = idor_tests(path)
            except (SyntaxError, UnicodeDecodeError, ValueError):
                errors.append(f"{rel}: 読めないので、IDOR のテストがあるか分かりません")
                continue
            if not names:
                continue
            home = next((p for p in path.parents if p.is_relative_to(root) and (p / "requirements.txt").is_file()), None)
            if home is None:
                errors.append(f"{rel}: 上のフォルダに requirements.txt がないので動かせません")
                continue
            apps.setdefault(home, set()).update((path, n) for n in names)
    return apps


def run(home: Path, tests: set, install: bool, tmp: Path, label: str) -> list:
    py = sys.executable
    if install:
        venv.create(tmp / "venv", with_pip=True)
        py = str(tmp / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
        if subprocess.run([py, "-m", "pip", "install", "-q", "-r", "requirements.txt"], cwd=home).returncode:
            return [f"{label}: requirements.txt を入れられません"]
    report = tmp / "result.xml"
    files = sorted({str(p.relative_to(home)) for p, _ in tests})
    code = subprocess.run([py, "-m", "pytest", "-m", "idor", f"--junitxml={report}", *files], cwd=home).returncode
    errors = [f"{label}: IDOR のテストが失敗しました（pytest の終了コード {code}）"] if code else []
    ran = set()
    for case in ET.parse(report).iter("testcase") if report.is_file() else ():
        name = case.get("name", "").split("[")[0]
        if case.find("skipped") is not None:
            errors.append(f"{label}: {name} がスキップされました。IDOR のテストは必ず動かします")
        ran.update((part, name) for part in case.get("classname", "").split("."))
    if not code:
        errors += [f"{p.relative_to(home).as_posix()}: {n} が動いていません（pytest の設定を確かめる）"
                   for p, n in sorted(tests) if (p.stem, n) not in ran]
    return errors


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    args = [a for a in sys.argv[1:] if a != "--install"]
    root, errors = Path(args[0] if args else ".").resolve(), []
    apps = find_apps(root, errors)
    for home, tests in sorted(apps.items()):
        label = home.relative_to(root).as_posix()
        print(f"== {label}（IDOR のテスト {len(tests)} 件）")
        with tempfile.TemporaryDirectory() as tmp:
            errors += run(home, tests, "--install" in sys.argv, Path(tmp), label)
    for e in errors:
        print("✗ " + e)
    if errors:
        print(f"\n不合格: {len(errors)} 件。直し方は 03_手順書/08_IDORを防ぐ作り方.md")
        return 1
    print("合格: IDOR のテストがすべて通りました" if apps else "IDOR のテストがまだありません（動かす物が無いので合格。本人のデータを扱う API があるなら、テストを書く）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
