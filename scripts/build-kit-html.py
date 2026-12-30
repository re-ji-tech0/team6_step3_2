"""キットの文書を 1 枚の HTML（キット一覧.html）にまとめる。

左の目次は段階ごと（まず読む・決まりを知る・書く・作る・見直す・育てる・手順・Claude が読む）。
ダブルクリックで開けるよう、CSS と JS はすべて HTML の中に入れる（外部に通信しない）。

使い方（リポジトリの一番上で）:
    python scripts/build-kit-html.py
"""

import html
import re
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "キット一覧.html"

# (段階, 目次の名前, パス)。無いファイルは飛ばす。
PAGES = [
    ("まず読む", "使い方", "README.md"),
    ("決まりを知る", "開発フロー", "00_ルール/01_開発フロー.md"),
    ("決まりを知る", "作業ルール", "00_ルール/02_作業ルール.md"),
    ("決まりを知る", "ルールの置き方", "00_ルール/README.md"),
    ("まず読む", "作業の決まり", "CONTRIBUTING.md"),
    ("まず読む", "変更の履歴", "CHANGELOG.md"),
    ("まず読む", "ファイル一覧", "ファイル一覧.md"),
    ("書く（5文書）", "案件フォルダの形", "02_プロジェクト/README.md"),
    ("書く（5文書）", "10 要求定義", "02_プロジェクト/_template/10_要求定義/要求定義書.md"),
    ("書く（5文書）", "20 要件定義", "02_プロジェクト/_template/20_要件定義/要件定義書.md"),
    ("書く（5文書）", "30 基本設計", "02_プロジェクト/_template/30_基本設計/基本設計書.md"),
    ("書く（5文書）", "40 詳細設計", "02_プロジェクト/_template/40_詳細設計/詳細設計書.md"),
    ("書く（5文書）", "50 単体テスト", "02_プロジェクト/_template/50_単体テスト/テスト仕様書.md"),
    ("書く（5文書）", "60 結合テスト", "02_プロジェクト/_template/60_結合テスト/テスト仕様書.md"),
    ("書く（5文書）", "70 総合テスト", "02_プロジェクト/_template/70_総合テスト/テスト仕様書.md"),
    ("書く（5文書）", "80 受入テスト", "02_プロジェクト/_template/80_受入テスト/テスト仕様書.md"),
    ("書く（5文書）", "00 管理の置き方", "02_プロジェクト/_template/00_管理/README.md"),
    ("書く（5文書）", "資料の入れ方（inputs）", "02_プロジェクト/_template/10_要求定義/inputs/README.md"),
    ("書く（5文書）", "モックの置き方（mock）", "02_プロジェクト/_template/30_基本設計/mock/README.md"),
    ("書く（5文書）", "00 管理：実装計画","02_プロジェクト/_template/00_管理/実装計画.md"),
    ("書く（5文書）", "00 管理：ADR", "02_プロジェクト/_template/00_管理/ADR.md"),
    ("書く（5文書）", "00 管理：テスト計画", "02_プロジェクト/_template/00_管理/テスト計画.md"),
    ("書く（5文書）", "00 管理：セキュリティ点検", "02_プロジェクト/_template/00_管理/セキュリティ点検.md"),
    ("書く（5文書）", "00 管理：リリース前チェック", "02_プロジェクト/_template/00_管理/リリース前チェック.md"),
    ("作る", "Issue 作成規定", "00_ルール/03_Issue作成規定.md"),
    ("作る", "Issue の型（作業）", ".github/ISSUE_TEMPLATE/task.md"),
    ("作る", "Issue の型（不具合）", ".github/ISSUE_TEMPLATE/bug.md"),
    ("作る", "PR の型", ".github/pull_request_template.md"),
    ("見直す", "PR レビュー規定", "00_ルール/04_PRレビュー規定.md"),
    ("育てる", "ナレッジの使い方", "01_ナレッジ/README.md"),
    ("育てる", "ナレッジの目次", "01_ナレッジ/index.md"),
    ("育てる", "エージェント運用の決まり", "01_ナレッジ/01_決定/エージェント運用の決まり.md"),
    ("育てる", "自動吸い上げの設計", "01_ナレッジ/01_決定/自動吸い上げ設計.md"),
    ("育てる", "決定の置き方", "01_ナレッジ/01_決定/README.md"),
    ("育てる", "学びの置き方", "01_ナレッジ/02_学び/README.md"),
    ("育てる", "失敗の記録の仕組み", "01_ナレッジ/mistakes/README.md"),
    ("育てる", "週のまとめの指示文", "01_ナレッジ/weekly-digest-prompt.md"),
    ("手順", "手順書の置き方", "03_手順書/README.md"),
    ("手順", "GitHub リポジトリ設定","03_手順書/01_GitHubリポジトリ設定.md"),
    ("手順", "レビュールーチンの設定", "03_手順書/02_レビュールーチンの設定手順.md"),
    ("手順", "定期実行（Mac）", "03_手順書/03_定期実行の導入手順.md"),
    ("手順", "定期実行（Windows）", "03_手順書/04_定期実行の導入手順_Windows.md"),
    ("手順", "キットを GitHub で配る", "03_手順書/05_キットをGitHubで配る手順.md"),
    ("手順", "秘密が漏れたとき", "03_手順書/06_秘密が漏れたときの手順.md"),
    ("手順", "個人情報が漏れたとき", "03_手順書/07_個人情報が漏れたときの手順.md"),
    ("手順", "IDOR を防ぐ作り方", "03_手順書/08_IDORを防ぐ作り方.md"),
    ("手順", "業務アプリの必須", "03_手順書/09_業務アプリの必須.md"),
    ("資料", "資料の置き方","04_資料/README.md"),
    ("Claude が読む", "CLAUDE.md", "CLAUDE.md"),
    ("Claude が読む", "りじちょー", ".claude/agents/rijicho.md"),
    ("Claude が読む", "Takahiro（設計）", ".claude/agents/takahiro.md"),
    ("Claude が読む", "Mi-rin（画面）", ".claude/agents/mirin.md"),
    ("Claude が読む", "Terao（API・DB）", ".claude/agents/terao.md"),
    ("Claude が読む", "Kurosu（テスト）", ".claude/agents/kurosu.md"),
    ("Claude が読む", "yamapi（書記）", ".claude/agents/yamapi.md"),
    ("Claude が読む", "スタッフの名前と口癖", "munder/cast-mapping.md"),
    ("Claude が読む", "スタッフの雇い入れ", "munder/agents/README.md"),
]

CSS = """
:root{--bg:#fff;--fg:#1f2328;--muted:#6b7280;--side:#f6f7f9;--line:#d8dde3;--accent:#24375f;--sel:#e6ecf5;--code:#f1f3f5}
@media (prefers-color-scheme: dark){:root{--bg:#16181c;--fg:#e6e6e6;--muted:#9aa0a6;--side:#1d2025;--line:#33383f;--accent:#8fb0ea;--sel:#26324a;--code:#22262c}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.75 system-ui,-apple-system,"Segoe UI","Hiragino Sans","Yu Gothic UI",sans-serif;display:flex;min-height:100vh}
nav{width:250px;flex:none;background:var(--side);border-right:1px solid var(--line);padding:16px 12px;position:sticky;top:0;height:100vh;overflow:auto}
nav h1{font-size:15px;margin:0 8px 12px}
nav .grp{font-size:12px;color:var(--muted);margin:16px 8px 4px}
nav a{display:block;padding:5px 8px;border-radius:6px;color:var(--fg);text-decoration:none;font-size:14px}
nav a:hover{background:var(--sel)}
nav a.on{background:var(--sel);font-weight:600}
main{flex:1;min-width:0;padding:24px 40px 80px;max-width:980px}
.path{color:var(--muted);font-size:12px;margin-bottom:4px}
h1,h2,h3{color:var(--accent);line-height:1.4}
table{border-collapse:collapse;width:100%;margin:12px 0;font-size:14px}
th{background:var(--accent);color:#fff;text-align:left}
th,td{border:1px solid var(--line);padding:6px 10px;vertical-align:top}
code{background:var(--code);padding:1px 5px;border-radius:4px;font-size:13px}
pre{background:var(--code);padding:12px;border-radius:8px;overflow:auto}
pre code{padding:0;background:none}
section{display:none}section.on{display:block}
@media (max-width:760px){body{display:block}nav{width:auto;height:auto;position:static}main{padding:16px}}
"""

JS = """
const links=[...document.querySelectorAll('nav a')];
function show(id){
  document.querySelectorAll('section').forEach(s=>s.classList.toggle('on',s.id===id));
  links.forEach(a=>a.classList.toggle('on',a.getAttribute('href')==='#'+id));
  window.scrollTo(0,0);
}
window.addEventListener('hashchange',()=>show(location.hash.slice(1)||'p0'));
show(location.hash.slice(1)||'p0');
"""


def strip_front_matter(text):
    return re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)


def blank_before_tables(text):
    # GitHub は表の前に空行が無くても表にするが、markdown ライブラリは空行が要る
    out, prev = [], ""
    for line in text.split("\n"):
        if line.startswith("|") and prev.strip() and not prev.startswith("|"):
            out.append("")
        out.append(line)
        prev = line
    return "\n".join(out)


def blank_before_lists(text):
    # GitHub は段落のすぐ後の一覧も一覧にするが、markdown ライブラリは空行が要る
    out, prev, in_list, in_fence = [], "", False, False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence:
            if not line.strip():
                in_list = False
            elif re.match(r"([-*+]|1\.) ", line):
                if prev.strip() and not in_list:
                    out.append("")
                in_list = True
        out.append(line)
        prev = line
    return "\n".join(out)


def render(text):
    # tab_length=2: 2 文字下げた一覧も、GitHub と同じく一段下の一覧にする
    md = markdown.Markdown(extensions=["tables", "fenced_code", "sane_lists"], tab_length=2)
    return md.convert(blank_before_lists(blank_before_tables(strip_front_matter(text))))


def main():
    nav, sections, missing = [], [], []
    last_group = None
    n = 0
    for group, label, rel in PAGES:
        path = ROOT / rel
        if not path.is_file():
            missing.append(rel)
            continue
        sid = f"p{n}"
        n += 1
        if group != last_group:
            nav.append(f'<div class="grp">{html.escape(group)}</div>')
            last_group = group
        nav.append(f'<a href="#{sid}">{html.escape(label)}</a>')
        body = render(path.read_text(encoding="utf-8"))
        sections.append(
            f'<section id="{sid}"><div class="path">{html.escape(rel)}</div>{body}</section>'
        )
    page = (
        '<!doctype html><html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>スターターキット</title><style>{CSS}</style></head><body>"
        f'<nav><h1>スターターキット</h1>{"".join(nav)}</nav>'
        f'<main>{"".join(sections)}</main><script>{JS}</script></body></html>'
    )
    OUT.write_text(page, encoding="utf-8", newline="\n")
    print(f"書き出し: {OUT.name}（{n} ページ）")
    if missing:
        print("見つからず飛ばしたファイル: " + "、".join(missing), file=sys.stderr)


if __name__ == "__main__":
    main()
