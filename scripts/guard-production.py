#!/usr/bin/env python3
"""Claude Code PreToolUse hook（Bash）: 本番につなぐコマンドを、実行の前に止める。

- 標準入力のフック JSON の tool_input.command に、`.claude/production-hosts.txt` に書いた語
  （本番のホスト名・DB のホスト名など）が含まれていたら止める（exit 2。理由を標準エラーに出す）。
- 一致は大文字・小文字を区別しない、ただの文字列の一致。1 行に 1 語。`#` から後と空行は読まない。
- 一覧のファイルが無い・空のときは、何も止めない（案件ごとに埋める）。
- 判定できないとき（入力が壊れている、ファイルが読めない）は通す（exit 0）。作業を止めないため。

これは補助の守り。書き方を変えれば、文字列の一致はすり抜けられる。主な守りは、本番の接続情報を
手元の `.env` や AI から見える場所に置かないこと（`02_プロジェクト/_template/00_管理/セキュリティ点検.md` の C-25）。
参考：デジタル庁「AI駆動開発実践ガイドブック」（DS-930）2.3.2 ③。
"""
import json
import os
import sys

LIST = os.path.join(".claude", "production-hosts.txt")


def load_words(project_dir: str) -> list[str]:
    path = os.path.join(project_dir, LIST)
    if not os.path.isfile(path):
        return []
    words = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            w = line.split("#", 1)[0].strip()
            if w:
                words.append(w.lower())
    return words


def main() -> int:
    try:
        data = json.load(sys.stdin)
        command = data["tool_input"]["command"]
        if not isinstance(command, str):
            return 0
        project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        low = command.lower()
        hits = [w for w in load_words(project_dir) if w in low]
    except Exception:
        return 0
    if hits:
        sys.stderr.write(
            "本番につなぐコマンドは、AI からは実行できません（" + ", ".join(hits) + " を含む）。\n"
            "本番の操作は人が行います。必要なら、何を・なぜ実行したいかを PM に伝えてください。\n"
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
