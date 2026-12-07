"""ローカル(Ollama)で、候補の判定を「1件ずつ」と「まとめて1回」で比べる(複数手続の抽出、testset_multi の5問)。

まとめて1回: 候補を番号付きで並べ、「01:Y」「02:N」… の形で全件に答えさせる。
各行の Y/N の位置の top_logprobs から P(yes) を作る(1件ずつの場合と同じ形)。
候補は multi_evtags_desc_local_<model>.json に保存された候補(説明あり・ライフイベントのタグで追加)をそのまま使う。

使い方: /usr/bin/python3 -I eval/run_local_batch.py [--model gemma4:12b-it-qat] [--skip-single]
事前に scripts/ollama-precheck.sh → ollama serve。サンドボックス外で実行。
"""
import argparse
import json
import math
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
from common import ROOT, load_procedures, build_noul_candidates_request, multi_metrics, option_text  # noqa: E402
from run_local import post, RESULTS_DIR  # noqa: E402
from run_local_multi import local_noul  # noqa: E402


def yn_prob(top):
    y = n = 0.0
    for t in top:
        tok = t["token"].strip().upper()
        if tok in ("Y", "YES", "Ｙ"):
            y += math.exp(t["logprob"])
        elif tok in ("N", "NO", "Ｎ"):
            n += math.exp(t["logprob"])
    return y / (y + n) if y + n > 0 else None


def local_batch(model, query, cands):
    """cands: 手続の dict のリスト。返り値: ({idx: P(yes)}, 情報)"""
    lines = [f"{n:02d}. {option_text(p)}" for n, p in enumerate(cands, 1)]
    prompt = (f"練馬区の窓口に寄せられた住民の相談:\n{query}\n\n"
              f"次の {len(cands)} 件の練馬区の手続それぞれについて、この相談者が行う必要があるかを判定してください。\n\n"
              + "\n".join(lines)
              + f"\n\n01 から {len(cands):02d} まで順に、1行に1件ずつ「番号:Y」(必要)または「番号:N」(不要)の形で答えてください。"
              "例: 01:Y\n番号と Y/N 以外は書かないでください。")
    t0 = time.time()
    r = post("/api/chat", {
        "model": model, "stream": False, "think": False, "logprobs": True, "top_logprobs": 20,
        "options": {"temperature": 0, "num_predict": len(cands) * 8 + 16, "num_ctx": 8192},
        "messages": [{"role": "user", "content": prompt}],
    })
    sec = time.time() - t0
    text, probs = "", {}
    for lp in r.get("logprobs") or []:
        tok = lp["token"]
        if tok.strip().upper() in ("Y", "N") and text.rstrip().endswith(":"):
            m = re.search(r"(\d+)\s*:\s*$", text.splitlines()[-1] if text.splitlines() else "")
            if m and 1 <= int(m.group(1)) <= len(cands):
                p = yn_prob(lp.get("top_logprobs", []))
                probs.setdefault(cands[int(m.group(1)) - 1]["idx"], p if p is not None else 0.5)
        text += tok
    info = {"sec": round(sec, 2), "prompt_tokens": r.get("prompt_eval_count"), "output_tokens": r.get("eval_count"),
            "prompt_sec": round((r.get("prompt_eval_duration") or 0) / 1e9, 2),
            "gen_sec": round((r.get("eval_duration") or 0) / 1e9, 2),
            "answered": len(probs), "n": len(cands), "raw": r.get("message", {}).get("content", "")}
    return probs, info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemma4:12b-it-qat")
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--skip-single", action="store_true", help="1件ずつの計測を省く")
    a = ap.parse_args()
    common.enable_desc()
    procs = load_procedures()
    tests = json.load(open(os.path.join(ROOT, "eval", "testset_multi.json"), encoding="utf-8"))["items"]
    base = json.load(open(os.path.join(RESULTS_DIR, f"multi_evtags_desc_local_{a.model.replace(':', '_')}.json"), encoding="utf-8"))["rows"]
    post("/api/chat", {"model": a.model, "stream": False, "think": False, "options": {"num_predict": 1},
                       "messages": [{"role": "user", "content": "hi"}]})  # モデルの読み込みを計測から外す

    out = {}
    for mode in (["batch"] if a.skip_single else ["single", "batch"]):
        rows = []
        for t, b in zip(tests, base):
            cands = [procs[i] for i in b["candidates"]]
            t0 = time.time()
            if mode == "single":
                req = build_noul_candidates_request(t["q"], cands)
                probs = {int(q[1:]): local_noul(a.model, req["state"], x["instructions"]) for q, x in req["questions"].items()}
                info = {}
            else:
                probs, info = local_batch(a.model, t["q"], cands)
            sec = round(time.time() - t0, 2)
            sel = [i for i, p in sorted(probs.items(), key=lambda kv: -kv[1]) if p >= a.threshold]
            rows.append({"q": t["q"], "required": t["required"], "acceptable": t["acceptable"], "candidates": b["candidates"],
                         "selected": sel, "probs": probs, "judge_sec": sec, **({"batch": info} if info else {})})
            extra = f" 入力 {info['prompt_tokens']} tok {info['prompt_sec']}s / 出力 {info['output_tokens']} tok {info['gen_sec']}s / 回答 {info['answered']}/{info['n']}" if info else ""
            print(f"[{mode}] {sec:>5.1f}s 候補 {len(cands)} 件 {t['q'][:24]}{extra}", flush=True)
            for i in t["required"]:
                if i not in sel:
                    print(f"     漏れ {probs.get(i, float('nan')):.2f} {procs[i]['title'][:30]}")
        m = multi_metrics(rows)
        m["判定の時間(平均・秒)"] = round(sum(r["judge_sec"] for r in rows) / len(rows), 1)
        if mode == "batch":
            m["答えが欠けた候補の数"] = sum(r["batch"]["n"] - r["batch"]["answered"] for r in rows)
        print(f"[{mode}] " + json.dumps(m, ensure_ascii=False), flush=True)
        out[mode] = {"metrics": m, "rows": rows}
    json.dump({"model": a.model, **out}, open(os.path.join(RESULTS_DIR, f"batch_vs_single_local_{a.model.replace(':', '_')}.json"), "w"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
