# 制作状態の検索とページの差分更新

プロジェクトのルートで実行する。別のディレクトリからは `manga --project DIR status` のように指定する。

```sh
manga status --page p001
manga status --character traveler --state stale
manga status --query 何者
```

MCP では `production_status(page_id?, query?, state?, character?)`。条件はすべて AND。query はページ・コマ・人物・場面・写植の ID、場面説明、画角、本文に対する大文字小文字を区別しない部分一致。人物が言及されただけのコマを除くには character で出演者 ID を完全一致させる。state は ready / missing / stale / modified / untracked / blocked。blocked は参照欠落などで生成条件を計算できない状態。counts は一致したコマだけの集計。ready でも画質や演出の確認は別途必要。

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

配列順に指定フィールドを上書きする。art は内部フィールド単位で更新し、座標や登場人物などの配列は丸ごと置換する。ID と overlays 配列の変更は禁止。要素の追加や削除は put-page を使う。全編集を反映した時点で検証し、エラーがあれば全件保存しない。CLI の失敗は終了コード 2 と error、MCP の編集失敗は ok=false と error を確認する。

changed_panels はコマ内容の変化、art_changed は生成条件の変化を表す。上の例では a と b が更新され、絵の再検討は a だけ。画像の生成や上書きは行わない。適用後は jobs で必要な素材を確認し、ドラフトで写植と演出を再確認する。ページの revision は共通設定や素材の変更を含まない。外部エディタでの同時書き込みは避ける。
