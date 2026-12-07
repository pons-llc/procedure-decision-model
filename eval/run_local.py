"""ローカル(Ollama)での2段階検証: embeddinggemma で候補を絞り、生成型LLMの choice をトークン確率で System One 形式に変換する。

使い方: /usr/bin/python3 -I eval/run_local.py [--k 20] [--models gemma4:12b-it-qat,qwen3.5:9b,gemma4:e4b]
事前に scripts/ollama-precheck.sh → ollama serve。サンドボックス外で実行すること(localhost 接続のため)。
"""
import argparse
import json
import math
import os
import string
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common
from common import ROOT, NONE_ID, load_procedures, load_testset, build_choice_request, is_correct  # noqa: E402

OLLAMA = "http://localhost:11434"
EMBED_MODEL = "embeddinggemma"
CACHE = os.path.join(ROOT, "eval", "cache_doc_embeddings.json")
RESULTS_DIR = os.path.join(ROOT, "eval", "results")
LABELS = list(string.ascii_uppercase[:23])  # A..W(候補は最大23件)
NONE_LABEL = "Z"


def post(path, body, timeout=600):
    req = urllib.request.Request(OLLAMA + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def embed(texts):
    out = []
    for i in range(0, len(texts), 32):
        out += post("/api/embed", {"model": EMBED_MODEL, "input": texts[i:i + 32]})["embeddings"]
    return out


def doc_text(p):
    # 元アプリ(procedure_ai_search)と同様に、名称・担当課・用途・留意事項・ユースケース文を連結する
    body = " ".join(x for x in [p["title"], p["dept"], p["purpose"], p["notes"], *p["usecases"]] if x)
    return f"title: {p['title']} | text: {body}"


def doc_embeddings(procs):
    if os.path.exists(CACHE):
        c = json.load(open(CACHE))
        if c.get("n") == len(procs) and c.get("model") == EMBED_MODEL:
            return c["emb"]
    emb = embed([doc_text(p) for p in procs])
    json.dump({"n": len(procs), "model": EMBED_MODEL, "emb": emb}, open(CACHE, "w"))
    return emb


def cos(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def retrieve(procs, demb, query, k):
    q = embed([f"task: search result | query: {query}"])[0]
    scored = sorted(range(len(procs)), key=lambda i: -cos(q, demb[i]))
    return [procs[i] for i in scored[:k]]


def local_choice(model, req):
    """共通形式の choice 質問を、記号1文字で答えさせるプロンプトに変換し、
    最初のトークンの top_logprobs から選択肢ごとの確率を作る(System One の choice 出力形に揃える)。"""
    q = req["questions"]["procedure"]
    ids = list(q["criteria"].keys())
    cand_ids = [i for i in ids if i != NONE_ID]
    lab2id = {LABELS[n]: cid for n, cid in enumerate(cand_ids)}
    lab2id[NONE_LABEL] = NONE_ID
    lines = [f"{lab}: {q['criteria'][cid]}" for lab, cid in lab2id.items()]
    prompt = (f"{req['state']}\n\n{q['instructions']}\n選択肢:\n" + "\n".join(lines)
              + f"\n\n選択肢の記号(アルファベット1文字)だけを答えてください。")
    t0 = time.time()
    r = post("/api/chat", {
        "model": model, "stream": False, "think": False, "logprobs": True, "top_logprobs": 20,
        "options": {"temperature": 0, "num_predict": 1, "num_ctx": 8192},
        "messages": [{"role": "user", "content": prompt}],
    })
    latency = time.time() - t0
    top = (r.get("logprobs") or [{}])[0].get("top_logprobs", [])
    probs = {}
    for t in top:
        lab = t["token"].strip().upper()
        if lab in lab2id:
            probs[lab2id[lab]] = probs.get(lab2id[lab], 0) + math.exp(t["logprob"])
    s = sum(probs.values())
    if s == 0:  # 記号以外が出た場合は none 扱い
        probs, s = {NONE_ID: 1.0}, 1.0
    probs = {k: v / s for k, v in sorted(probs.items(), key=lambda kv: -kv[1])}
    choice = next(iter(probs))
    return {"type": "choice", "choice": choice, "probabilities": probs, "confidence": probs[choice],
            "_latency_s": round(latency, 2), "_prompt_tokens": r.get("prompt_eval_count"),
            "_label_mass": round(s, 4)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=20)
    ap.add_argument("--models", default="gemma4:12b-it-qat,qwen3.5:9b,gemma4:e4b")
    ap.add_argument("--desc", action="store_true", help="手続の説明に詳細ページの要約を足す")
    a = ap.parse_args()
    if a.desc:
        common.enable_desc()
    sfx = "_desc" if a.desc else ""
    assert a.k <= len(LABELS)
    procs, tests = load_procedures(), load_testset()
    demb = doc_embeddings(procs)
    os.makedirs(RESULTS_DIR, exist_ok=True)

    # 第1段: 検索の再現率(正解が上位K件に入るか。該当なしの問題は除く)
    cands, ranks = [], []
    for t in tests:
        top = retrieve(procs, demb, t["q"], 40)
        cands.append(top[:a.k])
        if t["gold"]:
            r = next((n + 1 for n, p in enumerate(top) if p["idx"] in t["gold"]), None)
            ranks.append(r)
    n_in = len(ranks)
    print(f"[検索 {EMBED_MODEL}] 正解あり {n_in} 問")
    for k in (1, 3, 5, 10, 20, 40):
        print(f"  recall@{k:<2} = {sum(1 for r in ranks if r and r <= k) / n_in:.2f}")

    summary = {"k": a.k, "embed_model": EMBED_MODEL,
               "recall": {k: sum(1 for r in ranks if r and r <= k) / n_in for k in (1, 3, 5, 10, 20, 40)},
               "models": {}}
    # 第2段: 各ローカルモデルで choice
    for model in a.models.split(","):
        rows = []
        for t, c in zip(tests, cands):
            ans = local_choice(model, build_choice_request(t["q"], c))
            top3 = list(ans["probabilities"])[:3]
            rows.append({"q": t["q"], "gold": t["gold"], "in_candidates": (not t["gold"]) or any(p["idx"] in t["gold"] for p in c),
                         "answer": ans, "correct": is_correct(ans["choice"], t["gold"]),
                         "correct_top3": any(is_correct(x, t["gold"]) for x in top3),
                         "choice_title": next((p["title"] for p in c if p["id"] == ans["choice"]), "該当なし")})
            print(f"  {model:<18} {'○' if rows[-1]['correct'] else '×'} conf={ans['confidence']:.2f} "
                  f"{ans['_latency_s']:>5.1f}s {t['q'][:22]} → {rows[-1]['choice_title'][:24]}")
        n = len(rows)
        acc = sum(r["correct"] for r in rows) / n
        inc = [r for r in rows if r["in_candidates"]]
        hi = [r for r in rows if r["answer"]["confidence"] >= 0.9]
        m = {
            "top1": acc,
            "top3": sum(r["correct_top3"] for r in rows) / n,
            "top1_when_gold_in_candidates": sum(r["correct"] for r in inc) / len(inc),
            "out_of_scope_correct": f"{sum(r['correct'] for r in rows if not r['gold'])}/{sum(1 for r in rows if not r['gold'])}",
            "mean_conf_correct": sum(r["answer"]["confidence"] for r in rows if r["correct"]) / max(1, sum(r["correct"] for r in rows)),
            "mean_conf_wrong": sum(r["answer"]["confidence"] for r in rows if not r["correct"]) / max(1, sum(not r["correct"] for r in rows)),
            "conf>=0.9_coverage": len(hi) / n,
            "conf>=0.9_accuracy": (sum(r["correct"] for r in hi) / len(hi)) if hi else None,
            "median_latency_s": sorted(r["answer"]["_latency_s"] for r in rows)[n // 2],
        }
        summary["models"][model] = m
        print(f"[{model}] " + json.dumps(m, ensure_ascii=False))
        json.dump(rows, open(os.path.join(RESULTS_DIR, f"local_{model.replace(':', '_')}_k{a.k}{sfx}.json"), "w"),
                  ensure_ascii=False, indent=1)
    json.dump(summary, open(os.path.join(RESULTS_DIR, f"summary_local_k{a.k}{sfx}.json"), "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
