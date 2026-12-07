#!/bin/zsh
# Ollama 起動前のチェック: サーバの稼働状況とメモリの空きを調べる。
# 使い方: scripts/ollama-precheck.sh [必要GB(デフォルト9 = gemma4:12b-it-qat 想定)]
# 終了コード: 0=起動してよい / 1=メモリ不足(他アプリの終了をユーザーに促す) / 2=すでに稼働中
# 注意: localhost への接続とプロセス一覧の取得は、Claude Code のサンドボックス内では失敗する。

NEED_GB=${1:-9}

echo "== Ollama の稼働状況 =="
if curl -s -m 2 localhost:11434/api/version >/dev/null 2>&1; then
  echo "稼働中です。新たに起動する必要はありません。"
  ollama ps
  exit 2
fi
echo "停止しています。"

echo
echo "== メモリ =="
total_gb=$(( $(sysctl -n hw.memsize) / 1024 / 1024 / 1024 ))
free_pct=$(memory_pressure 2>/dev/null | awk -F': ' '/free percentage/{gsub("%","",$2);print $2}')
avail_gb=$(( total_gb * free_pct / 100 ))
echo "物理メモリ ${total_gb}GB / 空き ${free_pct}%(約 ${avail_gb}GB)/ 必要 約 ${NEED_GB}GB"

echo
echo "== メモリ使用量の多いアプリ(上位8件) =="
ps -Ao rss=,comm= | awk '{
  rss=$1; $1=""; sub(/^ /,"");
  name=$0
  if (match(name,/[^\/]+\.app\//)) name=substr(name,RSTART,RLENGTH-1); else sub(/.*\//,"",name)
  sum[name]+=rss
} END { for (n in sum) printf "%7.0f MB  %s\n", sum[n]/1024, n }' | sort -rn | head -8

echo
if (( avail_gb < NEED_GB )); then
  echo "判定: メモリ不足です。上のリストから不要なアプリを終了してから起動してください。"
  exit 1
fi
echo "判定: 起動して問題ありません(ollama serve)。"
exit 0
