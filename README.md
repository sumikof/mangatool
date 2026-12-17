# MangaForge Agent — 漫画制作エージェント用ツール

v0.1.0 / ローカル実行のMVP

## 目的

AIに漫画のページを直接描かせるのではなく、**ネーム・絵・文字・コマ枠を分離**する。
AIエージェントは原作を読み、演出を決め、画風やキャラクターの設定を管理し、コマごとのイラストを生成する。
ツールは同じ入力から再現可能なページを組版し、構文、位置、文字の収まり、画像の更新状態を検証する。

```text
原作・章構成
    ↓ エージェント（編集・脚本・演出）
project.json / pages/*.json
    ↓ create_layout / validate_project
ネームと吹き出し位置の確認
    ↓ list_art_jobs
画像生成エージェント（コマに文字・枠は入れない）
    ↓ attach_artwork
アート・コマ枠・吹き出し・文字を合成
    ↓ preview_page（視覚レビュー）
必要なコマ / テキストのみ修正
    ↓ render_pages
PNG / レイヤーPNG / PDF
```

### AIと機械の分担

| 制作工程 | 主担当 | データ |
|---|---|---|
| 原作理解・脚本・場面選定 | AI | 原作は外部管理 |
| ページ構成・画角・構図・コマの順序 | AI、配置計算はツール | page.panels |
| キャラクター・衣装・画風・参照画像 | AI、設定をツールが固定管理 | project.style, characters |
| イラストの制作 | 外部画像生成AI | assets/{page}/{panel}.png |
| コマ枠、余白、マスク、トリミング | ツール | rect, polygon, focus |
| セリフ、吹き出し、ナレーション、描き文字 | AIが内容と位置を指定しツールが描画 | overlays |
| 文字サイズ調整、縦書き、基本禁則処理 | ツール | overlays + font |
| 構文、重複、範囲、文字収まり、古い画像の検査 | ツール | validate |
| 作画の自然さ、顔の一貫性、構図、原作整合 | 視覚・文章を読むAIまたは編集者 | preview |
| 出版用書き出し | ツール（現版はラスター） | output/ |

**重要:** 画像生成APIや特定画像モデルは内蔵しない。使うエージェントが利用できる画像生成サービスを呼び出し、成果物を登録する設計。参照画像を画像生成サービスに渡すことを忘れないこと。

## インストール

Python 3.10以降。Pillow、jsonschemaが必要。MCPはオプション。
依存パッケージを取得できる環境を想定。

```bash
python -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows PowerShellの場合: .venv\Scripts\Activate.ps1
python -m pip install -e ".[mcp]"
```

MCP不要の場合は `python -m pip install -e .` でよい。実行ファイルは `manga`。
インストールせず依存関係が既にある場合は、ルートから `python -m mangaforge` でも実行できる。

### 日本語フォント

`project.json` の `canvas.font` は既定で `auto`。日本語フォントを探す。
固定したい場合は、利用許諾のある同一の日本語TTF/OTF/TTCを `fonts/` に置き、`"font":"fonts/myfont.otf"` と指定する。
Pillowがlibraqm対応でない場合、日本語縦書きは明示的にエラーにする。
このパッケージにはフォント自体は含めない。OSを越えた完全なピクセル一致にはPillow、フォント、レンダラー環境も統一すること。

## 最短の利用手順

```bash
manga init my-manga --title "門前の旅人"
manga --project my-manga validate
manga --project my-manga render --draft --layers
manga --project my-manga jobs --all
```

`output/p001.png` に絵なしネームが作成される。サンプルは `examples/sample/` にも入っている。

コマ画像を外部の画像生成AIで生成したら、該当のジョブに含まれる `job_hash` を指定して登録。

```bash
manga --project my-manga attach p001 a ./generated-a.png --expect JOB_HASH
manga --project my-manga jobs
# 全コマの絵が登録され、最新であることを検証
manga --project my-manga validate --require-assets
manga --project my-manga render --layers --pdf
```

- `jobs` は未作成・古い・改変された画像を抽出する。 `--all` なら正常なものも含む。
- `--draft` なしのレンダリングは絵が未登録・古い・未追跡の場合に失敗する。編集者の品質承認とは別。
- `--page p001` を指定すれば対象ページだけ処理できる。
- `--layers` はアート・枠・吹き出し文字それぞれの透過PNGを出力する。
- `--pdf` はページのリスト順にラスターPDFを作る。片ページ指定時はそのページのみ。
- 出力は `output/` に上書きする。履歴管理はGitや外部バックアップで行う。

## レイアウト

右綴じ日本語漫画向けに、行を上から下、同じ行内で右から左を既定としてコマを割り振る。

```bash
manga layout --rows 1,2,1 --row-weights 1,0.8,1.2
```

出力は配置用のJSONであり、ページ定義にコピーし、各コマの `art` と `overlays` を追加する。
自由レイアウトの場合は直接 `rect` を指定し、斜めのコマ枠等は `polygon` を追加する。
`order` は読ませたい順番。任意の複雑なコマ間の視線誘導は人間または視覚AIで確認する。

## ファイル構造

```text
my-manga/
  project.json             画風、キャラクター、画面サイズ、ページリスト
  pages/p001.json           ページの設計情報
  references/               キャラクター設定画、画風参考画像
  incoming/                 画像生成エージェントが出力する一時画像（任意）
  assets/p001/a.png         画像素材
  assets/p001/a.json        生成要求と画像のハッシュ
  output/p001.png           ページ合成
  output/p001.art.png       イラスト層
  output/p001.frames.png    コマ枠層
  output/p001.overlays.png  吹き出し・文字層
  output/render-all.json    検証・出力結果
  output/book.pdf           任意
```

ページとプロジェクトには厳格なJSON Schemaがある。

```bash
manga schema project
manga schema page
manga --project my-manga show
manga --project my-manga show --page p001
```

編集は直接JSONを編集してもよいが、MCP / CLIの更新機能では楽観的リビジョン検査を利用できる。
`show` の revision を使い、同じIDのページを更新する。

```bash
manga --project my-manga put-page edited.json --expect REVISION
manga --project my-manga put-project edited-project.json --expect REVISION
# 新規ページは未使用のidにしてリビジョンなし
manga --project my-manga put-page new-page.json
```

新規ページはページリストに追加する。ページ順の変更はproject.jsonを更新。
現版は単一の編集実行プロセスを前提とし、複数エージェントによる同時書き込みは避けること。

### 座標規約

全座標は左上原点、0〜1の正規化値。矩形は `[x,y,width,height]`。
コマの `rect` はページ内、`polygon`、吹き出しの `rect` と `tail` はコマ内。
`art.reserved_regions` は絵のための空白領域で、絵を生成する際の要求に含まれる。
セリフの配置を多少移動するたびに絵を再生成する必要はないが、人物の顔を隠すなどの変更なら構図や予約領域を見直す。

```json
{
  "id": "p002",
  "panels": [
    {
      "id": "a",
      "order": 1,
      "rect": [0.06, 0.04, 0.88, 0.92],
      "art": {
        "scene": "旅人が門を見上げる",
        "shot": "ローアングルの引き",
        "composition": "人物は左側、右上に空白",
        "characters": ["traveler"],
        "continuity": "直前のコマと同じ衣装・光",
        "focus": [0.5, 0.5],
        "reserved_regions": [
          {"rect": [0.62, 0.06, 0.30, 0.32], "purpose": "吹き出し用空白"}
        ]
      },
      "overlays": [
        {
          "id": "b01",
          "kind": "speech",
          "rect": [0.62, 0.06, 0.30, 0.32],
          "text": "ここが、都か。",
          "direction": "vertical",
          "tail": [0.50, 0.42]
        }
      ]
    }
  ]
}
```

`kind`: speech（通常）、thought（思考）、shout（叫び）、caption（ナレーション）、sfx（描き文字）。
`font_scale` は標準文字サイズとの比率、`min_font_scale` は自動縮小の下限。
`direction` はvertical / horizontal。sfxのみrotation可。
`art.focus` は画像トリミング時のセンタリング。0は左/上、0.5は中央、1は右/下。

## MCP構成

MCP対応エージェントからは以下のようなstdioサーバー設定を登録する。実際の設置場所に合わせて絶対パスを置き換える。

```json
{
  "mcpServers": {
    "manga-forge": {
      "command": "/path/to/manga-agent-tool/.venv/bin/manga",
      "args": ["--project", "/path/to/my-manga", "mcp"]
    }
  }
}
```

Windowsではcommandをvenv内の `Scripts/manga.exe` に置き換える。特定クライアントへの登録コマンドはクライアントの仕様に従う。
MCPサーバーは指定したローカルプロジェクトに操作を限定する。画像生成の出力ファイルはプロジェクト内の `incoming/` などに保存し、相対パスで登録する。

| ツール | 主な意味 |
|---|---|
| get_schema | JSON Schemaの取得 |
| get_project / get_page | 現在の構成、リビジョンを取得 |
| create_layout | コマ配置と読み順を機械計算 |
| put_page / put_project | スキーマ・検証・リビジョン付き更新 |
| validate_project | 構造、範囲、重なり、文字、画像状態の検査 |
| list_art_jobs | 必要な画像生成ジョブだけ抽出 |
| attach_artwork | 画像を登録。expected_hash必須 |
| render_pages | PNG・レイヤー・PDF出力 |
| preview_page | 視覚AIが直接確認できるPNG画像を返す |

CLIは一般的なコーディングエージェントやCIに便利。MCPはエージェントがツールとして型付き引数で操作するために便利。**同一コアを使うので二重実装しない。**

## 変更検知

画像生成ハッシュは画風、対象人物の設定、参照画像の内容、場面・画角・構図・アスペクト比・空白予約などを含む。
吹き出しのセリフの変更ではハッシュは変わらない。同じアスペクト比のコマ移動やクロップ位置変更も絵を再利用する。
参照画像の変更や画指示変更で影響する絵だけ `stale` になる。実ファイルのハッシュも記録し、外部改変を検出する。
生成依頼時のハッシュと登録時のハッシュが違う場合は登録を拒否。
ステータス `missing / untracked / stale / modified / ready` は資材管理上の状態であり、品質や編集承認ではない。

## エージェントの推奨ループ

1. 原作から話の目的、各シーン、人物状態と会話を決める。
2. 画風、キャラクター資料、衣装、時代背景の基準を共有設定として固定する。
3. 1ページずつネームを作り、コマ割りを決め、画像なしのdraftをレビュー。
4. 必要なコマのジョブを取得し、実際の参照画像も渡して外部画像生成AIで作画。絵自体に文字を入れない。
5. ハッシュを付けて画像を登録。組版結果を視覚レビューし、下記の品質項目を判定。
6. 修正が絵なら該当コマの画指示を修正、文字や位置ならページJSONのみ修正。全ページ再生成を避ける。
7. 機械検証と編集レビューの双方が完了したら書き出す。

視覚レビュー：読み順、人物の同一性、服装・傷・持ち物の連続性、時刻・光と地理的整合、画風、手や人体、表情の自然さ、吹き出し位置、余白、AI特有の画一性、トリミングの欠落。ツールはこれらを自動認識しない。

## 現版の制約と次の開発候補

- 画像生成モデルの接続・実行は外部エージェント担当。LoRA、seed、ControlNet等はモデル固有のため現版では未統合。
- キャラクター設定や参照画像は画像生成プロンプトに含めるが、同じ顔・画風を保証するものではない。視覚評価とリトライが必要。
- 日本語組版は縦書き、基本的な禁則と文字収まりのみ。完全な漫画写植、ルビ、縦中横、手描き文字加工、厳密な禁則、印刷用トンボ・裁ち落とし・色管理は未実装。
- 任意ポリゴンの重なり判定は低解像度マスクによるため、微細な交差や自己交差は完全検出できない。吹き出しの形状や尾の自然さも視覚確認が必要。
- 出力はラスターPNG/PDF。SVG、PSD、CLIP STUDIO連携、手動編集GUIは未実装。
- 履歴管理、承認ロック、並行処理キュー、コマの世代履歴、モデル別コスト追跡は今後の拡張。
- 現在の自動テストはLinux/Python環境で実行。Windows/macOSでの導入・フォント挙動は未実機確認。

次に追加するなら、①章・話・キャラ状態の継続管理、②画像生成アダプターと並列実行・キャッシュ、③視覚QAの評価スキーマと差分修正、④ページ全体の演出テンプレート、⑤十分な品質の写植とスクリーントーン、⑥編集UIと商業印刷対応、の順を推奨。

## テスト

```bash
python -m unittest discover -s tests -v
```

テストは下書き・完成出力、画像差し替え、再描画一致、参照画像の変更検出、文字と絵の独立、文字あふれ、コマ重複、リビジョン、レイアウト、日本語フォント環境、MCPのstdioプロトコルとプレビュー画像取得を検証する。MCP未インストール時にはそのテストだけスキップする。

## 継続制作と検証例

[操作ガイド](OPERATIONS.md) ／ [開発計画と試験記録](DEVELOPMENT.md) ／ [『一粒』確認用PDF](examples/hitotsubu/book.pdf) ／ [目視レビュー](examples/hitotsubu/review.json)

リポジトリ直下で日本語フォントとRAQMが使える環境から実行する。原作とネームは examples/history.py にある。

```sh
work=$(mktemp -d)
python -m examples.history "$work" --draft-only
# output/*.draft.png でレイアウトを確認後、外部作画を配置
cp examples/hitotsubu/incoming/*.png "$work/incoming/"
python -m examples.history "$work"
```

初回に --font フォントファイル も指定できる。中断時は新規ディレクトリで再実行する。output/workflow.json に画像差分と検証結果、output/ にPDFと art、frames、balloons、text の各PNG、互換用 overlays を出力する。

project.json の任意項目 continuity.version=1 で章、話、場面と人物状態を定義し、コマの art.scene_id で参照する。人物の views に {"front":["references/front.png"]}、art.views に {"traveler":"front"} を指定すると共通資料に正面画を加える。未選択画角や画面外の人物状態は生成条件に含めない。

既存画像の差し替えは `manga jobs --all` で確認後、attach に `--expect JOB_HASH --replace-sha256 ASSET_SHA256` を指定する。MCP は expected_hash と replace_sha256。旧PNGは history/ページ/コマ/SHA256.png に保存。設定やメタデータの履歴は別途保全する。異常終了後の .mangaforge.lock は書き込み中のプロセスがないことを確認してから空ディレクトリを取り除く。
