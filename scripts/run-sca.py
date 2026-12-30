#!/usr/bin/env python3
"""使う部品（ライブラリ）に、既知の穴が無いかを調べる（SCA）。部品の一覧を変えた PR で CI が動かす。

使い方: python scripts/run-sca.py [リポジトリの場所]   （0＝合格、1＝直す所がある）
先に入れる物: python -m pip install pip-audit （Python の部品）、Node.js （npm の部品）

- 止める: 直した版がある穴。Python は全部、npm は深刻度が high と critical だけ（pip-audit は深刻度を返さない）。
- 知らせるだけ: 直した版が無い穴と、npm の moderate 以下。
- 調べられなかったときは、合格にせず止める。
- 直せない穴は .github/sca-ignore.txt に、期限と理由を書いて外す。
- 部品の名前と版は PyPI・npm に送られる。コードやデータは送らない。
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SKIP = {".git", ".venv", "venv", "node_modules", "site-packages", "__pycache__", ".next", "dist", "build", ".work"}
UNSUPPORTED = {"uv.lock", "poetry.lock", "Pipfile.lock", "yarn.lock", "pnpm-lock.yaml"}
IGNORE = ".github/sca-ignore.txt"


def find(root: Path, errors: list) -> list:
    """調べる一覧（requirements*.txt と package-lock.json）"""
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for name in sorted(files):
            path = Path(folder, name)
            rel = path.relative_to(root).as_posix()
            if re.fullmatch(r"requirements.*\.txt", name) or name == "package-lock.json":
                found.append(path)
            elif name in UNSUPPORTED:
                errors.append(f"{rel}: この道具では調べられない形です（requirements.txt か package-lock.json にするか、道具を直す）")
            elif name == "package.json" and not any((p / "package-lock.json").is_file() for p in path.parents if p.is_relative_to(root)):
                errors.append(f"{rel}: package-lock.json がありません（npm install で作り、コミットする）")
    return found


def read_ignore(root: Path, errors: list) -> set:
    """期限の切れていない除外の ID"""
    path, ids = root / IGNORE, set()
    for no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines() if path.is_file() else [], 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split(maxsplit=2)
        try:
            limit = datetime.date.fromisoformat(parts[1])
            if len(parts) < 3:
                raise ValueError
        except (IndexError, ValueError):
            errors.append(f"{IGNORE} の {no} 行目: 「ID 期限(YYYY-MM-DD) 理由」の形で書いてください")
            continue
        if limit >= datetime.date.today():
            ids.add(parts[0].upper())
        else:
            print(f"△ {parts[0]}: 除外の期限（{limit}）が切れました")
    return ids


def parse_pip(data: dict) -> list:
    """[(部品, ID の一覧（先頭を表示する）, 止めるか, 直し方)]"""
    rows = []
    for dep in data["dependencies"]:
        if "skip_reason" in dep:
            raise ValueError(f"{dep['name']} を調べられません: {dep['skip_reason']}")
        for v in dep["vulns"]:
            fixed = v.get("fix_versions") or []
            rows.append((f"{dep['name']} {dep['version']}", [v["id"], *v.get("aliases", [])], bool(fixed),
                         "直した版: " + "・".join(fixed) if fixed else "直した版はまだありません"))
    return rows


def parse_npm(data: dict) -> list:
    if "vulnerabilities" not in data:
        raise ValueError(str(data.get("message") or data.get("error") or "結果の形が違います"))
    rows = []
    for name, item in data["vulnerabilities"].items():
        for v in (v for v in item["via"] if isinstance(v, dict)):
            fix = item["fixAvailable"]
            how = ("直した版はまだありません" if not fix else "npm の案内: npm audit fix" if fix is True
                   else f"npm の案内: {fix['name']} を {fix['version']} に")
            rows.append((name, [v["url"].rsplit("/", 1)[-1]], bool(fix) and v["severity"] in ("high", "critical"), how))
    return rows


def audit(path: Path) -> list:
    if path.name == "package-lock.json":
        npm = shutil.which("npm")
        if not npm:
            raise ValueError("npm がありません（Node.js を入れる）")
        cmd, parse = [npm, "audit", "--json", "--package-lock-only"], parse_npm
    else:
        cmd, parse = [sys.executable, "-m", "pip_audit", "-r", path.name, "-f", "json", "--progress-spinner", "off"], parse_pip
    # 穴があると終了コードは 1 になる。調べられなかったときとの違いは、結果の JSON が読めるかで見る
    r = subprocess.run(cmd, cwd=path.parent, capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        data = json.loads(r.stdout)
    except ValueError:
        raise ValueError("調べられませんでした\n" + (r.stderr.strip()[-1500:] or f"終了コード {r.returncode}")) from None
    return parse(data)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    root, errors = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve(), []
    ignored, files = read_ignore(root, errors), find(root, errors)

    def one(path):
        try:
            return audit(path)
        except (ValueError, KeyError, TypeError, OSError) as e:
            return e

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(one, files))
    for path, rows in zip(files, results):
        rel = path.relative_to(root).as_posix()
        if isinstance(rows, Exception):
            errors.append(f"{rel}: {rows}")
            continue
        print(f"== {rel}（既知の穴 {len({ids[0] for _, ids, _, _ in rows})} 件）")
        groups = {}  # 部品ごとに 1 行にまとめる
        for part, ids, stop, how in rows:
            kind = "－ 除外中" if {i.upper() for i in ids} & ignored else "✗" if stop else "△ 知らせるだけ"
            shown, hows = groups.setdefault((kind, part), ([], []))
            if ids[0] not in shown:  # pip-audit は同じ穴を 2 回返すことがある
                shown.append(ids[0])
                hows.append(how)
        for (kind, part), (shown, hows) in groups.items():
            text = f"{rel}: {part} に {len(shown)} 件（{'、'.join(dict.fromkeys(hows)).replace('、直した版: ', '・')}）{' '.join(shown)}"
            if kind == "✗":
                errors.append(text)
            else:
                print(f"{kind} {text}")
    for e in errors:
        print("✗ " + e)
    if errors:
        print(f"\n不合格: {len(errors)} か所。部品の版を上げる。上げられないときは {IGNORE} の書き方を見る")
        return 1
    print("合格: 止める穴はありません" if files else "部品の一覧がまだありません（調べる物が無いので合格）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
