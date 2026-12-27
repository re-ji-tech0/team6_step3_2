# IDOR を防ぐ作り方

IDOR は、URL などの ID を書き換えて、見てはいけないデータを見る・変える攻撃です。ログインしているかだけを確かめ、**その人の範囲のデータか**を確かめ忘れると起きます。業務アプリでは、範囲は「本人」だけでなく**部署**と**役割**で決まります（要件定義書の「役割と見える範囲」）。

このキットでは、次の 3 つを重ねて防ぎます。

| 層 | 何をするか | 守り忘れたとき |
| --- | --- | --- |
| 1. 作り方 | データを探す関数が、必ず「見る人」を受け取り、範囲で絞る（下の手本） | 見る人を渡さないと動かない |
| 2. テスト | 部署と役割の違う人を用意し、範囲の外のデータを読む・変えるを試す（I-93） | PR の検査「IDOR のテスト」が失敗する |
| 3. 見比べ | API を足した PR とリリース前に、人か Kurosu が API 表・実装・テストを見比べ、テストの無い API を探す | 見つけた API を、テストを書くまで通さない |

手本の `current_user` は、中身を作るまで全員を 401 で断ります。ログインの方式が未決でも、ほかの部分は先に作れます。

## 1. API 表に書く

基本設計書の API 表に、全部の API を書きます。書き出しの言葉をそろえると、見比べやすくなります。

| 許可する範囲の書き方 | 意味 | 見比べるときに確かめること |
| --- | --- | --- |
| 「自分の部署のデータ」「自分のデータ」で始まる | 範囲で絞る | 見る人を渡している・IDOR のテストがある |
| 「全員のデータ」で始まる | 管理者などが、全員分を扱う | 役割の確認（`require_admin` など）と、その役割でない人を断るテストがある |
| 「公開データ」で始まる | ログインなしで、誰でも見られる | 知らない人に全部見られてよい物か（商品の説明など） |

**ログインの無い API では、見る人を見分けられません。** 例えば、誰でも呼べる `GET /orders/{order_id}` は、番号を変えれば全員の注文が見えます。業務のデータを扱う API は、必ずログインを要るようにします。

手本の API 表です。

| 基本設計ID | メソッド・パス | 使える人 | 許可する範囲 |
| --- | --- | --- | --- |
| SP-91 | `GET /health` | 誰でも（ログインなし） | 公開データ（状態だけ） |
| SP-01 | `GET /customers` | ログインした人 | 自分の部署のデータだけ読む（管理者は全員分） |
| SP-02 | `GET /customers/{customer_id}` | ログインした人 | 自分の部署のデータだけ読む（管理者は全員分） |
| SP-03 | `PATCH /customers/{customer_id}` | ログインした人 | 自分の部署のデータだけ変える（管理者は全員分） |
| SP-04 | `DELETE /customers/{customer_id}` | 管理者だけ | 全員のデータを消す |

## 2. 作る

`auth.py`：見る人を返す関数を 1 つだけ作ります。誰かは、サーバーが確かめたログイン情報から決め、部署と役割は DB から取ります。画面から送られた `user_id`・`dept_id`・`role` は使いません。

<!-- sample: app/auth.py -->
```python
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException


@dataclass(frozen=True)
class User:
    id: int
    dept_id: int
    role: str  # "staff"（一般）か "admin"（管理者）


def current_user() -> User:
    # ログインの方式が決まったら、次をここに書く。それまでは全員を断る
    # 1. 会社のアカウントのログイン情報を確かめる  2. DB に登録が無い人・停止した人は断る
    raise HTTPException(401, "ログインしてください")


CurrentUser = Annotated[User, Depends(current_user)]


def require_admin(user: CurrentUser) -> User:
    if user.role != "admin":
        raise HTTPException(403, "管理者だけが使えます")
    return user


AdminUser = Annotated[User, Depends(require_admin)]
```

`customers_db.py`：データを探す関数は、**見る人（`viewer`）を省けない引数**にし、範囲を SQL の条件に必ず入れます。範囲の決め方は `scope` の 1 か所だけに書きます。「ID で探してから、あとで比べる」形にはしません。比べ忘れるからです。

<!-- sample: app/customers_db.py -->
```python
import sqlite3

from app.auth import User

db = sqlite3.connect(":memory:", check_same_thread=False)
db.execute("CREATE TABLE customers (id INTEGER PRIMARY KEY, dept_id INTEGER NOT NULL, name TEXT NOT NULL)")
db.execute("CREATE TABLE audit_log (at TEXT DEFAULT CURRENT_TIMESTAMP, user_id INTEGER, action TEXT, target_id INTEGER)")


def scope(viewer: User) -> tuple:
    """見てよい範囲の条件。文は決まった 3 つだけで、値はプレースホルダで渡す。"""
    if viewer.role == "admin":
        return "1 = 1", ()
    if viewer.role == "staff":
        return "dept_id = ?", (viewer.dept_id,)
    return "1 = 0", ()  # 決めていない役割には、何も見せない


def list_customers(*, viewer: User):
    where, args = scope(viewer)
    return db.execute(f"SELECT id, name FROM customers WHERE {where} ORDER BY id", args).fetchall()


def find_customer(customer_id: int, *, viewer: User):
    where, args = scope(viewer)
    return db.execute(f"SELECT id, name FROM customers WHERE id = ? AND {where}", (customer_id, *args)).fetchone()


def rename_customer(customer_id: int, name: str, *, viewer: User) -> bool:
    where, args = scope(viewer)
    sql = f"UPDATE customers SET name = ? WHERE id = ? AND {where}"
    return _change(sql, (name, customer_id, *args), "rename", customer_id, viewer)


def delete_customer(customer_id: int, *, viewer: User) -> bool:
    where, args = scope(viewer)
    sql = f"DELETE FROM customers WHERE id = ? AND {where}"
    return _change(sql, (customer_id, *args), "delete", customer_id, viewer)


def _change(sql: str, args: tuple, action: str, target_id: int, viewer: User) -> bool:
    with db:  # 変更と操作の記録を、両方残すか、両方やめる
        if db.execute(sql, args).rowcount != 1:
            return False
        db.execute("INSERT INTO audit_log (user_id, action, target_id) VALUES (?, ?, ?)", (viewer.id, action, target_id))
    return True
```

本人だけのデータ（勤怠・経費など）なら、`dept_id = ?` を `owner_id = ?` に、`viewer.dept_id` を `viewer.id` に変えます。

`main.py`：範囲の外のデータは「無い」と同じ 404 にします。403 にすると、その ID のデータがあることが伝わるためです。

<!-- sample: app/main.py -->
```python
from fastapi import FastAPI, HTTPException

from app import customers_db
from app.auth import AdminUser, CurrentUser

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
def health():
    return "ok"


@app.get("/customers")
def list_customers(user: CurrentUser):
    return [{"id": i, "name": n} for i, n in customers_db.list_customers(viewer=user)]


@app.get("/customers/{customer_id}")
def get_customer(customer_id: int, user: CurrentUser):
    row = customers_db.find_customer(customer_id, viewer=user)
    if row is None:
        raise HTTPException(404, "見つかりません")
    return {"id": row[0], "name": row[1]}


@app.patch("/customers/{customer_id}")
def rename_customer(customer_id: int, name: str, user: CurrentUser):
    if not customers_db.rename_customer(customer_id, name, viewer=user):
        raise HTTPException(404, "見つかりません")
    return {"id": customer_id, "name": name}


@app.delete("/customers/{customer_id}", status_code=204)
def delete_customer(customer_id: int, admin: AdminUser):
    if not customers_db.delete_customer(customer_id, viewer=admin):
        raise HTTPException(404, "見つかりません")
```

送る JSON にも、見る人の `user_id`・`dept_id`・`role` を入れません。担当の変更など、本人ではない人の ID を受け取るときは `assignee_id` のような別の名前にし、範囲の外を指定できないことをテストで確かめます。

## 3. テストを書く

「公開データ」以外の API には、全部に `@pytest.mark.idor("メソッド パス")` の付いたテストを書きます。一般の人でログインし、別の部署のデータに触れるかを試します。**範囲の中なら成功することも、必ず一緒に確かめます。** 全員を断るだけの API でも、範囲の外を断るテストには通ってしまうためです。

<!-- sample: tests/test_idor.py -->
```python
import pytest
from fastapi.testclient import TestClient

from app.auth import User, current_user
from app.customers_db import db
from app.main import app

SALES, OFFICE = User(id=1, dept_id=10, role="staff"), User(id=2, dept_id=20, role="staff")
ADMIN, UNKNOWN = User(id=3, dept_id=10, role="admin"), User(id=4, dept_id=10, role="guest")


@pytest.fixture
def login():
    db.execute("DELETE FROM customers")
    db.execute("DELETE FROM audit_log")
    db.executemany("INSERT INTO customers VALUES (?, ?, ?)", [(1, 10, "営業の客"), (2, 20, "事務の客")])

    def as_user(user):
        app.dependency_overrides[current_user] = lambda: user
        return TestClient(app)

    yield as_user
    app.dependency_overrides.clear()


@pytest.mark.idor("GET /customers")
def test_list_shows_only_own_dept(login):
    assert [c["id"] for c in login(SALES).get("/customers").json()] == [1]
    assert [c["id"] for c in login(ADMIN).get("/customers").json()] == [1, 2]
    assert login(UNKNOWN).get("/customers").json() == []  # 決めていない役割


@pytest.mark.idor("GET /customers/{customer_id}")
def test_cannot_read_other_dept(login):
    assert login(SALES).get("/customers/1").status_code == 200
    assert login(SALES).get("/customers/2").status_code == 404


@pytest.mark.idor("PATCH /customers/{customer_id}")
def test_cannot_change_other_dept(login):
    assert login(SALES).patch("/customers/2", params={"name": "書き換え"}).status_code == 404
    assert login(OFFICE).get("/customers/2").json()["name"] == "事務の客"  # 変わっていない
    assert login(SALES).patch("/customers/1", params={"name": "新しい名前"}).status_code == 200
    # 成功した変更だけが、操作の記録に残る
    assert db.execute("SELECT user_id, action, target_id FROM audit_log").fetchall() == [(1, "rename", 1)]


@pytest.mark.idor("DELETE /customers/{customer_id}")
def test_only_admin_can_delete(login):
    assert login(SALES).delete("/customers/1").status_code == 403
    assert login(SALES).get("/customers/1").status_code == 200  # 消えていない
    assert login(ADMIN).delete("/customers/1").status_code == 204


def test_login_required():
    assert TestClient(app).get("/customers/1").status_code == 401
```

見落としやすいのは次の API です。ID を 1 つ受け取る API だけでなく、これらにも書きます。

- **一覧・検索・件数・書き出し（CSV など）**：範囲の外の分が混ざらない
- **ファイルのダウンロード**：ファイル名や場所を知っていても、範囲の外のファイルは取れない
- **子のデータ**（例 `/records/{record_id}/comments/{comment_id}`）：親の範囲も確かめる。範囲の中の親と外の子を組み合わせて試す
- **新しく作る・まとめて変える・消す**：送る JSON に範囲の外の ID を入れても効かない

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

表に無い API と、「公開データ」ではないのにテストの無い API が 0 件なら合格です。

## この仕組みで防げないこと

- **テストを書き忘れた API は、自動では止まりません。** 上の見比べで見つけます。
- **テストの中身が甘いと、穴があっても通ります。** 本当に範囲の外のデータで試しているかは、人か Kurosu が読みます。
- **API 表の「公開データ」「全員のデータ」が間違っていれば、そのまま通ります。** 人が表を承認するときに見ます。ID を受け取らない一覧（例 `GET /orders` が全員の注文を返す）にも気をつけます。
- **本番と違う種類の DB でテストすると、SQL の違いによる穴は見つかりません。**
- **自動で動くのは pytest のテストだけです。** FastAPI 以外でも pytest で書けば動きます。Next.js の API などは、同じ考え方のテストを別に用意します。
- **無料プランの非公開リポジトリでは、検査が失敗してもマージのボタンは押せます**（`01_GitHubリポジトリ設定.md`）。失敗したままマージしないことは、人が守ります。`main` の保護が使えるなら「IDOR のテスト」を必須の検査にします。
