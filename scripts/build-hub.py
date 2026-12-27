#!/usr/bin/env python3
"""開発ハブ（out/hub/index.html と setup.html）を作って、ブラウザで開く。標準ライブラリだけで動く。

GitHub の Issue・マイルストーン・PR を gh（GitHub CLI）で読み、1 枚の HTML に書き込む。
公開版は .github/workflows/publish-hub.yml が作り、GitHub Pages に出す。手元で作った out/ はコミットしない。

数え方:
  - 完了 = 閉じた Issue。「not planned（やらない）」で閉じたものは、全体の数からも除く。PR は数えない
  - 段階 = 題が 1〜5 の数字で始まるマイルストーン。マイルストーンを閉じると決裁印が押される
  - 回収額 = 五億円 × 完了した Issue の割合。見せ方だけで、数えているのは Issue の件数
  - 期限は、マイルストーンの期限（日本時間の日付）。2 日前から「期限が近い」に出す（Issue と、開いている段階の両方）
  - 段階のメモ = マイルストーンの説明の 1 行目。開始時刻や中心になる人を書く
  - メンバー欄には、munder/progress-names.json の全員を出す（招待の承認前でも 0 件で並ぶ）
  - 倍返し = 直近 7 日で、新しく出た Issue の 2 倍以上を完了したとき

使い方:
  python scripts/build-hub.py              作って開く（先に gh auth login）
  python scripts/build-hub.py --no-open    作るだけ
  python scripts/build-hub.py --sample     見本データで作る（見た目の確認用）
  python scripts/build-hub.py --public     公開版の文言で作る（GitHub Actions が使う）
"""
import argparse
import datetime as dt
import html
import json
import re
import subprocess
import sys
import webbrowser
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "scripts" / "hub" / "template.html"
SETUP = ROOT / "scripts" / "hub" / "setup.html"
SAMPLE = ROOT / "scripts" / "hub" / "sample.json"
NAMES = ROOT / "munder" / "progress-names.json"
PROJECTS = ROOT / "02_プロジェクト"
JST = dt.timezone(dt.timedelta(hours=9))
SOON_DAYS = 2
PASSBOOK_ROWS = 12
UNASSIGNED = "担当未定"

# 段階: (番号, 話の題, 場面, 実際にやること)。番号はマイルストーンの題の頭の数字と合わせる
STAGES = [
    ("1", "五億円の融資事故", "貸した五億円が焦げついた。まずは、誰が何に困っているのかを突き止める。", "要望事項の洗い出し"),
    ("2", "消えた金の行方", "帳簿の裏を読み、回収の筋道を一枚の稟議にまとめる。", "五文書の作成"),
    ("3", "債権回収", "現場を回り、証拠をそろえ、一件ずつ取り返す。", "アプリの作成"),
    ("4", "金融庁検査", "検査官がやって来る。言い訳は通らない。出せるのは証拠だけだ。", "テスト・修正・デプロイ"),
    ("5", "取締役会", "役員がそろった。回収の全容を、この場で明らかにする。", "最終発表"),
]
LOAN_MAN = 50000  # 回収する融資額（万円）。Issue の完了の割合を、金額に置きかえて見せる
STAGE_RE = re.compile(r"^\s*([1-5])(?![\d.])")

# 5文書: (背表紙の題, build-docs5.py が作るファイル名, 案件フォルダの中の場所)
DOCS = [
    ("要求定義書", "youkyu", "10_要求定義/要求定義書.md"), ("要件定義書", "youken", "20_要件定義/要件定義書.md"),
    ("基本設計書", "kihon", "30_基本設計/基本設計書.md"), ("詳細設計書", "shousai", "40_詳細設計/詳細設計書.md"),
    ("単体テスト", "tantai", "50_単体テスト/テスト仕様書.md"), ("結合テスト", "ketsugou", "60_結合テスト/テスト仕様書.md"),
    ("総合テスト", "sougou", "70_総合テスト/テスト仕様書.md"), ("受入テスト", "ukeire", "80_受入テスト/テスト仕様書.md"),
]


class HubError(Exception):
    """画面にそのまま出せる、直し方つきの失敗。"""


def e(value):
    return html.escape(str(value), quote=True)


def run(args):
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")


def repo_name():
    r = run(["git", "remote", "get-url", "origin"])
    m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", r.stdout.strip())
    if not m:
        raise HubError("git の origin が GitHub を指していません。git remote -v で確かめてください。")
    return m.group(1)


def parse_pages(text):
    """gh api --paginate の出力（配列が 1 つ、またはページごとに並ぶ）を 1 つのリストにする。"""
    out, pos, dec = [], 0, json.JSONDecoder()
    text = text.strip()
    while pos < len(text):
        page, pos = dec.raw_decode(text, pos)
        out.extend(page)
        while pos < len(text) and text[pos].isspace():
            pos += 1
    return out


def gh_list(path):
    try:
        r = run(["gh", "api", "--paginate", path])
    except FileNotFoundError:
        raise HubError("GitHub CLI（gh）が見つかりません。入れてから、もう一度実行してください。")
    if r.returncode != 0:
        print(r.stderr.strip(), file=sys.stderr)
        raise HubError("GitHub から読めませんでした。gh auth status でログインを、招待メールで承認が済んだかを確かめてください。")
    return parse_pages(r.stdout)


def fetch(repo):
    base = f"repos/{repo}"
    return {
        "issues": gh_list(f"{base}/issues?state=all&per_page=100"),
        "milestones": gh_list(f"{base}/milestones?state=all&per_page=100"),
        "pulls": gh_list(f"{base}/pulls?state=open&per_page=100"),
        "members": members(base),
    }


def members(base):
    """参加者の一覧。権限の都合で読めなくても、表示名の表にある人は出せるので止めない。"""
    try:
        return [m["login"] for m in gh_list(f"{base}/collaborators?per_page=100")]
    except HubError:
        print("参加者の一覧は読めませんでした。munder/progress-names.json の人だけを出します。", file=sys.stderr)
        return []


def load_names(path=NAMES):
    """アカウント名 → 表示名。説明の行（_ 始まり）と、空欄のままの行（< 始まり）は読まない。"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return {k: v for k, v in data.items() if not k.startswith(("_", "<"))}


def jst(iso):
    return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(JST)


def build_model(data, names, today):
    def show(login):
        return names.get(login, login)

    issues = [i for i in data["issues"] if "pull_request" not in i and i.get("state_reason") != "not_planned"]
    done = [i for i in issues if i["state"] == "closed"]
    people = {login: {"name": show(login), "done": 0, "open": 0} for login in [*names, *data["members"]]}
    nobody = {"name": UNASSIGNED, "done": 0, "open": 0}
    urgent = []
    for i in issues:
        logins = [a["login"] for a in i.get("assignees") or []]
        key = "done" if i["state"] == "closed" else "open"
        for login in logins:
            people.setdefault(login, {"name": show(login), "done": 0, "open": 0})[key] += 1
        if not logins:
            nobody[key] += 1
        due = (i.get("milestone") or {}).get("due_on")
        if key == "open" and due:
            days = (jst(due).date() - today).days
            if days <= SOON_DAYS:
                urgent.append({"days": days, "number": i["number"], "title": i["title"], "url": i["html_url"],
                               "who": "・".join(map(show, logins)) or UNASSIGNED})
    by_number = {}
    for m in sorted(data["milestones"], key=lambda m: m["number"]):
        hit = STAGE_RE.match(m["title"])
        if hit:
            by_number.setdefault(hit.group(1), m)
    stages, current = [], False
    for num, story, scene, work in STAGES:
        m = by_number.get(num)
        s = {"num": num, "story": story, "scene": scene, "work": work, "state": "none", "due": None, "days": None, "memo": "", "done": 0, "total": 0, "url": None}
        if m:
            mine = [i for i in issues if (i.get("milestone") or {}).get("number") == m["number"]]
            s.update(total=len(mine), done=sum(i["state"] == "closed" for i in mine), url=m["html_url"],
                     memo=((m.get("description") or "").strip().splitlines() or [""])[0])
            if m.get("due_on"):
                s["due"] = jst(m["due_on"]).date()
                s["days"] = (s["due"] - today).days
                if m["state"] == "open" and s["days"] <= SOON_DAYS:
                    urgent.append({"days": s["days"], "number": 0, "title": f"第{num}話 {work}", "url": m["html_url"], "who": "段階の期限"})
            if m["state"] == "closed":
                s["state"] = "approved"
                s["approved"] = jst(m["closed_at"]).date() if m.get("closed_at") else None
            elif not current:
                s["state"], current = "now", True
            else:
                s["state"] = "waiting"
        stages.append(s)
    urgent.sort(key=lambda u: (u["days"], u["number"]))

    book = []
    for n, i in enumerate(sorted(done, key=lambda i: (i["closed_at"], i["number"])), 1):
        who = "・".join(show(a["login"]) for a in i.get("assignees") or []) or UNASSIGNED
        book.append({"date": jst(i["closed_at"]).date(), "title": i["title"], "number": i["number"],
                     "url": i["html_url"], "who": who, "balance": n})

    since = today - dt.timedelta(days=6)
    week_done = sum(jst(i["closed_at"]).date() >= since for i in done)
    week_new = sum(jst(i["created_at"]).date() >= since for i in issues)
    reviews = [{"number": p["number"], "title": p["title"], "url": p["html_url"], "author": show(p["user"]["login"]),
                "reviewers": "・".join(show(r["login"]) for r in p.get("requested_reviewers") or [])}
               for p in data["pulls"] if not p.get("draft")]
    rows = list(people.values()) + ([nobody] if nobody["done"] + nobody["open"] else [])
    return {"total": len(issues), "done": len(done), "stages": stages, "book": book[-PASSBOOK_ROWS:], "people": rows,
            "urgent": urgent, "reviews": reviews, "week_done": week_done, "week_new": week_new,
            "double": week_done > 0 and week_done >= week_new * 2}


# ---- HTML にする ----

def link(url, text):
    """GitHub の https の URL だけをリンクにする。"""
    if not str(url or "").startswith("https://github.com/"):
        return e(text)
    return f'<a href="{e(url)}">{e(text)}</a>'


def md(d):
    return f"{d.month}/{d.day}"


def left(days):
    return f"{-days}日遅れ" if days < 0 else "今日まで" if days == 0 else f"あと{days}日"


def stage_html(s):
    if s["state"] == "approved":
        when = f'<small>{md(s["approved"])}</small>' if s.get("approved") else ""
        mark, label = f'<span class="stamp"><b>決裁</b>{when}</span>', "決裁済み"
    elif s["state"] == "now":
        mark, label = '<span class="reviewing">審査中</span>', "いまの段階"
    else:
        mark, label = "", "まだ" if s["state"] == "waiting" else "マイルストーン未作成"
    facts = []
    if s["total"]:
        facts.append(f'{s["done"]}/{s["total"]} 件')
    facts.append(f'{md(s["due"])} 期限' if s["due"] else "期限未定")
    sub = "、".join(facts)
    late = ""
    if s["due"] and s["state"] != "approved":
        late = f'<span class="days{" late" if s["days"] < 0 else ""}">{left(s["days"])}</span>'
    memo = f'<span class="memo">{e(s["memo"])}</span>' if s["memo"] else ""
    work = link(s["url"], s["work"])
    return (f'<li class="st {s["state"]}"><span class="ep">第{s["num"]}話</span><strong>{e(s["story"])}</strong>'
            f'<span class="box"><span class="vh">{label}</span>{mark}</span>'
            f'<span class="work">{work}</span><span class="sub">{e(sub)}</span>{late}{memo}</li>')


def book_html(m):
    if not m["book"]:
        return ('<tr><td colspan="5" class="empty">まだ記帳がありません。Issue を 1 件閉じると、ここに最初の行が入ります。</td></tr>')
    return "".join(
        f'<tr><td class="d">{r["date"]:%y-%m-%d}</td><td class="t">{link(r["url"], "#%s %s" % (r["number"], r["title"]))}</td>'
        f'<td class="w">{e(r["who"])}</td><td class="n">1</td><td class="n">{r["balance"]}</td></tr>' for r in m["book"])


def urgent_html(m):
    if not m["urgent"]:
        return '<p class="quiet">遅れと、期限が近い仕事はありません。</p>'
    out = []
    for u in m["urgent"]:
        d = u["days"]
        when = left(d)
        name = "#%s %s" % (u["number"], u["title"]) if u["number"] else u["title"]
        out.append(f'<li><span class="when{" late" if d < 0 else ""}">{when}</span>'
                   f'<span>{link(u["url"], name)}<small>{e(u["who"])}</small></span></li>')
    return f'<ul class="list">{"".join(out)}</ul>'


def reviews_html(m):
    if not m["reviews"]:
        return '<p class="quiet">レビュー待ちの PR はありません。</p>'
    return '<ul class="list">' + "".join(
        f'<li><span>{link(r["url"], "#%s %s" % (r["number"], r["title"]))}'
        f'<small>{e(r["author"])}が提出、{e(r["reviewers"] + "が確認" if r["reviewers"] else "確認する人が未定")}</small></span></li>'
        for r in m["reviews"]) + "</ul>"


def people_html(m):
    out = []
    for p in m["people"]:
        total = p["done"] + p["open"]
        width = round(p["done"] / total * 100) if total else 0
        out.append(f'<tr><th scope="row">{e(p["name"])}</th><td class="bar"><i style="width:{width}%"></i></td>'
                   f'<td class="n">{p["done"]}</td><td class="n">{p["open"]}</td></tr>')
    return "".join(out)


def docs_html(repo, projects, built):
    def shelf(project, local):
        out = []
        for title, name, path in DOCS:
            url = (f"docs5/{quote(project)}/{name}.html" if local
                   else f"https://github.com/{repo}/blob/main/" + quote(f"02_プロジェクト/{project}/{path}"))
            kind = ' class="test"' if int(path[:2]) >= 50 else ""
            out.append(f'<li><a{kind} href="{e(url)}"><span class="label">{title}</span><span class="ring"></span></a></li>')
        return f'<ul class="shelf">{"".join(out)}</ul>'
    if not projects:
        return (shelf("_template", False) + '<p class="tip">いまはひな形が並んでいます。テーマが決まったら、'
                'りじちょーに「新しい案件を始めたい」と声をかけてください。</p>')
    return "".join(f"<h3>{e(p)}</h3>{shelf(p, built)}" for p in projects)


def yen(man):
    """万円の数を「3億4615万円」の形にする。"""
    oku, rest = divmod(man, 10000)
    return (f"{oku}億" if oku else "") + (f"{rest}万" if rest or not oku else "") + "円"


def story_html(m):
    """いまの話の場面と、回収額（完了の割合）。"""
    stages = m["stages"]
    now = next((s for s in stages if s["state"] == "now"), None)
    if now:
        head, scene, todo = f'第{now["num"]}話 {now["story"]}', now["scene"], f'いまの仕事は「{now["work"]}」です。'
        if now["due"]:
            todo += f'期限は {md(now["due"])}、{left(now["days"])}です。'
    elif all(s["state"] == "approved" for s in stages):
        head, scene, todo = "最終話 完", "五億円の決着がついた。同期の名前は、通帳に残っている。", "すべての段階が終わりました。"
    else:
        s = next(s for s in stages if s["state"] != "approved")
        head, scene = f'第{s["num"]}話 {s["story"]}', s["scene"]
        todo = f'次の仕事は「{s["work"]}」です。マイルストーンを作ると始まります。'
    rate = m["done"] / m["total"] if m["total"] else 0
    if m["total"]:
        note = f'Issue {m["total"]} 件のうち {m["done"]} 件を完了。直近7日は {m["week_done"]} 件を完了、新しく出たのは {m["week_new"]} 件です。'
        note += "<strong>倍返し達成。</strong>" if m["double"] else ""
    else:
        note = "Issue を閉じた割合が、回収額になります。まだ Issue がありません。"
    approved = sum(s["state"] == "approved" for s in stages)
    note = f"{len(stages)}段階のうち {approved}段階が決裁済み。" + note
    return (f'<div class="story"><div><h2>{e(head)}</h2><p class="scene-text">{e(scene)}</p><p class="todo">{e(todo)}</p></div>'
            f'<div class="money"><span class="of">回収額（{yen(LOAN_MAN)}のうち）</span><b>{yen(int(LOAN_MAN * rate))}</b>'
            f'<div class="gauge"><i style="width:{rate * 100:.1f}%"></i></div><p>{note}</p></div></div>')


def fill(template, values):
    """{{NAME}} を 1 回の置換で埋める。Issue の題に {{...}} があっても、もう一度は置き換えない。"""
    return re.sub(r"\{\{([A-Z]+)\}\}", lambda k: str(values[k.group(1)]), template)


def render_setup(template, repo):
    blob = f"https://github.com/{repo}/blob/main/"
    return fill(template, {
        "REPO": f"https://github.com/{e(repo)}", "SLUG": e(repo), "NAME": e(repo.split("/")[-1]),
        "CAST": blob + "munder/cast-mapping.md", "AGENTS": blob + "munder/agents/README.md",
        "WINDOWS": blob + quote("03_手順書/04_定期実行の導入手順_Windows.md"), "MAC": blob + quote("03_手順書/03_定期実行の導入手順.md"),
        "ROUTINE": blob + quote("03_手順書/02_レビュールーチンの設定手順.md"), "LEAK": blob + quote("03_手順書/06_秘密が漏れたときの手順.md"),
    })


def render(template, model, repo, updated, projects=(), built=False, notice="", public=False):
    m = model
    blob = f"https://github.com/{repo}/blob/main/"
    if not any(s["url"] for s in m["stages"]):
        guide = "段階を動かすには、題を「1 要求・要件」のように数字で始めたマイルストーンを作ります。"
    else:
        guide = "マイルストーンを閉じると、決裁印が押されます。"
    values = {
        "NOTICE": f'<p class="notice" role="status">{e(notice)}</p>' if notice else "",
        "STAGES": "".join(map(stage_html, m["stages"])), "GUIDE": e(guide), "STORY": story_html(m),
        "BOOK": book_html(m), "URGENT": urgent_html(m), "REVIEWS": reviews_html(m), "PEOPLE": people_html(m),
        "DONE": m["done"], "LEFT": m["total"] - m["done"], "DOCS": docs_html(repo, projects, built),
        "HOW": ("Issue や PR が動いたときと、毎朝6時に作り直します。" if public
                else "数字は作った時点のものです。最新にするには <code>python scripts/build-hub.py</code> を実行します。"),
        "UPDATED": e(updated), "REPO": f"https://github.com/{e(repo)}",
        "FLOW": blob + quote("00_ルール/01_開発フロー.md"), "WORK": blob + quote("00_ルール/02_作業ルール.md"),
        "ISSUE": blob + quote("00_ルール/03_Issue作成規定.md"), "PR": blob + quote("00_ルール/04_PRレビュー規定.md"),
        "KNOW": blob + quote("01_ナレッジ/index.md"), "README": blob + "README.md",
    }
    return fill(template, values)


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="開発ハブを作って開く")
    ap.add_argument("--out", default=str(ROOT / "out" / "hub"))
    ap.add_argument("--sample", action="store_true", help="見本データで作る")
    ap.add_argument("--public", action="store_true", help="公開版の文言で作る")
    ap.add_argument("--no-open", action="store_true", help="ブラウザで開かない")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(JST)
    repo, notice, failed = "", "", False
    empty = {"issues": [], "milestones": [], "pulls": [], "members": []}
    try:
        if a.sample:
            data = json.loads(SAMPLE.read_text(encoding="utf-8"))
            repo, now = data["repo"], jst(data["now"])
            notice = "見本データです。実際の進み具合ではありません。"
        else:
            repo = repo_name()
            data = fetch(repo)
    except HubError as ex:
        data, notice, failed = empty, str(ex), True
    projects = sorted(p.name for p in PROJECTS.iterdir() if p.is_dir() and p.name != "_template")
    built = False
    if projects:
        r = run([sys.executable, str(ROOT / "scripts" / "build-docs5.py"), "--out", str(out)])
        built = r.returncode == 0
        if not built:
            print("5文書の HTML は作れませんでした（pip install markdown で直ることがあります）。GitHub へのリンクにします。",
                  file=sys.stderr)
    model = build_model(data, {} if a.sample else load_names(), now.date())
    page = render(TEMPLATE.read_text(encoding="utf-8"), model, repo, f"{now:%Y年%m月%d日 %H:%M}", projects, built, notice, a.public)
    target = out / "index.html"
    target.write_text(page, encoding="utf-8")
    (out / "setup.html").write_text(render_setup(SETUP.read_text(encoding="utf-8"), repo), encoding="utf-8")
    print(f"作りました: {target}")
    if failed:
        print(notice, file=sys.stderr)
    if not a.no_open:
        webbrowser.open(target.resolve().as_uri())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
