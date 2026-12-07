"""テストセットの各相談に対する検索候補(上位K件)を保存する。クラウド検証でOllamaを不要にするため。
使い方(Ollama 起動中・サンドボックス外で):
  /usr/bin/python3 -I eval/make_candidates.py --k 20                                    # testset.json → candidates_k20.json
  /usr/bin/python3 -I eval/make_candidates.py --k 30 --testset testset_multi.json --out candidates_multi_k30.json
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, load_procedures  # noqa: E402
from run_local import doc_embeddings, retrieve, EMBED_MODEL  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--k", type=int, default=20)
ap.add_argument("--testset", default="testset.json")
ap.add_argument("--out", default=None)
a = ap.parse_args()
procs = load_procedures()
tests = json.load(open(os.path.join(ROOT, "eval", a.testset), encoding="utf-8"))["items"]
demb = doc_embeddings(procs)
out = [{"q": t["q"], "candidates": [p["idx"] for p in retrieve(procs, demb, t["q"], a.k)]} for t in tests]
path = os.path.join(ROOT, "eval", a.out or f"candidates_k{a.k}.json")
json.dump({"embed_model": EMBED_MODEL, "k": a.k, "testset": a.testset, "items": out}, open(path, "w"), ensure_ascii=False, indent=1)
print("saved", path)
for t, o in zip(tests, out):
    if "required" in t:
        miss = [i for i in t["required"] if i not in o["candidates"]]
        print(f"  必須 {len(t['required']) - len(miss)}/{len(t['required'])} が候補内  {t['q'][:24]}" + (f"  欠落: {[procs[i]['title'][:16] for i in miss]}" if miss else ""))
