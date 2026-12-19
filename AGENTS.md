# MangaForgeを使うエージェントへの指示

制作方針は [VISION.md](VISION.md)。継続開発は [HANDOFF.md](HANDOFF.md) を起点にする。演出意図は direction.purpose、絵の条件は direction.density 等、発話者は overlay.speaker。顔や手元は合成座標で keep_clear に指定し、トリミング変更時に再確認する。

- 原作、脚本、キャラクター設定画を読み、演出設計と品質判断に集中する。
- AI画像生成はコマの絵だけ。画面にコマ枠、セリフ、吹き出し、擬音、透かしを含めない。
- project.jsonを共有画風・人物の正本とし、無断で画風・キャラクター同一性を変えない。
- 新規ページは create_layout / manga layout を基準にし、自由演出が必要なら正規化座標で定義。
- get_schema / manga schema で定義を確認し、get_pageのrevisionを使いput_pageで更新する。
- validate_projectでエラーがゼロになってから draft を描画し、ネーム・文字・視線誘導をレビュー。
- list_art_jobs で missing/stale/modified/untracked だけを処理し、参照画像の実体を利用する。生成依頼のjob_hashを保持。
- 外部の生成画像をincoming/に保存し、attach_artworkへjob_hashをexpected_hashとして渡す。
- preview_pageの画像をレビューする。機械検証合格だけで品質合格としない。
- セリフ修正・吹き出し移動・コマ枠変更はJSONで行う。絵が変わらない修正では外部画像生成を呼ばない。
- 画風の一貫性、人物同一性、身体・手・表情の自然さ、衣装や小物・背景・光の連続性、原作との整合性、視線誘導、余白、セリフの自然さをレビューする。
- 修正対象だけを再実行し、他の承認済みコマや画風は無断で変更しない。
- 最終出力は validate_project(require_assets=true) とレビュー合格後にrender_pages(draft=false)。
- 同じプロジェクトへの同時書き込みを避ける。画像生成は並列でも、素材登録・設計変更は逐次行う。
- 機械検証で発見できない問題、使用したモデル・参照、未実施の視覚レビューを成果報告に明記する。

## 差分制作
- 最初に production_status / manga status で対象IDとページrevisionを絞る。patch_page の dry_run=true で art_changed を確認し、同じ元revisionで保存する。詳細は OPERATIONS.md。
- 既存の絵の置換には明示的な変更指示と現物確認が必要。list_art_jobs(all_jobs=true) の asset_sha256 を replace_sha256 に渡す。競合時に最新値で自動再試行しない。
- preview_page は preview/ に出力。render_pages は draft でも output/ を上書きする。ASSET_UPSCALE は入稿前に解消する。引き継ぎは DEVELOPMENT.md。

## v0.2 の審査と出版
- 新規制作は README 冒頭から該当工程のガイドだけを開く。外部作画は generation の register → 候補の目視確認 → promote。課金は既定で無効。見積限度を超える場合に上限を自動で引き上げない。
- 原作をプロジェクト内に保存し、review_page に同じ source を渡す。審査 revision とページ編集 revision は異なる。修正依頼には対象・重大度・根拠・修正案を含める。承認済みデータの unlock は明示指示があるときだけ行う。
- render は校正用。全ページをレビュー後に publish で版を確定する。返された manifest のファイルだけを使用し、未検証の商業印刷適合性を保証しない。
