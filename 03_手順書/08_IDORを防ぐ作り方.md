# IDOR を防ぐ作り方

IDOR は、URL などの ID を他人のものに書き換えて、他人のデータを見る・変える攻撃です。ログインしているかだけを確かめ、**そのデータが本人のものか**を確かめ忘れると起きます。

このキットでは、次の 3 つを重ねて防ぎます。

| 層 | 何をするか | 守り忘れたとき |
| --- | --- | --- |
| 1. 作り方 | データを探す関数が、必ず本人の ID を受け取る（下の手本） | 本人の ID を渡さないと動かない |
| 2. テスト | 2 人の利用者を用意し、他人の ID で読む・変えるを試す（I-93） | PR の検査「IDOR のテスト」が失敗する |
| 3. 見比べ | API を足した PR とリリース前に、人か Kurosu が API 表・実装・テストを見比べ、テストの無い API を探す | 見つけた API を、テストを書くまで通さない |

**ログインの仕組みの実装は、今までどおり運営に相談し、承認を受けてから始めます。** 手本の `current_user` は、承認を受けて中身を作るまで、全員を 401 で断ります。

## 1. API 表に書く

基本設計書の API 表に、全部の API を書きます。書き出しの言葉をそろえると、見比べやすくなります。

| 書き方 | 意味 | 見比べるときに確かめること |
| --- | --- | --- |
| 使える人が「誰でも」で始まる | ログインなしで呼べる | ID を受け取る API は、知らない人に全部見られてよい物か。よければ許可する範囲を「公開データ」で始める |
| 許可する範囲が「全員のデータ」で始まる | 管理者などが、全員分を扱う | 役割の確認 `Depends(require_…)` |
| それ以外（例「自分のデータだけ読む」） | 本人のデータだけ | 本人を受け取って使う・ID を画面から受け取らない・IDOR のテストがある |

**ログインの無いアプリでは、他人のデータを守れません。** 相手が誰かを見分けられないからです。例えば「誰でも」の `GET /orders/{order_id}` は、番号を変えれば全員の注文が見えます。「公開データ」と書くのは、知らない人に全部見られてよい物（商品の説明など）だけです。注文・連絡先・個人の記録なら、そうは書かず、ログインを入れるか（運営に相談）、その API をやめます。

手本の API 表です。

| 基本設計ID | メソッド・パス | 使える人 | 許可する範囲 |
| --- | --- | --- | --- |
| SP-91 | `GET /health` | 誰でも（ログインなし） | 状態だけ |
| SP-01 | `GET /records` | ログインした本人 | 自分のデータだけ読む |
| SP-02 | `GET /records/{record_id}` | ログインした本人 | 自分のデータだけ読む |
| SP-03 | `PATCH /records/{record_id}` | ログインした本人 | 自分のデータだけ変える |

## 2. 作る

`auth.py`：本人を返す関数を 1 つだけ作ります。本人は、サーバーが確かめたログイン情報から決めます。画面から送られた `user_id` は使いません。

<!-- sample: app/auth.py -->
```python
from dataclasses import dataclass

from fastapi import HTTPException


@dataclass
class User:
    id: int


def current_user() -> User:
    # 運営の承認を受けてから、ログイン情報を確かめる処理をここに書く。それまでは全員を断る
    raise HTTPException(401, "ログインしてください")
```

`records_db.py`：データを探す関数は、**本人の ID を省けない引数**にし、SQL の条件に必ず入れます。「ID で探してから、あとで持ち主を比べる」形にはしません。比べ忘れるからです。

<!-- sample: app/records_db.py -->
```python
import sqlite3

db = sqlite3.connect(":memory:", check_same_thread=False)
db.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, title TEXT NOT NULL)")


def list_records(*, owner_id: int):
    return db.execute("SELECT id, title FROM records WHERE owner_id = ?", (owner_id,)).fetchall()


def find_record(record_id: int, *, owner_id: int):
    return db.execute(
        "SELECT id, title FROM records WHERE id = ? AND owner_id = ?", (record_id, owner_id)
    ).fetchone()


def rename_record(record_id: int, title: str, *, owner_id: int) -> bool:
    done = db.execute(
        "UPDATE records SET title = ? WHERE id = ? AND owner_id = ?", (title, record_id, owner_id)
    )
    return done.rowcount == 1
```

`main.py`：他人のデータは「無い」と同じ 404 にします。403 にすると、その ID のデータがあることが伝わるためです。

<!-- sample: app/main.py -->
```python
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException

from app import records_db
from app.auth import User, current_user

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
CurrentUser = Annotated[User, Depends(current_user)]


@app.get("/health")
def health():
    return "ok"


@app.get("/records")
def list_records(user: CurrentUser):
    return [{"id": i, "title": t} for i, t in records_db.list_records(owner_id=user.id)]


@app.get("/records/{record_id}")
def get_record(record_id: int, user: CurrentUser):
    row = records_db.find_record(record_id, owner_id=user.id)
    if row is None:
        raise HTTPException(404, "見つかりません")
    return {"id": row[0], "title": row[1]}


@app.patch("/records/{record_id}")
def rename_record(record_id: int, title: str, user: CurrentUser):
    if not records_db.rename_record(record_id, title, owner_id=user.id):
        raise HTTPException(404, "見つかりません")
    return {"id": record_id, "title": title}
```

送る JSON にも、`user_id`・`owner_id` を入れません。共有相手など、本人ではない人の ID を受け取るときは `share_to_id` のような別の名前にし、本人のデータだけを操作できることをテストで確かめます。

## 3. テストを書く

「誰でも」「全員のデータ」以外の API には、全部に `@pytest.mark.idor("メソッド パス")` の付いたテストを書きます。利用者 A でログインし、利用者 B のデータに触れるかを試します。**本人なら成功することも、必ず一緒に確かめます。** 全員を断るだけの API でも、他人を断るテストには通ってしまうためです。

<!-- sample: tests/test_idor.py -->
```python
import pytest
from fastapi.testclient import TestClient

from app.auth import User, current_user
from app.main import app
from app.records_db import db

A, B = User(id=1), User(id=2)


@pytest.fixture
def login():
    db.execute("DELETE FROM records")
    db.executemany("INSERT INTO records VALUES (?, ?, ?)", [(10, A.id, "Aの記録"), (20, B.id, "Bの記録")])

    def as_user(user):
        app.dependency_overrides[current_user] = lambda: user
        return TestClient(app)

    yield as_user
    app.dependency_overrides.clear()


@pytest.mark.idor("GET /records")
def test_list_shows_only_own(login):
    assert [r["id"] for r in login(A).get("/records").json()] == [10]


@pytest.mark.idor("GET /records/{record_id}")
def test_cannot_read_others(login):
    assert login(A).get("/records/10").status_code == 200
    assert login(A).get("/records/20").status_code == 404


@pytest.mark.idor("PATCH /records/{record_id}")
def test_cannot_change_others(login):
    assert login(A).patch("/records/20", params={"title": "書き換え"}).status_code == 404
    assert login(B).get("/records/20").json()["title"] == "Bの記録"  # 変わっていない
    assert login(A).patch("/records/10", params={"title": "新しい名前"}).status_code == 200


def test_login_required():
    assert TestClient(app).get("/records/10").status_code == 401
```

見落としやすいのは次の API です。ID を 1 つ受け取る API だけでなく、これらにも書きます。

- **一覧・検索・件数・書き出し（CSV など）**：他人の分が混ざらない
- **ファイルのダウンロード**：ファイル名や場所を知っていても、他人のファイルは取れない
- **子のデータ**（例 `/records/{record_id}/comments/{comment_id}`）：親の持ち主も確かめる。自分の親と他人の子を組み合わせて試す
- **新しく作る・まとめて変える・消す**：送る JSON に他人の ID を入れても効かない

## 4. 確かめる

IDOR のテストを動かします。先に、アプリの `requirements.txt` を自分の環境に入れておきます。

```powershell
python scripts/run-idor-tests.py
```

**PR のたびに自動で動きます**（検査「IDOR のテスト」）。失敗したときだけでなく、スキップされたときや、書いてあるのに動かなかったときも不合格になります。

自動で動かすために、アプリの形を次のようにそろえます。

- **アプリのフォルダの直下に `requirements.txt` を置き、`app/` と `tests/` を並べます。** テストから上にたどって最初に見つかる `requirements.txt` を入れ、そのフォルダでテストを動かします。
- **`requirements.txt` に、テストで使う物も書きます**（手本なら `fastapi`・`httpx`・`pytest`）。
- **テストは、外の DB やキーが無くても動くように作ります。** 手本のように SQLite などの使い捨ての DB と架空データを使います。PR の検査には、キーやパスワードを渡しません。
- Python は 3.11 で動きます。違う版を使う案件は `.github/workflows/idor-tests.yml` の `python-version` を直します。

次に、テストの書き忘れを探します。**自動では見つかりません。** API を足した PR とリリース前に、次の 3 つを見比べます。

1. 基本設計書の API 表の行
2. 実装にある API（`@app.get` などを検索する）
3. `@pytest.mark.idor` に書いた「メソッド パス」

表に無い API と、本人のデータを扱うのにテストの無い API が 0 件なら合格です。

## この仕組みで防げないこと

- **テストを書き忘れた API は、自動では止まりません。** 上の見比べで見つけます。
- **テストの中身が甘いと、穴があっても通ります。** 本当に別の持ち主で試しているかは、人か Kurosu が読みます。
- **API 表の「誰でも」「公開データ」「全員のデータ」が間違っていれば、そのまま通ります。** 人が表を承認するときに見ます。ID を受け取らない「誰でも」の一覧（例 `GET /orders` が全員の注文を返す）にも気をつけます。
- **本番と違う種類の DB でテストすると、SQL の違いによる穴は見つかりません。**
- **自動で動くのは pytest のテストだけです。** FastAPI 以外でも pytest で書けば動きます。Next.js の API などは、同じ考え方のテストを別に用意します。
- **無料プランの非公開リポジトリでは、検査が失敗してもマージのボタンは押せます**（`01_GitHubリポジトリ設定.md`）。失敗したままマージしないことは、人が守ります。`main` の保護が使えるなら「IDOR のテスト」を必須の検査にします。
