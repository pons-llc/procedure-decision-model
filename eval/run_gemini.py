"""Gemini Decisions API(gemini-decision-1)での手続選択の検証。

方式:
  multi_all: multi と同じ5問だが検索で絞らず全367手続を noul で問う(1リクエスト約3〜4万トークン。無料枠は約1分に1回)
  multi_tags: multi に加えて、先に相談のタグ(9種)を noul で判定し、そのタグが付いた手続を候補に足す(1問2リクエスト)
  multi    : (既定)ライフイベント5問(testset_multi.json)。検索候補30件それぞれを noul で問い、P(yes)>=しきい値を全部出す
  choice   : 検索候補20件 + none から choice で1つ選ぶ(ローカルLLMと同じ条件)。--limit 問だけ
  noul_all : 検索なし。全367手続を noul にして1リクエストで評価する。トークンが多いので --limit 問だけ

使い方(環境変数 GEMINI_API_KEY を読む。キーは表示しない):
  /usr/bin/python3 -I eval/run_gemini.py                       # multi(5リクエスト)
  /usr/bin/python3 -I eval/run_gemini.py --mode multi_all      # 検索なしで全手続(5リクエスト、約5分)
  /usr/bin/python3 -I eval/run_gemini.py --mode choice --limit 5
  /usr/bin/python3 -I eval/run_gemini.py --dry-run    # API を呼ばずにリクエストの形と大きさだけ確認
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
from common import (ROOT, NONE_ID, load_procedures, load_testset, build_choice_request, option_text, is_correct,
                    build_noul_candidates_request, multi_metrics, build_tag_request, tag_from_qid,
                    expand_candidates, load_proc_tags)  # noqa: E402

URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
MODEL = "gemini-decision-1"
RESULTS_DIR = os.path.join(ROOT, "eval", "results")
NOUL_NONE_THRESHOLD = 0.5  # noul_all で最大値がこれ未満なら「該当なし」とみなす


def load_key():
    if os.environ.get("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"]
    # 互換のための読み込み。キーを平文のファイルに置く構成は推奨しない(README の「API キーの扱い」)
    path = os.path.join(ROOT, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line.startswith("export "):
                line = line[7:]
            if line.startswith("GEMINI_API_KEY="):
                print("注意: .env から GEMINI_API_KEY を読みました。環境変数での指定を推奨します(README 参照)",
                      file=sys.stderr)
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    sys.exit("GEMINI_API_KEY が設定されていません。環境変数で指定してください(README の「API キーの扱い」)")


def call(key, body):
    data = json.dumps(body).encode()
    for attempt in range(6):
        req = urllib.request.Request(URL, data, {"Content-Type": "application/json", "x-goog-api-key": key})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r), time.time() - t0
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:500]
            if e.code in (429, 500, 503) and attempt < 5:
                wait = 65 if e.code == 429 else 10
                print(f"    HTTP {e.code}: {wait}秒待って再試行 ({msg[:120]})", flush=True)
                time.sleep(wait)
                continue
            raise SystemExit(f"HTTP {e.code}: {msg}")


def to_body(req):
    return {"model": MODEL, "input": req["state"], "questions": req["questions"]}


def build_noul_all(query, procs):
    return {
        "state": f"練馬区の窓口に寄せられた住民の相談:\n{query}",
        "questions": {p["id"]: {"type": "noul",
                                "instructions": f"この相談に対して、住民が行うべき練馬区の手続は「{option_text(p)}」である。"}
                      for p in procs},
    }


def metrics(rows):
    n = len(rows)
    hi = [r for r in rows if r["confidence"] >= 0.9]
    ok = [r for r in rows if r["correct"]]
    ng = [r for r in rows if not r["correct"]]
    return {
        "top1": len(ok) / n,
        "top3": sum(r["correct_top3"] for r in rows) / n,
        "out_of_scope_correct": f"{sum(r['correct'] for r in rows if not r['gold'])}/{sum(1 for r in rows if not r['gold'])}",
        "mean_conf_correct": sum(r["confidence"] for r in ok) / max(1, len(ok)),
        "mean_conf_wrong": sum(r["confidence"] for r in ng) / max(1, len(ng)),
        "conf>=0.9_coverage": len(hi) / n,
        "conf>=0.9_accuracy": (sum(r["correct"] for r in hi) / len(hi)) if hi else None,
        "median_latency_s": sorted(r["latency_s"] for r in rows)[n // 2],
        "total_input_tokens": sum(r["input_tokens"] or 0 for r in rows),
    }


def run_choice(key, procs, tests, cands, dry):
    rows = []
    for t, c in zip(tests, cands):
        req = build_choice_request(t["q"], [procs[i] for i in c["candidates"]])
        if dry:
            print(f"  [dry] choice 選択肢 {len(req['questions']['procedure']['criteria'])} 件, 本文 {len(json.dumps(to_body(req), ensure_ascii=False))} 文字")
            return None
        res, lat = call(key, to_body(req))
        a = res["answers"]["procedure"]
        probs = sorted(a["probabilities"].items(), key=lambda kv: -kv[1])
        row = {"q": t["q"], "gold": t["gold"], "choice": a["choice"], "confidence": a["confidence"],
               "probabilities": dict(probs[:5]), "correct": is_correct(a["choice"], t["gold"]),
               "correct_top3": any(is_correct(k, t["gold"]) for k, _ in probs[:3]),
               "latency_s": round(lat, 2), "input_tokens": res.get("usage", {}).get("total_input_tokens")}
        rows.append(row)
        title = procs[int(a["choice"][1:])]["title"] if a["choice"] != NONE_ID else "該当なし"
        print(f"  choice   {'○' if row['correct'] else '×'} conf={row['confidence']:.2f} {lat:4.1f}s {t['q'][:22]} → {title[:24]}", flush=True)
    return rows


def run_noul_all(key, procs, tests, dry):
    rows = []
    for t in tests:
        req = build_noul_all(t["q"], procs)
        if dry:
            print(f"  [dry] noul_all 質問 {len(req['questions'])} 件, 本文 {len(json.dumps(to_body(req), ensure_ascii=False))} 文字")
            return None
        res, lat = call(key, to_body(req))
        scores = sorted(((qid, a["noul"]) for qid, a in res["answers"].items()), key=lambda kv: -kv[1])
        best, p = scores[0]
        choice = best if p >= NOUL_NONE_THRESHOLD else NONE_ID
        top3 = [k for k, _ in scores[:3]] if choice != NONE_ID else [NONE_ID]
        row = {"q": t["q"], "gold": t["gold"], "choice": choice, "confidence": p if choice != NONE_ID else 1 - p,
               "top5": scores[:5], "n_yes": sum(1 for _, s in scores if s >= 0.5),
               "correct": is_correct(choice, t["gold"]),
               "correct_top3": any(is_correct(k, t["gold"]) for k in top3),
               "latency_s": round(lat, 2), "input_tokens": res.get("usage", {}).get("total_input_tokens")}
        rows.append(row)
        title = procs[int(choice[1:])]["title"] if choice != NONE_ID else "該当なし"
        print(f"  noul_all {'○' if row['correct'] else '×'} max={p:.2f} yes={row['n_yes']:>3} {lat:4.1f}s {t['q'][:22]} → {title[:24]}", flush=True)
    return rows


def run_multi(key, procs, threshold, dry, use_all=False, use_tags=False, event_only=False):
    tests = json.load(open(os.path.join(ROOT, "eval", "testset_multi.json"), encoding="utf-8"))["items"]
    cands = json.load(open(os.path.join(ROOT, "eval", "candidates_multi_k30.json"), encoding="utf-8"))["items"]
    proc_tags = load_proc_tags()
    rows = []
    for t, c in zip(tests, cands):
        tag_probs, cand_idx, tag_lat, tag_tok = {}, c["candidates"], 0.0, 0
        if use_tags:
            treq = build_tag_request(t["q"])
            if dry:
                print(f"  [dry] tags 質問 {len(treq['questions'])} 件, 本文 {len(json.dumps(to_body(treq), ensure_ascii=False))} 文字")
                fake = {"children": 1.0} if "子ども" in t["q"] else {}
                cand_idx = expand_candidates(c["candidates"], list(fake), proc_tags)
            else:
                tres, tag_lat = call(key, to_body(treq))
                tag_probs = {tag_from_qid(qid): a["noul"] for qid, a in tres["answers"].items()}
                tag_tok = tres.get("usage", {}).get("total_input_tokens") or 0
                use = [k for k, v in tag_probs.items() if v >= 0.5 and (not event_only or k in common.EVENT_TAGS)]
                cand_idx = expand_candidates(c["candidates"], use, proc_tags)
        req = build_noul_candidates_request(t["q"], procs if use_all else [procs[i] for i in cand_idx])
        if dry:
            print(f"  [dry] {'multi_all' if use_all else 'multi'} 質問 {len(req['questions'])} 件, 本文 {len(json.dumps(to_body(req), ensure_ascii=False))} 文字 ({t['q'][:16]})")
            if use_tags:
                continue
            return None
        res, lat = call(key, to_body(req))
        lat += tag_lat
        probs = {int(qid[1:]): a["noul"] for qid, a in res["answers"].items()}
        sel = [i for i, p in sorted(probs.items(), key=lambda kv: -kv[1]) if p >= threshold]
        rows.append({"q": t["q"], "required": t["required"], "acceptable": t["acceptable"], "selected": sel, "probs": probs,
                     "latency_s": round(lat, 2), "input_tokens": (res.get("usage", {}).get("total_input_tokens") or 0) + tag_tok,
                     "tag_probs": tag_probs, "candidates": cand_idx})
        tags_txt = " ".join(f"{k}={v:.2f}" for k, v in sorted(tag_probs.items(), key=lambda kv: -kv[1]) if v >= 0.2)
        print(f"■ {t['q'][:30]}  ({lat:.1f}s, 入力 {rows[-1]['input_tokens']} tok, 候補 {len(req['questions'])} 件) {tags_txt}", flush=True)
        for i in sel:
            mark = "必須" if i in t["required"] else ("可" if i in t["acceptable"] else "×")
            print(f"   {mark:<2} {probs[i]:.2f} {procs[i]['title'][:30]}")
        for i in t["required"]:
            if i not in sel:
                print(f"   漏れ {probs.get(i, float('nan')):.2f} {procs[i]['title'][:30]}")
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["multi", "multi_tags", "multi_all", "choice", "noul_all"], default="multi")
    ap.add_argument("--limit", type=int, default=5, help="choice / noul_all で使う問題数")
    ap.add_argument("--threshold", type=float, default=0.5, help="multi で出力する P(yes) の下限")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--event-tags", action="store_true", help="multi_tags で候補を足すタグをライフイベントに限る")
    ap.add_argument("--desc", action="store_true", help="手続の説明に詳細ページの要約を足す")
    a = ap.parse_args()
    if a.desc:
        common.enable_desc()
    sfx = ("_ev" if a.event_tags else "") + ("_desc" if a.desc else "")
    key = None if a.dry_run else load_key()
    procs, tests = load_procedures(), load_testset()
    os.makedirs(RESULTS_DIR, exist_ok=True)
    if a.mode in ("multi", "multi_tags", "multi_all"):
        rows = run_multi(key, procs, a.threshold, a.dry_run, use_all=(a.mode == "multi_all"), use_tags=(a.mode == "multi_tags"), event_only=a.event_tags)
        if rows:
            m = multi_metrics(rows)
            m["候補数(平均)"] = round(sum(len(r["candidates"]) if a.mode != "multi_all" else len(procs) for r in rows) / len(rows), 1)
            print(f"[gemini {a.mode}] " + json.dumps(m, ensure_ascii=False))
            json.dump({"metrics": m, "threshold": a.threshold, "rows": rows},
                      open(os.path.join(RESULTS_DIR, f"{a.mode}{sfx}_gemini.json"), "w"), ensure_ascii=False, indent=1)
            print(f"結果: eval/results/{a.mode}{sfx}_gemini.json")
        return
    cands = json.load(open(os.path.join(ROOT, "eval", "candidates_k20.json"), encoding="utf-8"))["items"]
    assert [c["q"] for c in cands] == [t["q"] for t in tests], "candidates_k20.json がテストセットと合わない。make_candidates.py を再実行"
    os.makedirs(RESULTS_DIR, exist_ok=True)
    summary = {"model": MODEL, "noul_none_threshold": NOUL_NONE_THRESHOLD, "modes": {}}
    tests, cands = tests[:a.limit], cands[:a.limit]
    for mode in [a.mode]:
        rows = run_choice(key, procs, tests, cands, a.dry_run) if mode == "choice" else run_noul_all(key, procs, tests, a.dry_run)
        if rows is None:
            continue
        json.dump(rows, open(os.path.join(RESULTS_DIR, f"gemini_{mode}{sfx}.json"), "w"), ensure_ascii=False, indent=1)
        summary["modes"][mode] = metrics(rows)
        print(f"[gemini {mode}] " + json.dumps(summary["modes"][mode], ensure_ascii=False), flush=True)
    if not a.dry_run:
        json.dump(summary, open(os.path.join(RESULTS_DIR, f"summary_gemini_{a.mode}{sfx}.json"), "w"), ensure_ascii=False, indent=1)
        print(f"結果: eval/results/summary_gemini_{a.mode}{sfx}.json")


if __name__ == "__main__":
    main()
