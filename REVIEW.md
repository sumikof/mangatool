# ページ単位の編集審査

機械検証は描画・データの整合性を確認する。原作との一致、人物の顔・手・姿勢・衣装、光源、視線の順序、余白、台詞の自然さ、前後のページとの緩急は担当者または視覚評価エージェントが判断する。審査 API 自体は画像を評価しない。代理の素材しか確認できていない場合は本番原稿を承認しない。

## 操作

1. 原作をプロジェクト内の `source.md` に置く。別名の場合は初回の状態確認と記録の両方で `--source 原作の相対パス` を指定する。以後は記録済みのパスが既定となる。
2. `manga --project work review p001` で `revision` を取得する。審査対象の原稿、原作、作画の参照設定を照合し、画面で文字の収まりや読み順を確認する。
3. 問題があれば次の配列を `findings.json` に保存する。対象はページ、ページ/コマ、ページ/コマ/文字要素のいずれか、既存の error と warning に加え、critical・major・minor を指定できる。

```json
[{"target":"p001/b/s1","severity":"error","evidence":"尾が旅人を指し、門番の発話に見えない","fix":"尾の先端を画面左の門番へ移す"}]
```

```sh
manga --project work review p001 request_changes --expect "$REV" --reviewer editor --findings findings.json
```

4. 対象箇所だけを修正し、再度状態を取得して再審査する。変更のない再提出と承認は拒否する。修正依頼は各ページの承認サイクルごとに3回まで。上限到達時は自動修正を止め編集者へ引き継ぐ。手動修正後の承認は可能。上限は記録された修正依頼の回数で、通常の編集回数や画像生成料金は含まない。
5. 指摘の解消を確認し、全コマに有効な作画があるページだけを承認する。全ページの承認後に出版用の出力を実行する。

```sh
manga --project work review p001 approve --expect "$REV" --reviewer editor
manga --project work publish
```

## 読者への影響と修正範囲

初見の読者には制作意図を伏せて原稿を見せ、どの絵や文で読み違えたかを聞く。目に見える根拠と制作上の原因を分ける。下は発話者を読み違えた場合の例。

```json
[{
  "target": "p001/b/s1",
  "category": "speaker",
  "severity": "major",
  "evidence": "吹き出しの尾が門番の口を越えて旅人を指している",
  "reader_impact": "止まれと言ったのが旅人に見える",
  "root_cause": "作画後に口元の位置が移動した可能性がある",
  "cause_basis": "hypothesis",
  "proposed_fix": "尾を門番の口元の手前で止める",
  "regeneration_required": false,
  "status": "open"
}]
```

- 必須項目は target・severity・evidence と、proposed_fix か従来の fix のどちらか一つ。コマと文字要素の対象には、art.scene_id の参照先と一致する場合だけ `ep1/p001/b/s1` のように話IDを前置できる。
- category は再発箇所を探すための分類名。reader_impact に読み手への影響を書く。原因不明なら root_cause は省く。原因の仮説は cause_basis を hypothesis とし、省略時も仮説として読む。比較で裏付けられた場合だけ verified を使う。
- regeneration_required は画像再生成の要否を示す真偽値。未判定なら省略する。指定だけで生成や課金は行われない。
- status は open（既定）か resolved。再審査では未解決の指摘をすべて再掲し、解決済みの項目も併記できる。request_changes には少なくとも一つの未解決項目が必要。open_count は最新の審査イベントに記録した未解決件数を返す。過去のイベントは書き換えない。全件解消を目視確認してから approve を行うと、最新の指摘一覧は空になる。コードは意味的な解消を判定しない。

## 保護範囲

- 審査用 revision は通常のページ revision と異なる。プロジェクト全体の設定とページ順、対象ページの JSON、原作パスと内容、フォントの実体、各生成依頼・画像のハッシュと状態、審査履歴を含む。設定とページの JSON は正規化して比較する。
- 承認済みページとその作画はロックされる。変更には最新の審査 revision で `manga --project work review p001 unlock --expect "$REV" --reviewer editor` を実行する。共有設定の更新とページ追加には全承認ページの解除が必要。ほかの既存ページの本文や画像は個別に修正できる。
- 外部で原作などを変更すると locked が真のまま approved が偽になり出版できない。解除して再審査する。通常の render は確認用に引き続き利用できる。
- 審査履歴は `reviews/<ページID>.json` に保存する。署名やユーザー認証はなく、ローカルファイルへの直接書き込みは防げない。履歴も作品と一緒にバックアップする。状態の一致は指摘の意味的解消やレンダラー更新後の画素一致を保証しない。
