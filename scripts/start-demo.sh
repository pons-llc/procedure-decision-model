#!/bin/zsh
# 速度比較デモの起動: Ollama の起動前チェック → Ollama 起動 → web/server.py。Ctrl+C でサーバーと(自分で起動した)Ollama を止める。
cd "$(dirname "$0")/.."
scripts/ollama-precheck.sh 9
rc=$?
if [ $rc -eq 1 ]; then
  echo "メモリが足りないため起動しません。上のアプリのうち不要なものを終了してから、もう一度実行してください。"
  exit 1
fi
if [ $rc -eq 0 ]; then
  ollama serve >/dev/null 2>&1 &
  OLLAMA_PID=$!
  trap 'kill $OLLAMA_PID 2>/dev/null; echo "Ollama を停止しました"' EXIT
  until curl -s http://localhost:11434/api/version >/dev/null; do sleep 0.5; done
fi
/usr/bin/python3 -I web/server.py "$@"
