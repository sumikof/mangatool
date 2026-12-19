# 作画候補の管理

CLI は `manga --project WORK generation request.json`、MCP は `generation(request)`。
以下の JSON はそれぞれ独立した依頼。ハッシュは jobs の最新値に置き換える。

## 外部制作（API 不要）

```json
{"action":"register","page_id":"p001","panel_id":"a","expected_hash":"JOB_HASH","source":"incoming/a.png"}
```

プロジェクト内の PNG を候補に登録する。候補の path で画像を確認する。
同一入力を再登録しても候補は増えない。次の依頼で一覧と履歴を取得できる。

```json
{"action":"list"}
```

## 採用前のページ比較

```json
{"action":"compare","candidate_id":"CANDIDATE_ID"}
```

返却値の `path` はプロジェクト内の `preview/compare-….png`。左に現行、右に対象コマだけを差し替えた案を、同じ原寸・トリミング・写植で並べる。右綴じの見開きとは異なる比較順。『客ひとり』では p004/c10 の手の開き具合を、前後の櫓と娘の反応を含めて比較する。

承認中でも比較できる。原稿や作画履歴の変更・候補採用・課金通信は行わない。作画条件が古い候補や破損したファイルは拒否する。未登録箇所は下書き表示。対象の現行状態は `current_status` と `current_sha256` で確認する。`issues` は現行、`candidate_issues` は仮合成案の機械検証結果。採用前に拡大警告の有無も比べる。採用後は改めて素材を含めた検証と審査を行う。

## 採用

採用は明示操作。古いジョブや改変された候補は拒否する。既存画像の差し替えには
`replace_sha256` に現在の画像の SHA-256 が必要。採用履歴と現行画像は区別し、
現行状態は jobs --all で確認する。

```json
{"action":"promote","candidate_id":"CANDIDATE_ID"}
```

## 有料生成（既定無効）

```json
{
  "action":"generate",
  "targets":[{"page_id":"p001","panel_id":"a","expected_hash":"JOB_HASH"}],
  "unit_cents":50,"budget_cents":100,
  "workers":1,"retries":0,"variant":0,"dry_run":true
}
```

- dry_run はネットワーク送信せず、キャッシュを除いた最大試行費用と予算内かを返す。
  **省略時は実行**。実行環境に MANGAFORGE_ALLOW_PAID=1 と OPENAI_API_KEY の両方を設定すると、
  指定したコマのプロンプトと選択済み参照画像を OpenAI に送る。信頼する操作者だけに許可する。
  キーは依頼やファイルに書かない。生成成功後も採用は別操作。
- 例の金額は仮値。unit_cents は入力画像等も含む試行単価の見積もり、
  budget_cents はプロジェクト累積見積額の上限（いずれも米セント、1～1000000）。
  依頼者が指定するため、実請求の保証や管理者による強制上限にはならない。
  サービス側でも利用制限を設定する。失敗試行も計上する。
- 最大32対象、workers は1～4、retries は0～2。HTTP 429 と 5xx のみ再試行。
  タイムアウトは二重課金を避けるため再試行しない。部分成功時は errors と候補を確認する。
  同じジョブと設定ならキャッシュを再利用する。別案には variant（0～9999）を変更する。
  variant はキャッシュ識別子で、生成シードではない。
- ImageProvider 実装 OpenAIImages は gpt-image-1 の medium を使用し、
  縦横比に応じた3サイズから選ぶ。参照なしでは generations、ありでは edits（最大16枚）。
  外部サービスの可用性と料金は利用前に確認する。実課金による疎通は未検証。
- generation.json と candidates/ は制作資料として保管する。台帳には設定、成功候補の指示・
  参照ハッシュ、試行回数・時間・見積額が残る。処理中断時には最大見積額の予約が残り得る。
  プロセスの停止と請求履歴を確認してから .generation.lock の除去と台帳の照合を行う。

運用側で MANGAFORGE_MAX_CENTS（累積見積上限）と MANGAFORGE_MIN_UNIT_CENTS（試行単価の下限）を設定すると、依頼の値より厳しい方を採用する。各値は1～1000000。いずれも任意で、プロジェクトの台帳内の見積額に対する制限。別プロジェクトやプロバイダーの実請求には適用されない。
