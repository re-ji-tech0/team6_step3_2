# GitHub リポジトリ設定

リポジトリ: `<Organization>/<リポジトリ名>`（public か private・MIT）。設定した日を `<日付>` に書く。
レビューとマージの決まりは `00_ルール/04_PRレビュー規定.md`。

## 期限のある設定（要更新）
| 設定 | 期限 | 切れると | 更新方法 |
| --- | --- | --- | --- |
| Interaction limits（共同編集者のみ） | **2027-04-26** | 外部の人が PR・Issue・コメントを出せるようになる | Settings → Moderation options → Interaction limits で「Limit to repository collaborators」を再設定（最長6か月） |

## main の保護（ルールセット `main-protection`）
- 無料プランの `private` リポジトリでは入れられない（GitHub が「Upgrade to GitHub Pro」と返す）。その場合は、書き込み権限を持つ人を絞って補う（`05_キットをGitHubで配る手順.md` の 3-2）。
- PR 必須・本人以外の承認1件・新しい push で承認を取り消し・squash マージのみ
- `main` の削除と force push は禁止
- 例外: チーム `members` は PR 経由なら承認なしでマージできる（直接 push は不可）。自分でマージしてよい範囲は PR レビュー規定の 5. に従う

## その他の設定
- マージの方法は squash だけ。Settings → General → Pull Requests で「Allow merge commits」と「Allow rebase merging」を外し、「Allow squash merging」の既定の文を「Pull request title and commit details」にする（無料プランの `private` でも設定できる。ルールセットが入らなくても、ここで squash だけにできる）。確かめ方：`gh api repos/<owner>/<repo> -q '.allow_squash_merge,.allow_merge_commit,.allow_rebase_merge'` が `true false false`
- マージ後に作業ブランチを自動削除（Settings → General → Pull Requests の「Automatically delete head branches」）。確かめ方：`gh api repos/<owner>/<repo> -q .delete_branch_on_merge` が `true`
- 手元のブランチは自動では消えない。squash で入ったブランチは `git branch -d` では「マージされていない」と出るので、GitHub で PR が Merged になっているのを確かめてから `git branch -D <ブランチ名>` で消す。`git fetch --prune` で、GitHub で消えたブランチの印も消す
- Secret scanning と push protection を有効化（無料プランの `private` では使えない）
- Dependabot alerts（部品に穴が見つかったときの知らせ）と Dependabot security updates（穴を直す PR の自動作成）を有効化（無料）。**「Use this template」で作ったリポジトリには設定が引き継がれないので、作った日に入れる**：`gh api -X PUT repos/<owner>/<repo>/vulnerability-alerts` と `gh api -X PUT repos/<owner>/<repo>/automated-security-fixes`。確かめ方：`gh api repos/<owner>/<repo>/automated-security-fixes` が `"enabled":true`。自動で届いた PR も、テストの合格を見てから人がマージする
- 部品の一覧（`requirements*.txt`・`package-lock.json` など）を変えた PR では、検査「部品の検査」が自動で動く。止まったら部品の版を上げる。すぐに上げられないときは `.github/sca-ignore.txt` に期限と理由を書く。部品の名前と版は PyPI・npm に送られるので、社内だけの部品を使う案件は、先に PM に確かめる
- どの PR でも、検査「秘密とコードの検査」が自動で動く。秘密らしき文字列と、変えた `.py` の危ない書き方（SQL の文字列つなぎ・弱い暗号・同じ名前の関数の二重定義など）で止まる。**本物の秘密なら、消す前に `06_秘密が漏れたときの手順.md` で取り替える。** 見本の文字列なら `.gitleaksignore` に、危なくないと確かめた書き方ならその行に `# noqa: <番号> <理由>` を書いて外す。調べるのは GitHub の中だけで、コードを外のサービスに送らない
- Actions の `GITHUB_TOKEN` は読み取りのみ。外部からの PR でワークフローを動かすときは毎回承認が必要
- ラベル: `needs-human`・`ai-review:doing`・`ai-approved`・`design-change`

## メンバーと権限
- Organization: `<Organization>`（Free で足りる）。管理者は `<GitHubアカウント名>`
- チーム `members`（書き込み権限）: `<GitHubアカウント名1>`・`<GitHubアカウント名2>`・`<GitHubアカウント名3>`
- CODEOWNERS は作らない（レビューの担当は PR レビュー規定と `.github/labeler.yml` の `needs-human` で決める。2026-10-27 りじちょー判断）

## 学び
- ルールセットは push の後に入れる。先に入れると最初の push 自体が拒否される。
- 個人アカウントのリポジトリでは権限が「オーナー／共同編集者」の2段階しかなく、自分でマージする例外をオーナー以外に付けられない。全員で同じ条件にするなら Organization を使う。
- Claude の承認は、その Claude を動かしている人の名前で記録される。「重要な変更は人が見る」は設定では強制できず、レビュー規定で守る。
