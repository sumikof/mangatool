# 制作状態の検索とページの差分更新

プロジェクトのルートで実行する。別のディレクトリからは `manga --project DIR status` のように指定する。

```sh
manga status --page p001
manga status --character traveler --state stale
manga status --query 何者
```

MCP では `production_status(page_id?, query?, state?, character?)`。条件はすべて AND。query はページ・コマ・人物・場面・写植の ID、場面説明、画角、演出指示、話者、本文に対する大文字小文字を区別しない部分一致。人物が言及されただけのコマを除くには character で出演者 ID を完全一致させる。state は ready / missing / stale / modified / untracked / blocked。blocked は参照欠落などで生成条件を計算できない状態。counts は一致したコマだけの集計。ready でも画質や演出の確認は別途必要。

初期ページで次の配列を edits.json に保存する。

```json
[
  {"panel_id":"b","overlay_id":"s1","set":{"text":"待て。"}},
  {"panel_id":"a","set":{"art":{"shot":"Extreme wide"}}}
]
```

```sh
manga patch-page p001 edits.json --expect "$REV" --dry-run
manga patch-page p001 edits.json --expect "$REV"
```

REV は status の対象ページの revision。MCP は `patch_page(page_id, edits, expected_revision, dry_run)` に配列を直接渡す。dry_run の既定値は false。試行結果の revision は変更後の予測値なので、本適用には元の REV を使う。競合時は最新のページを取得し、編集内容を再確認する。

配列順に指定フィールドを上書きする。コマの art と direction は内部フィールド単位で更新し、座標や登場人物などの配列は丸ごと置換する。ID と overlays 配列の変更は禁止。要素の追加や削除は put-page を使う。全編集を反映した時点で検証し、エラーがあれば全件保存しない。CLI の失敗は終了コード 2 と error、MCP の編集失敗は ok=false と error を確認する。

changed_panels はコマ内容の変化、art_changed は生成条件の変化を表す。上の例では a と b が更新され、絵の再検討は a だけ。画像の生成や上書きは行わない。適用後は jobs で必要な素材を確認し、ドラフトで写植と演出を再確認する。ページの revision は共通設定や素材の変更を含まない。外部エディタでの同時書き込みは避ける。

## 作画候補の登録と採用

CLI は `manga generation request.json` で JSON オブジェクトを 1 件処理する。MCP は `generation(request)` に同じオブジェクトを渡す。request.json のパスは CLI の実行位置を基準とし、source はプロジェクト直下を基準とする。以下の例では、各行を個別に使い、山括弧の値を実際の応答で置き換える。

```json
{"action":"register","page_id":"p001","panel_id":"a","expected_hash":"<job_hash>","source":"incoming/a.png"}
{"action":"list"}
{"action":"promote","candidate_id":"<candidate_id>"}
```

1. `manga jobs` または list_art_jobs で job_hash を取得し、外部生成したコマ単位の PNG を register する。
2. list の候補を見比べ、意図に合う candidate_id だけを promote する。登録だけでは作画は切り替わらない。
3. 差し替えは現在の画像を確認し、`manga jobs --all` の asset_sha256 を replace_sha256 として promote に追加する。承認済みページの解除には明示的な許可を得る。

### 有料生成の見積もり

```json
{
  "action":"generate",
  "targets":[{"page_id":"p001","panel_id":"a","expected_hash":"<job_hash>"}],
  "budget_cents":100,"unit_cents":10,"workers":1,"retries":0,"variant":0,
  "dry_run":true
}
```

例の金額は説明用。dry_run=true でキャッシュ適用後の requests、最大予約額 reserve_cents、累積見積額 spent_cents、予算内かどうかを示す within_budget を確認する。targets は 1〜32 件、workers は 1〜4、retries は 0〜2。再試行分も予約する。別候補を生成する場合は variant を変える。

budget_cents はプロジェクトの累積上限として毎回指定する。unit_cents はリクエスト 1 回あたりの利用者指定の見積額であり、サービス側の請求上限は保証しない。実行環境で OPENAI_API_KEY と MANGAFORGE_ALLOW_PAID=1 を設定すると、dry_run=false または省略時に未生成分が課金対象になる。承認された予算とサービス側の制限を確認し、鍵はリクエスト、原稿、ログに含めない。

## 原作照合と入稿

```sh
manga validate --require-assets
manga render --page p001
manga review p001 status --source source.md
manga review p001 request_changes --expect "$REVIEW_REV" --reviewer editor --findings findings.json
```

MCP は `review_page(page_id, action, expected_revision, findings, source, reviewer)`。初回の原作パスは既定で source.md。別の原作を指定するときは status とその直後の変更で同じ source を指定する。REVIEW_REV は review の status 応答の revision を使う。ページ編集用の revision とは異なる。原作とプレビューを見比べ、問題がある場合のみ request_changes で次の形式の配列を記録する。重大度の区別や読者への影響、原因仮説、再作画の要否を含む拡張形式は [審査ガイド](REVIEW.md) を参照。

```json
[{"target":"p001/b/s1","severity":"error","evidence":"門番の尾が旅人を指している","fix":"尾の先を門番の口元へ移す"}]
```

対象はページ、ページ/コマ、ページ/コマ/写植のいずれか。重大度は error または warning。remaining_rounds を確認し、修正後は再検証・再描画して最新の review revision を取得する。回数を使い切ったら編集判断に戻す。問題がなければ各ページで次の承認を行い、全ページの承認後に publish を一度実行する。

```sh
manga review p001 approve --expect "$REVIEW_REV" --reviewer editor
manga publish --bleed-mm 3 --marks-mm 5
```

MCP は `publish(bleed_mm=3, marks_mm=5)`。output/print/manifest.json で PDF・各ページ・見開きの出力先を確認する。承認済み原稿への変更が許可された場合のみ、最新の review revision と reviewer を指定して unlock し、修正・再レビュー・再承認する。

## ページをまたいで演出を点検する

```sh
manga flow --sheet
manga flow --page p002 --panel reply
```

MCP は `editorial_flow(page_id?, panel_id?, sheet=false)`。ページ順と各コマの order に従い、画角、登場人物、演出指示、写植の種類、台詞量を返す。実際の読者の視線は画像で確認する。ページIDだけでそのページに絞り、コマIDも指定すると改ページをまたいで直前・指定・直後の最大3コマの話者と台詞も取得できる。focus が真のコマが対象。集計は抽出範囲に限る。

- dialogue_chars は speech、shout、thought の空白と改行を除く文字数。silent は写植が一つもないコマ数。ナレーションや擬音だけのコマも overlays から区別できる。
- density は ready の絵だけを対象に、作画のトリミングと変形枠を反映し、枠線・効果・写植を重ねる前の長辺256pxで比較する。ink は平均の暗さ（白0、黒1）、edges は枠際を除き PIL FIND_EDGES の出力が64以上の画素の割合。計測対象がないときは null。線の細かさや影の変化に気付く目安で、品質点ではない。
- sheet を指定した場合だけ対象ページ全体を仮合成し、右上から左へ並べた一覧を preview/ に保存する。戻り値の sheet がプロジェクト相対パス。ページ名の * は ready 以外の絵を含む印。絵を登録する前のネームでも使用できる。出力済み原稿には触れない。
