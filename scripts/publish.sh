#!/bin/sh
# 公開リポジトリ(origin の main)を、手元の main の最新の状態に更新する。
#
# 手元の main には公開しない過去の履歴(動画など)が残っているので、main をそのまま push しない。
# 公開用の public ブランチに、main のコミット済みの状態を「1コミット」として積み、public だけを push する。
# 作業中のブランチやファイルは切り替えない。コミットしていない変更は公開されない。
#
# 使い方:
#   scripts/publish.sh "更新の内容"          # 確認してから push する
#   scripts/publish.sh --dry-run "更新の内容" # 確認だけして、コミットも push もしない
#
# 公開用のコミットの作者(初回だけ設定。リポジトリのローカル設定に保存される):
#   git config publish.authorName  "<名前>"
#   git config publish.authorEmail "<GitHub の noreply アドレス>"
set -eu

DRY=0
if [ "${1:-}" = "--dry-run" ]; then DRY=1; shift; fi
MSG="${1:-}"
[ -n "$MSG" ] || { echo "使い方: scripts/publish.sh [--dry-run] \"更新の内容\"" >&2; exit 1; }

SRC=main          # 公開する内容のブランチ
PUB=public        # 公開用の履歴のブランチ
REMOTE=origin
REMOTE_BRANCH=main

cd "$(git rev-parse --show-toplevel)"

NAME=$(git config publish.authorName || true)
EMAIL=$(git config publish.authorEmail || true)
[ -n "$NAME" ] && [ -n "$EMAIL" ] || {
  echo "公開用のコミットの作者が未設定です。git config publish.authorName / publish.authorEmail を設定してください" >&2; exit 1; }

git rev-parse -q --verify "refs/heads/$PUB" >/dev/null || { echo "$PUB ブランチがありません" >&2; exit 1; }

if [ -n "$(git status --porcelain)" ]; then
  echo "注意: コミットしていない変更があります。公開されるのは $SRC のコミット済みの状態だけです。"
fi

# 1. 公開してはいけないファイルが入っていないか
BAD=$(git ls-tree -r --name-only "$SRC" | grep -E \
  '(^|/)\.env($|\.)|\.pem$|\.key$|^docs/demo/|^data/descriptions\.json$|^data/pages/|^data/desc_work/|^data/procedure_ai_search/|\.(mp4|webm|mov|mjpeg)$|cache_doc_embeddings\.json$' || true)
if [ -n "$BAD" ]; then
  echo "中止: 公開しないファイルが $SRC に含まれています:" >&2; echo "$BAD" >&2; exit 1
fi

# 2. API キーらしき文字列が入っていないか(Google の API キー、GitHub・Cloudflare などのトークン)
if git grep -I -n -E 'AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[0-9A-Za-z]{30,}|sk-[0-9A-Za-z_-]{30,}|(GEMINI_API_KEY|CLOUDFLARE_AUTH_TOKEN|TYPESAFE_API_KEY)=[^ .$"]{8,}' "$SRC" -- . >/dev/null 2>&1; then
  echo "中止: キーらしき文字列があります(内容は表示しません)。次で場所を確認してください:" >&2
  echo "  git grep -l -E 'AIza|gh[pousr]_|sk-' $SRC" >&2
  exit 1
fi

# 3. 前回の公開との差分
TREE=$(git rev-parse "$SRC^{tree}")
if [ "$TREE" = "$(git rev-parse "$PUB^{tree}")" ]; then
  echo "前回の公開から変更はありません。"; exit 0
fi
echo "前回の公開($PUB)からの変更:"
git diff --stat "$PUB" "$SRC"

if [ "$DRY" = 1 ]; then echo "(--dry-run なので、ここで終わります)"; exit 0; fi

printf "%s/%s に公開します。よろしいですか? [y/N] " "$REMOTE" "$REMOTE_BRANCH"
read -r ans
[ "$ans" = "y" ] || [ "$ans" = "Y" ] || { echo "中止しました"; exit 1; }

# 4. public に1コミット積んで push する(作業ツリーには触れない)
NEW=$(GIT_AUTHOR_NAME="$NAME" GIT_AUTHOR_EMAIL="$EMAIL" GIT_COMMITTER_NAME="$NAME" GIT_COMMITTER_EMAIL="$EMAIL" \
  git commit-tree "$TREE" -p "$PUB" -m "$MSG")
git update-ref "refs/heads/$PUB" "$NEW" "$(git rev-parse "$PUB")"
git push "$REMOTE" "$PUB:$REMOTE_BRANCH"
echo "公開しました: $(git log -1 --format='%h %s' "$PUB")"
