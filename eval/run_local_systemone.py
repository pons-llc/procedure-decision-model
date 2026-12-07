"""ローカルの判定特化モデル(Ollama の /v1/systemone、例: nimble)で複数手続の抽出を検証する(testset_multi の5問)。

共通形式の state / questions(noul)をそのまま送る。候補は multi_evtags_desc_local_gemma4_12b-it-qat.json と同じもの
(説明あり・ライフイベントのタグで追加)を使い、判定の段階だけを比べる(run_local_batch.py と同じ条件)。

使い方: /usr/bin/python3 -I eval/run_local_systemone.py [--model nimble:9b-q4_K_M]
事前に scripts/ollama-precheck.sh → ollama serve。サンドボックス外で実行。
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
from common import ROOT, load_procedures, build_noul_candidates_request, multi_metrics  # noqa: E402
from run_local import post, RESULTS_DIR  # noqa: E402

BASE = "multi_evtags_desc_local_gemma4_12b-it-qat.json"


def systemone(model, req):
    t0 = time.time()
    r = post("/v1/systemone", {"model": model, "state": req["state"], "questions": req["questions"]})
    return r, time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="nimble:9b-q4_K_M")
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--chunk", type=int, default=12, help="1リクエストに入れる質問の数(nimble は状態+全質問を 8,192 トークンに収める必要がある)")
    a = ap.parse_args()
    common.enable_desc()
    procs = load_procedures()
    tests = json.load(open(os.path.join(ROOT, "eval", "testset_multi.json"), encoding="utf-8"))["items"]
    base = json.load(open(os.path.join(RESULTS_DIR, BASE), encoding="utf-8"))["rows"]
    # モデルの読み込みを計測から外す
    systemone(a.model, {"state": "test", "questions": {"q": {"type": "noul", "instructions": "これはテストである。"}}})

    rows = []
    for t, b in zip(tests, base):
        req = build_noul_candidates_request(t["q"], [procs[i] for i in b["candidates"]])
        items = list(req["questions"].items())
        probs, sec, usage = {}, 0.0, {"input_tokens": 0}
        for k in range(0, len(items), a.chunk):
            r, s1 = systemone(a.model, {"state": req["state"], "questions": dict(items[k:k + a.chunk])})
            probs.update({int(q[1:]): ans["noul"] for q, ans in r["answers"].items()})
            sec += s1
            usage["input_tokens"] += r.get("usage", {}).get("input_tokens") or 0
        r = {"usage": usage}
        sel = [i for i, p in sorted(probs.items(), key=lambda kv: -kv[1]) if p >= a.threshold]
        rows.append({"q": t["q"], "required": t["required"], "acceptable": t["acceptable"], "candidates": b["candidates"],
                     "selected": sel, "probs": probs, "judge_sec": round(sec, 2), "usage": usage, "chunk": a.chunk})
        print(f"{sec:>6.1f}s 候補 {len(b['candidates'])} 件 入力 {r.get('usage', {}).get('input_tokens')} tok {t['q'][:24]}", flush=True)
        for i in sel:
            mark = "必須" if i in t["required"] else ("可" if i in t["acceptable"] else "×")
            print(f"     {mark:<2} {probs[i]:.2f} {procs[i]['title'][:30]}")
        for i in t["required"]:
            if i not in sel:
                print(f"     漏れ {probs.get(i, float('nan')):.2f} {procs[i]['title'][:30]}")
    m = multi_metrics(rows)
    m["判定の時間(平均・秒)"] = round(sum(r["judge_sec"] for r in rows) / len(rows), 1)
    ps = [p for r in rows for p in r["probs"].values()]
    m["中間の確率(0.1〜0.9)の割合"] = round(sum(1 for p in ps if 0.1 < p < 0.9) / len(ps), 3)
    print(json.dumps(m, ensure_ascii=False))
    json.dump({"model": a.model, "metrics": m, "rows": rows},
              open(os.path.join(RESULTS_DIR, f"systemone_local_{a.model.replace(':', '_')}_c{a.chunk}.json"), "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
