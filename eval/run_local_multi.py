"""ローカル(Ollama)で複数手続の抽出を検証する。候補ごとに noul を1回ずつ問い、
最初のトークン Y/N の logprobs から P(yes) を作る(System One の noul 出力形に揃える)。

使い方: /usr/bin/python3 -I eval/run_local_multi.py [--model gemma4:12b-it-qat] [--threshold 0.5] [--tags]
  --tags: 相談のタグ(ライフイベント等)を noul で判定し、そのタグが付いた手続を検索候補に加える
事前に eval/make_candidates.py で candidates_multi_k30.json を作っておく。サンドボックス外で実行。
"""
import argparse
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
from common import (ROOT, load_procedures, build_noul_candidates_request, multi_metrics,
                    build_tag_request, tag_from_qid, expand_candidates, load_proc_tags)  # noqa: E402
from run_local import post, RESULTS_DIR  # noqa: E402


def local_noul(model, state, instructions):
    prompt = f"{state}\n\n次の文は正しいですか。\n「{instructions}」\n\n正しければ Y、正しくなければ N の1文字だけを答えてください。"
    r = post("/api/chat", {
        "model": model, "stream": False, "think": False, "logprobs": True, "top_logprobs": 20,
        "options": {"temperature": 0, "num_predict": 1, "num_ctx": 4096},
        "messages": [{"role": "user", "content": prompt}],
    })
    y = n = 0.0
    for t in (r.get("logprobs") or [{}])[0].get("top_logprobs", []):
        tok = t["token"].strip().upper()
        if tok in ("Y", "YES", "Ｙ"):
            y += math.exp(t["logprob"])
        elif tok in ("N", "NO", "Ｎ"):
            n += math.exp(t["logprob"])
    return y / (y + n) if y + n > 0 else 0.5


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemma4:12b-it-qat")
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--tags", action="store_true")
    ap.add_argument("--event-tags", action="store_true", help="候補を足すタグをライフイベント(出産・死亡・引っ越し・結婚・妊娠)に限る")
    ap.add_argument("--desc", action="store_true", help="手続の説明に詳細ページの要約を足す")
    a = ap.parse_args()
    if a.desc:
        common.enable_desc()
    proc_tags = load_proc_tags()
    procs = load_procedures()
    tests = json.load(open(os.path.join(ROOT, "eval", "testset_multi.json"), encoding="utf-8"))["items"]
    cands = json.load(open(os.path.join(ROOT, "eval", "candidates_multi_k30.json"), encoding="utf-8"))["items"]
    rows = []
    for t, c in zip(tests, cands):
        t0 = time.time()
        tag_probs, cand_idx = {}, c["candidates"]
        if a.tags:
            treq = build_tag_request(t["q"])
            tag_probs = {tag_from_qid(qid): local_noul(a.model, treq["state"], q["instructions"]) for qid, q in treq["questions"].items()}
            use = [k for k, v in tag_probs.items() if v >= 0.5 and (not a.event_tags or k in common.EVENT_TAGS)]
            cand_idx = expand_candidates(c["candidates"], use, proc_tags)
        req = build_noul_candidates_request(t["q"], [procs[i] for i in cand_idx])
        probs = {int(qid[1:]): local_noul(a.model, req["state"], q["instructions"]) for qid, q in req["questions"].items()}
        sel = [i for i, p in sorted(probs.items(), key=lambda kv: -kv[1]) if p >= a.threshold]
        rows.append({"q": t["q"], "required": t["required"], "acceptable": t["acceptable"],
                     "selected": sel, "probs": probs, "latency_s": round(time.time() - t0, 1),
                     "tag_probs": tag_probs, "candidates": cand_idx})
        tags_txt = " ".join(f"{k}={v:.2f}" for k, v in sorted(tag_probs.items(), key=lambda kv: -kv[1]) if v >= 0.2)
        print(f"■ {t['q'][:30]}  ({rows[-1]['latency_s']}s, 候補 {len(cand_idx)} 件) {tags_txt}")
        for i in sel:
            mark = "必須" if i in t["required"] else ("可" if i in t["acceptable"] else "×")
            print(f"   {mark:<2} {probs[i]:.2f} {procs[i]['title'][:30]}")
        for i in t["required"]:
            if i not in sel:
                print(f"   漏れ {probs.get(i, float('nan')):.2f} {procs[i]['title'][:30]}")
    m = multi_metrics(rows)
    m["候補数(平均)"] = round(sum(len(r["candidates"]) for r in rows) / len(rows), 1)
    print(f"[{a.model} multi{' +tags' if a.tags else ''}] " + json.dumps(m, ensure_ascii=False))
    os.makedirs(RESULTS_DIR, exist_ok=True)
    json.dump({"metrics": m, "rows": rows}, open(os.path.join(RESULTS_DIR, f"multi{'_evtags' if a.tags and a.event_tags else '_tags' if a.tags else ''}{'_desc' if a.desc else ''}_local_{a.model.replace(':', '_')}.json"), "w"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
