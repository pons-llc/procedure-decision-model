# ディシジョンモデルで行政手続を案内する検証

住民の相談文から、必要な行政手続を練馬区の手続一覧(オープンデータ)の中から全部出せるかを検証したリポジトリです。

使うのは、文章を生成するLLMではなく**ディシジョンモデル**です。状況と型付きの質問(はい/いいえ、選択肢、段階評価)を渡すと、答えが確率で返ってきます。同じ相談・同じ候補で、次の3つを比べました。

| | モデル | 動く場所 |
|---|---|---|
| ディシジョンモデル | Gemini Decisions API(`gemini-decision-1`) | クラウド |
| ディシジョンモデル | Nimble 9B(`nimble:9b-q4_K_M`、Ollama の `/v1/systemone`) | ローカル |
| 生成型LLM(比較用) | gemma4 12B(`gemma4:12b-it-qat`)。Y/N の確率で代用 | ローカル |

> [!NOTE]
> 個人による検証用のコードです。練馬区とは関係がなく、区の公式なサービスでもありません。テストに使った相談文はすべて架空のものです。

## 結果の概要

出産・死亡・転入・離婚・介護の5つの相談で、必要な手続を全部出せるかを調べました。

| | 判定の時間/問 | 必須の手続を出せた割合 | 出した手続の正しさ |
|---|---|---|---|
| Gemini Decisions API | 約 1 秒 | 100%(17/17) | 84% |
| Nimble 9B(ローカル) | 約 27 秒 | 82%(14/17) | 84% |
| gemma4 12B(ローカル) | 約 38〜49 秒 | 88%(15/17) | 79〜92% |

ローカルの計測には Mac mini(メモリ 16GB)を使いました。詳しい結果は [比較結果.md](比較結果.md) にあります(HTML 版は `比較結果.html`)。どちらも `eval/make_report.py` が結果ファイルから生成します。

## しくみ

1. **検索で候補を絞る**。手続は 361 種類あるので、埋め込み検索(`embeddinggemma`、ローカル)で 30 件に絞ります。
2. **ライフイベントを判定する**。相談が出産・死亡・引っ越し・結婚・妊娠のどれに当たるかを判定し、当てはまったライフイベントのタグが付いた手続を候補に足します。
3. **候補ごとに判定する。**「この手続は必要か」を確率で判定し、0.5 以上のものをすべて出します。

state と questions の組み立ては [eval/common.py](eval/common.py) に1か所でまとめ、すべてのモデルで同じものを使っています。

## 必要な環境

- Python 3.9 以上。標準ライブラリだけで動きます(pip でのインストールは不要)。
- [Ollama](https://ollama.com) 0.35 以上。検索と、ローカルのモデルに使います。`/v1/systemone` は 0.35 以降の機能です。
- Ollama のモデル:
  - `embeddinggemma`(必須)
  - `nimble:9b-q4_K_M`(ローカルの判定特化モデル)
  - `gemma4:12b-it-qat`(生成型LLMと比べる場合)
- Gemini API キー([Google AI Studio](https://aistudio.google.com))。Gemini を使う場合に必要です。
- 検証は macOS(Apple Silicon、メモリ 16GB)で行いました。

## API キーの扱い

**キーを `.env` などの平文のファイルに置く構成は推奨しません。**

- 誤ってコミットしたり、バックアップや同期フォルダに残ったりしやすい。
- 同じフォルダで動くツールや AI エージェントからも読める。

キーは環境変数 `GEMINI_API_KEY` で、実行するシェルにだけ渡してください。

```sh
# 例1: その場で入力する(画面にもシェルの履歴にも残らない)
read -s GEMINI_API_KEY && export GEMINI_API_KEY

# 例2: macOS のキーチェーンに保存しておき、使うときだけ取り出す
security add-generic-password -a "$USER" -s gemini-api-key -w   # 初回だけ。キーを聞かれる
export GEMINI_API_KEY="$(security find-generic-password -s gemini-api-key -w)"

# 例3: パスワードマネージャーの CLI から渡す(1Password の例)
op run --env-file=gemini.env -- python3 -I eval/run_gemini.py ...
```

- 互換のため、環境変数がないときはリポジトリ直下の `.env` も読みます。その場合は警告を出します。`.env` は `.gitignore` に入れてありますが、使わないことを勧めます。
- スクリプトはキーを表示しません。

**データの送信について**:Gemini API の無料枠では、入力が Google の製品改善に使われます。実在の住民の相談や個人情報は送らないでください。ローカルの Ollama は外部に送信しません。

## データの準備

手続一覧は、練馬区の「手続情報一覧」(367 件、CC BY 4.0)を使います。元の CSV は [pons-llc/procedure_ai_search](https://github.com/pons-llc/procedure_ai_search) に含まれています。

```sh
git clone https://github.com/pons-llc/procedure_ai_search data/procedure_ai_search
git -C data/procedure_ai_search checkout fb80b14
```

リポジトリに含めているもの:

- `data/tetuzuki.utf8.csv`:元の CSV(Shift-JIS)を UTF-8 に変換したもの。
- `data/pages_manifest.json`:区の詳細ページの取得結果の一覧(URL と状態だけで、本文は含みません)。
- `data/descriptions.example.json`:手続の説明の見本(出産の相談に関わる3件だけ)。

### 手続の説明(`data/descriptions.json`)は含めていません

検証4以降は、区の詳細ページを要約した手続ごとの説明(対象者・必要になる場面・主な条件・期限)を使っています。この説明は区のサイトの文章をもとにしているので、リポジトリには含めていません。ないときは見本の3件を使い、警告を出します(デモの出産の相談は動きます)。

同じ条件で再現するには、自分で作ってください。

1. `python3 -I eval/fetch_pages.py`:区の詳細ページを取得します(robots.txt を守り、2 秒間隔。本文は `data/pages/` に保存)。
2. `python3 -I eval/desc_batches.py make`:要約の作業ファイルを `data/desc_work/` に作ります。
3. 作業ファイルの指示に従って、LLM で要約します(検証では Claude Haiku を使いました)。
4. `python3 -I eval/desc_batches.py merge`:要約を統合して `data/descriptions.json` を作ります。

`eval/results/` の結果ファイルとレポートは、検証時の説明で作ったものです。

## 実行のしかた

Ollama を起動しておきます(`ollama serve`)。メモリが少ないマシンでは、先に `scripts/ollama-precheck.sh` で空きメモリを確認できます。

```sh
# 1. 検索候補を作る(結果は保存済み。テストセットを変えたときだけ)
python3 -I eval/make_candidates.py --k 30 --testset testset_multi.json --out candidates_multi_k30.json

# 2. Gemini で判定する(GEMINI_API_KEY が必要)
python3 -I eval/run_gemini.py --mode multi_tags --event-tags --desc
python3 -I eval/run_gemini.py --mode multi_tags --event-tags --desc --dry-run   # API を呼ばずに、リクエストの形と大きさだけ確認する

# 3. ローカルの生成型LLMで判定する(1問あたり数分)
python3 -I eval/run_local_multi.py --tags --event-tags --desc

# 4. ローカルで、1件ずつ判定する方式と、まとめて1回で判定する方式を比べる
python3 -I eval/run_local_batch.py

# 5. ローカルの判定特化モデル(Nimble)で判定する
python3 -I eval/run_local_systemone.py --chunk 12

# 6. レポートを作る(比較結果.html と 比較結果.md)
python3 -I eval/make_report.py
```

結果は `eval/results/` に保存されます。検証の種類とスクリプトの対応は [CLAUDE.md](CLAUDE.md) にまとめています。

### デモ(Web アプリ)

```sh
scripts/start-demo.sh                 # Ollama の確認 → Ollama → web/server.py の順に起動する
open http://127.0.0.1:8765            # 速度比較: Gemini と Nimble で同じ相談を同時に判定する
open http://127.0.0.1:8765/future     # 将来像のコンセプト(実際に動くのは STEP1 の判定だけ。STEP2 以降は画面内のモック)
```

- サーバーは `127.0.0.1` だけで待ち受けます。インターネットに公開する前提では作っていません。
- 録画用のスクリプト(`scripts/record-*.js`)では、`PLAYWRIGHT_CORE` と `FFMPEG` の環境変数で、playwright-core と ffmpeg のパスを指定します。

## ディレクトリ構成

```
eval/          検証のスクリプト、テストセット、検索候補、結果(results/)
web/           デモの Web アプリ(server.py は標準ライブラリだけで動く)
scripts/       Ollama の起動前チェック、デモの起動、録画
data/          手続一覧(UTF-8)と、手続の説明
docs/log/      検証ログ
docs/note/     解説記事の原稿
比較結果.md     結果のまとめ(自動生成。HTML 版もある)
CLAUDE.md      詳しい再現手順と、各 API の仕様の違い
```

## ライセンス

- コード:[MIT License](LICENSE)
- 練馬区「手続情報一覧」:[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.ja)。出典:練馬区。`data/tetuzuki.utf8.csv` は文字コードを変換したものです。
- 手続の説明(`data/descriptions.example.json` と、自分で作る `data/descriptions.json`):練馬区の公式サイトの各ページを LLM で要約したものです。見本は 2026-12-07 時点の内容で、最新とは限りません。手続の正確な内容は、必ず区の公式サイトで確認してください。
