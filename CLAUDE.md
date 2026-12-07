# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## プロジェクトの目的

自治体業務で **ディシジョンモデル**(TypeSafe AI の「Jev」に代表される System One 型の、型付き確率判断のモデル)を活用できるかを検討・検証するワークスペース。
題材は「住民の相談文から、必要な手続を練馬区の手続一覧(オープンデータ)から全部出す」こと。同じ相談・同じ候補で次を比べる。

1. **Gemini Decisions API**(`gemini-decision-1`、クラウド)
2. **ローカルの判定特化モデル**(`nimble:9b-q4_K_M`、Ollama の `/v1/systemone`)
3. **ローカルの生成型LLM**(`gemma4:12b-it-qat` ほか。Y/N の確率から判定を作って代用)

- Jev 本体(`https://api.typesafe.ai/v1/systemone`, `jev-latest`)は比較の基準として扱うが、API キーがないため未検証。
- Cloudflare Workers AI Clef は、2026-12-07 にユーザーの判断で検証の対象外にした。仕様は下の表に残している。
- 結果のまとめは `比較結果.html`(`eval/make_report.py` で生成)、Markdown 版は `比較結果.md`(同じスクリプトで生成)、経緯は `docs/log/`、公開用の記事の原稿は `docs/note/`。デモ動画は `docs/demo/` に出力するが、git 管理外(公開しない)。

git で管理している(記録の方針は「検証の記録」の節)。Python のコードは 3.9 の標準ライブラリだけで書いている。

## 再現手順(他の人が同じ検証をする場合)

### 必要な環境

- macOS(Apple Silicon、メモリ 16GB で検証した)。Python 3.9 以上(標準ライブラリのみ)。
- Ollama 0.35 以上(`/v1/systemone` を使うため。検証は 0.40.7)。
- Ollama のモデル(取得前に「モデルのダウンロード」の節の安全確認をする):
  - `embeddinggemma`(検索用、必須)
  - `nimble:9b-q4_K_M`(ローカルの判定特化モデル、5.6GB)
  - `gemma4:12b-it-qat`(ローカルの生成型LLM、7.2GB。比較する場合)
- Gemini API キー(Google AI Studio)。環境変数 `GEMINI_API_KEY` で渡す(README の「API キーの扱い」)。互換のためルートの `.env` も読むが、推奨しない(読んだときは警告を出す)。`.env` は git 管理外。
  - **無料枠では入力が Google の製品改善に使われる。実在の住民データは送らない。**テストの相談文はすべて架空のもの。
- デモの録画だけに使うもの:Node.js、Playwright(`playwright-core` と Chromium)、ffmpeg、Swift(MP4 の書き出し)。パスは環境変数 `PLAYWRIGHT_CORE` / `FFMPEG` で指定する。

### データの準備

```
git clone https://github.com/pons-llc/procedure_ai_search data/procedure_ai_search
git -C data/procedure_ai_search checkout fb80b14
```

- 練馬区の手続一覧 367 件(CC BY 4.0)。元の CSV `data/procedure_ai_search/preprocess/tetuzuki .csv`(ファイル名に空白あり)は Shift-JIS。
- UTF-8 に変換した `data/tetuzuki.utf8.csv` と、`data/pages_manifest.json`(区の詳細ページの取得結果の一覧)は、リポジトリに含めている。
- `data/descriptions.json`(詳細ページを要約した手続の説明:対象者・必要になる場面・主な条件・期限)は、区のサイトの文章をもとにしているので git 管理外(公開しない)。見本の `data/descriptions.example.json`(出産の相談の3件)を同梱し、本体がないときは `common.load_descriptions()` が見本を読んで警告を出す。
- 説明を作る場合(`--desc` の検証を再現するときは必須):
  1. `eval/fetch_pages.py`:robots.txt を守り、2秒間隔でページを取得する。本文は `data/pages/`(git 管理外)。
  2. `eval/desc_batches.py make`:要約の作業ファイルを作る。
  3. Claude Haiku のサブエージェントで要約する。手順は `docs/log/2026-12-07.md`。
  4. `eval/desc_batches.py merge`:要約を統合する。

### 実行の順番

Ollama を使う手順は、先に「ローカルLLM(Ollama)」の節の起動手順を踏む。

1. **検索候補を作る**(Ollama が必要。結果は保存済みなので、テストセットを変えたときだけ):
   ```
   /usr/bin/python3 -I eval/make_candidates.py --k 30 --testset testset_multi.json --out candidates_multi_k30.json
   ```
2. **Gemini で判定する**(主な条件:タグで候補を足す+説明あり):
   ```
   /usr/bin/python3 -I eval/run_gemini.py --mode multi_tags --event-tags --desc
   ```
3. **ローカルの生成型LLMで判定する**(同じ条件。1問あたり数分かかる):
   ```
   /usr/bin/python3 -I eval/run_local_multi.py --tags --event-tags --desc
   ```
4. **ローカルで、候補を1件ずつ送る形と、まとめて1回で送る形を比べる**(3 の候補を使う):
   ```
   /usr/bin/python3 -I eval/run_local_batch.py
   ```
5. **ローカルの判定特化モデル(Nimble)で判定する**(3 の候補を使う):
   ```
   /usr/bin/python3 -I eval/run_local_systemone.py --chunk 12
   ```
6. **レポートを作る**(結果ファイルから `比較結果.html` と `比較結果.md` を作る。数値は手で書き換えない。検証1〜6の結果ファイルはすべてリポジトリに入っているので、一部だけやり直しても作り直せる):
   ```
   /usr/bin/python3 -I eval/make_report.py
   ```
7. **デモ**(任意):`scripts/start-demo.sh` で起動し、http://127.0.0.1:8765 を開く。録画するときは別のターミナルで `node scripts/record-demo.js <出力フォルダ>` を実行する。

### スクリプトと結果ファイル(`eval/results/`)

| 検証 | スクリプト | 結果ファイル |
|---|---|---|
| 1. 手続を1つ選ぶ(choice、36 問) | `run_local.py --k 20 [--desc]` / `run_gemini.py --mode choice [--desc]` | `local_<model>_k20[_desc].json`、`gemini_choice[_desc].json` |
| 2. 必要な手続を全部出す(noul、5 問) | `run_local_multi.py` / `run_gemini.py --mode multi` | `multi_local_<model>.json`、`multi_gemini.json` |
| 3. ライフイベントのタグで候補を足す | `--tags [--event-tags]` を付ける | `multi_tags_*.json`、`multi_evtags_*.json` |
| 4. 説明を区のページで補う | `--desc` を付ける | ファイル名に `_desc` が付く |
| 5. ローカルで全候補をまとめて1回で判定 | `run_local_batch.py` | `batch_vs_single_local_<model>.json` |
| 6. ローカルの判定特化モデル | `run_local_systemone.py --chunk N` | `systemone_local_<model>_c<N>.json` |

- 結果ファイルは上書きしてよい。前の結果は git の履歴で比べる。
- `eval/cache_doc_embeddings.json`(文書の埋め込みのキャッシュ)は git 管理外。初回の検索で自動で作られる。

### 検証の構成

- **共通形式:** state と questions の組み立ては `eval/common.py` に1か所でまとめ、すべてのモデルで使い回す。
- **2段階の判断:** 手続は 361 種類あり、Gemini の choice の上限(255)を超える。そこで、埋め込み検索(`embeddinggemma`)で候補を絞ってから判定する。
- **主な検証(必要な手続を全部出す):** 1つのライフイベントには複数の手続が必要になる。そこで、候補ごとに `noul`(この手続は必要か)を問い、P(yes) が 0.5 以上のものをすべて出す。
  - テストセットは `eval/testset_multi.json` の 5 問。`required` は出ないと漏れ、`acceptable` は出ても誤りとしない手続。
  - 検索だけでは、死亡届や児童手当が候補から漏れる。そこで、先に相談のライフイベントのタグ(出産・死亡・引っ越し・結婚・妊娠)を判定し、そのタグが付いた手続を候補に足す。
- **生成型LLMでの代用:** 記号1文字、または Y/N で答えさせ、最初のトークンの logprobs から確率を作る。この変換方法そのものも検証の対象。
- `eval/providers.py` はクラウド用のアダプタの下書きで、未検証。

### 実行時の注意(Claude Code で作業する場合)

- `python3` は safe-chain のラッパーで、サンドボックス内では失敗する。`/usr/bin/python3 -I` を使う。
- localhost(Ollama、デモのサーバー)への接続は、サンドボックスの外で実行する。
- **API キー:** Claude Code からはキーを読まない(`.env` はサンドボックスが読み取りを禁止している)。Gemini を使うスクリプトは、キーを環境変数に入れたユーザー自身のシェルで `! /usr/bin/python3 -I eval/run_gemini.py ...` のように実行してもらう。
- Gemini の無料枠のレート制限は、1分あたり 5 万トークン。`--dry-run` を付けると、API を呼ばずにリクエストの形と大きさだけ確認できる。

## 速度比較デモ(web/)

- `scripts/start-demo.sh` で起動する。Ollama の起動前チェック → Ollama → `web/server.py` の順に動き、Ctrl+C で Ollama も止まる。
- 画面(http://127.0.0.1:8765):
  - スマホのチャット画面を左右に並べ、出産の相談1問を Gemini と Nimble で同時に判定する。
  - 最初に、左右それぞれのモデルの紹介画面を出す。
  - 回答は手続の一覧で、アコーディオンで詳細を開ける。
  - 最後に、速度と精度の比較結果を大きく出す。精度は、この相談の正解と、5問の検証の結果ファイルから計算する。
- サーバーの API:
  - `POST /api/retrieve`:検索候補を返す(共通の前処理で、時間の比較には含めない)。
  - `POST /api/run`:判定する。`engine` は `gemini` / `decision`(Nimble)/ `local`(gemma)。結果は NDJSON で、段階ごとに流す。
  - `GET /api/meta`:デモの相談の正解と、5問の検証の精度を返す。
- 録画:`node scripts/record-demo.js <出力フォルダ>`。
  - Chromium の画面配信でコマを集め、Gemini の回答後からローカルの回答までを3倍速にする。
  - WebM と MP4 を書き出す。MP4 は `scripts/mjpeg2mp4.swift`(macOS の AVFoundation)を使う。
  - Playwright と ffmpeg のパスは、環境変数 `PLAYWRIGHT_CORE` / `FFMPEG` で指定する。
  - URL に `#rec` を付けると、比較結果を自動では出さず、録画スクリプトから出す。

## 未来像のコンセプト動画(web/future.html)

- 出産の相談から、必要な手続の判定 → マイナポータル連携 → 必要な項目・書類の確認 → 申請書の作成 → 一括送信 → 審査・結果の通知まで、チャットひとつで終わる将来像を見せる。
- **STEP1(必要な手続の判定)だけが実際の動作**で、Gemini Decisions API を呼ぶ。検索候補は保存済みのものを使うので、Ollama は不要。
- **STEP2 以降はすべてイメージ(画面の中だけのモック)**。実在のシステムには接続しない。
  - 画面には常に、イメージであること・個人情報が架空であることの注記を出す。
  - マイナポータルの画面やロゴは真似しない。暗証番号などの入力欄は作らない。
- 右側の「裏側で動いている判定」では、STEP1 は Gemini が実際に返した確率を出す。STEP3・6 は要件ごとの「はい/いいえ」の判定のイメージ、STEP4 は申請項目とデータ元の対応のイメージを出す。
- 最後に「実現に必要なこと=データの構造化(申請項目・必要書類の条件・審査の要件を機械判読できる形に)」を出す。
- 起動は `/usr/bin/python3 -I web/server.py`。ブラウザで http://127.0.0.1:8765/future を開く。`#auto` を付けると自動で再生する。
- 録画は `node scripts/record-future.js <出力フォルダ>`。動画は `docs/demo/future-demo.mp4`(1080×1080 の正方形。スマホで見やすいように2列・大きな文字にしている)。

## System One モデルの共通モデル

文章を生成するのではなく、**state(状態)+ 型付き questions → 各選択肢の確率**を返す。どの系統も同じ構造なので、比較用のコードはこの共通形に揃え、プロバイダごとの違いはアダプタ層で吸収する。

- 質問タイプ:
  - `noul`: はい/いいえ。返り値は P(yes)。
  - `choice`: 選択肢から1つ選ぶ。criteria は `{選択肢ID: 説明}`、2〜255 個。
  - `score`: 順序付きルーブリックで評価する。criteria は配列で、低い順に 0 始まり。返り値は確率で重み付けした値で、段階の間の値になることもある。
- 各質問は互いに独立に評価される。複雑な判断はアトミックな質問に分解し、結果はコード側で組み合わせる。
- `choice` は「当てはまるものがない」場合も確率をどれかの選択肢に割り振る。`other` などの受け皿か、確信度のしきい値を必ず用意する。

## プロバイダごとの差分(実装時に要注意)

| | Jev(基準) | Gemini Decisions API | Ollama `/v1/systemone`(Nimble) | Cloudflare Clef |
|---|---|---|---|---|
| エンドポイント | `POST api.typesafe.ai/v1/systemone` | `POST generativelanguage.googleapis.com/v1beta/decisions`(SDK: `client.decisions.create`, google-genai 3.2+, `api_version="v1beta"`) | `POST localhost:11434/v1/systemone` | `env.AI.run("@cf/cloudflare/clef", …)` または REST `…/accounts/{id}/ai/run/@cf/cloudflare/clef` |
| model 値 | `jev-latest` | `gemini-decision-1` | `nimble:9b-q4_K_M` など | ボディに `"model": "clef"` または `"clef-flash"` が必須 |
| 状態の項目名 | `state` | **`input`**(string / Content[]) | `state` | `state`(文字列か JSON)と `images`(最大4枚、base64 のみ) |
| 質問の数 | — | 1〜1,000 | 1〜64 | 1〜64 |
| 質問IDの制約 | — | `[A-Za-z0-9_-]+`、64文字まで(**`.` は使えない**) | — | 英数字と `_ . -`、100文字まで |
| noul の criteria | `criteria` | `true_description` / `false_description` | `criteria.true` / `criteria.false`(省略可) | `criteria.true` / `criteria.false` |
| noul の返り値 | `noul` | `noul`(0.01〜0.99 にクランプ)と `confidence` | `noul` | `noul` のみ |
| コンテキスト長 | — | 262,144 トークン | Nimble は 8,192 トークン(質問ごとに「状態+同じリクエストの全質問」)。超えると HTTP 500 | 65,536 トークン(超えると state が切り詰められる) |
| 入力モダリティ | テキスト、JSON、画像 | テキスト、画像、音声、動画、PDF | テキスト(画像は対応モデルのみ) | テキスト、JSON、画像 |
| usage の項目名 | `input_tokens` / `output_tokens` | `total_input_tokens` など | `input_tokens`(共有部分も質問ごとに数える)/ `output_tokens` | `input_tokens` / `output_tokens` |
| 料金(入力トークン、出力は無料) | $0.042/M | $0.10/M(無料枠あり) | 無料(ローカル) | $0.24/M |
| 認証情報 | `TYPESAFE_API_KEY` | `GEMINI_API_KEY` | なし | `CLOUDFLARE_ACCOUNT_ID` / `CLOUDFLARE_AUTH_TOKEN` |

- Gemini では、`choice` の選択肢が UTF-8 のバイト順に並べ替えられてから評価される。同点の場合は辞書順で先の選択肢になる。
- Gemini の安全フィルタに引っかかると HTTP 400 が返る(`error.code`: `safety`, `prohibited_content` など)。
- データの扱い: Gemini の無料枠では入力が「製品改善に利用」される(有料枠では利用されない)。Clef はゼロデータリテンション。Ollama はローカルで完結する。**実在の住民データは無料枠に送らない。**
- 一次情報:
  - https://docs.typesafe.ai/llms.txt
  - https://aistudio.google.com/docs/decisions-api
  - https://docs.ollama.com/api/systemone.md
  - https://developers.cloudflare.com/workers-ai/models/clef/

## ローカルLLM(Ollama)

検証に使った環境は Mac mini(ユニファイドメモリ 16GB)、Ollama 0.40.7。GPU が使えるのは約 10〜12GB なので、モデル本体は 9GB 前後が上限の目安。

インストール済みモデル:

- `nimble:9b-q4_K_M`(5.6GB、判定特化モデル)。2026-12-07 に追加。Bespoke Labs 製で、Qwen3.5-9B を調整したもの。Apache 2.0。
  - Ollama の `/v1/systemone`(Ollama 0.35 以降)で、Jev と同じ形の state と questions を送れる。
  - 質問ごとに「状態+同じリクエストの全質問」を 8,192 トークンに収める必要がある。候補が多いときは分けて送る(`--chunk 12`)。
  - 1リクエストに入る質問は 64 問まで。日本語の評価は公表されていないが、今回の検証では日本語でも動いた。
- `gemma4:12b-it-qat`(7.2GB、256K コンテキスト)。生成型の主力モデル。2026-12-07 に追加し、生成速度は約 13 tok/s。
- `qwen3.5:9b`, `qwen3.5:4b`
- `gemma4:e4b`, `gemma4:e2b`
- `embeddinggemma:latest`(埋め込み専用)

- `gemma4:26b`(MoE)と `gemma4:31b` は 16GB 以上あり、このマシンでは動かない。
- サーバは常駐していない(API: `http://localhost:11434`)。
- **起動前に必ず `scripts/ollama-precheck.sh [必要GB]` を実行する**(必要GBのデフォルトは 9 で、12B を想定)。終了コードに応じて次のように対応する。
  - `0`(起動してよい):`ollama serve` をバックグラウンドで起動する。
  - `1`(メモリ不足):起動しない。スクリプトが出すメモリ使用量の多いアプリ一覧をユーザーに見せ、不要なアプリを終了するよう促す。終了してもらったら再チェックする。アプリをこちらで勝手に終了しない。
  - `2`(すでに稼働中):起動せず、そのまま使う。
- 検証が終わったら Ollama を停止する(バックグラウンドタスクを止める。または `pkill ollama`)。
- 計測の前に、一度軽いリクエストを送ってモデルを読み込んでおく(読み込みの時間を計測に含めない)。

### モデルのダウンロード

先に安全性を確認し、その結果をユーザーに見せてから取得する。

- 配布元:Ollama の公式ライブラリや、開発元の正式な公開物か。転載やなりすましでないか。
- 形式:GGUF など、実行コードを含まない形式か。pickle(`.bin` / `.pt`)や `trust_remote_code` が必要なものは避ける。
- ライセンス、モデルカード、ダウンロード数、既知の問題。
- 取得後は `ollama show <model>` で、ライセンスと機能(capabilities)を確認する。

## 検証の記録

- 検証は1回ごとにコミットする。コミットメッセージには、条件と結果の要点を書く。
- `docs/log/YYYY-MM-DD.md` に検証ログを書く。雛形は `docs/log/TEMPLATE.md`。何をなぜ変えたか、次に何をするかを残す。
- 結果ファイル(`eval/results/`)は上書きしてよい。前の結果は git の履歴で比べる。

## 公開リポジトリの更新

- 公開先は https://github.com/pons-llc/procedure-decision-model(MIT)。手元の `main` とは履歴がつながっていない(手元の履歴には公開しない動画などが残っている)。
- **`main` をそのまま push しない。**更新は `scripts/publish.sh "更新の内容"` で行う。`main` のコミット済みの状態を `public` ブランチに1コミットとして積み、`public` だけを `origin/main` に push する。
- スクリプトは、公開しないファイル(`.env`、`docs/demo/`、`data/descriptions.json` など)やキーらしき文字列があれば止まる。差分を見せて確認してから push する。`--dry-run` で確認だけできる。
- 公開は外向きの操作なので、Claude Code から実行する前にユーザーの了承をとる。

## 方針

- 検証データはダミーにする。ローカルとクラウドの比較では、どのデータを外部に送信したかを記録する。
- プロンプト、state、questions、評価観点は1か所(`eval/common.py`)で定義し、すべての系統で使い回す。質問IDはすべての制約を満たす `[A-Za-z0-9_-]{1,64}` に揃える。
- 区のサイトからの取得は robots.txt を守り、2秒以上の間隔をあける。
- Cloudflare 関連の作業では `cloudflare` / `wrangler` / `cf-cli` スキルを参照する。
