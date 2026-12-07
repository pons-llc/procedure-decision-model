"""手続案内の速度比較 Web アプリ(Gemini Decisions API と ローカルLLM)。

起動: scripts/start-demo.sh(Ollama の起動前チェック → Ollama 起動 → このサーバー。終了時に Ollama も止める)
直接: /usr/bin/python3 -I web/server.py [--port 8765]   ※ Ollama が起動していること
ブラウザ: http://127.0.0.1:8765(速度比較)/ http://127.0.0.1:8765/future(未来像のコンセプト。#auto で自動再生)

API(いずれも JSON / NDJSON):
  POST /api/retrieve {query}                       → 検索候補(共通の第1段)
  GET  /api/meta                                   → デモの相談の正解と、5問の検証での精度
  POST /api/run {engine: gemini|decision|local, model, query, candidates}
       decision: ローカルの判定特化モデル(Ollama /v1/systemone、nimble)/ local: 生成型LLM(gemma)の Y/N 確率
       → NDJSON で段階ごとのイベントを流す: stage / progress / result / error
"""
import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "eval"))

import common  # noqa: E402
from common import (EVENT_TAGS, build_noul_candidates_request, build_tag_request, expand_candidates,  # noqa: E402
                    load_proc_tags, load_procedures, tag_from_qid)
import run_gemini  # noqa: E402
from run_local import doc_embeddings, post, retrieve  # noqa: E402
from run_local_multi import local_noul  # noqa: E402

common.enable_desc()
PROCS = load_procedures()
PROC_TAGS = load_proc_tags()
DEMB = None
DEMB_LOCK = threading.Lock()
THRESHOLD = 0.5
K = 30
DECISION_MODEL = "nimble:9b-q4_K_M"
CHUNK = 12  # nimble は「状態+同じリクエストの全質問」を 8,192 トークンに収める必要がある
RESULTS = os.path.join(os.path.dirname(HERE), "eval", "results")
SAVED_CANDIDATES = {it["q"]: it["candidates"] for it in json.load(
    open(os.path.join(os.path.dirname(HERE), "eval", "candidates_multi_k30.json"), encoding="utf-8"))["items"]}
TAG_LABELS = {"children": "子ども", "single-parent": "ひとり親", "elderly": "高齢・介護", "disability": "障害",
              "marriage": "結婚", "pregnancy": "妊娠", "childbirth": "出産", "moving": "引っ越し", "death": "死亡"}


def card(i, p):
    d = common.DESC.get(PROCS[i]["id"], {})
    return {"id": PROCS[i]["id"], "title": PROCS[i]["title"], "dept": PROCS[i]["dept"], "purpose": PROCS[i]["purpose"],
            "p": round(p, 3), "scene": d.get("必要になる場面", ""), "target": d.get("対象者", ""),
            "deadline": d.get("期限", ""), "url": d.get("source_url", "")}


def finish(probs, tag_probs, n_cand):
    ranked = sorted(probs.items(), key=lambda kv: -kv[1])
    return {"type": "result",
            "selected": [card(i, p) for i, p in ranked if p >= THRESHOLD],
            "near": [card(i, p) for i, p in ranked if 0.2 <= p < THRESHOLD][:3],
            "tags": [{"tag": t, "label": TAG_LABELS.get(t, t), "p": round(v, 3), "used": v >= 0.5 and t in EVENT_TAGS}
                     for t, v in sorted(tag_probs.items(), key=lambda kv: -kv[1]) if v >= 0.2],
            "n_candidates": n_cand}


def run_gemini_pipeline(query, cand, emit):
    key = run_gemini.load_key()
    t0 = time.time()
    emit({"type": "stage", "stage": "tags", "status": "start"})
    tres, _ = run_gemini.call(key, run_gemini.to_body(build_tag_request(query)))
    tag_probs = {tag_from_qid(q): a["noul"] for q, a in tres["answers"].items()}
    t1 = time.time()
    emit({"type": "stage", "stage": "tags", "status": "done", "sec": round(t1 - t0, 3)})
    idx = expand_candidates(cand, [t for t, v in tag_probs.items() if v >= 0.5 and t in EVENT_TAGS], PROC_TAGS)
    emit({"type": "stage", "stage": "judge", "status": "start", "total": len(idx)})
    res, _ = run_gemini.call(key, run_gemini.to_body(build_noul_candidates_request(query, [PROCS[i] for i in idx])))
    probs = {int(q[1:]): a["noul"] for q, a in res["answers"].items()}
    t2 = time.time()
    emit({"type": "stage", "stage": "judge", "status": "done", "sec": round(t2 - t1, 3)})
    out = finish(probs, tag_probs, len(idx))
    out["tokens"] = (tres.get("usage", {}).get("total_input_tokens") or 0) + (res.get("usage", {}).get("total_input_tokens") or 0)
    return out


def run_local_pipeline(model, query, cand, emit):
    t0 = time.time()
    treq = build_tag_request(query)
    emit({"type": "stage", "stage": "tags", "status": "start", "total": len(treq["questions"])})
    tag_probs = {}
    for n, (qid, q) in enumerate(treq["questions"].items(), 1):
        tag_probs[tag_from_qid(qid)] = local_noul(model, treq["state"], q["instructions"])
        emit({"type": "progress", "stage": "tags", "done": n, "total": len(treq["questions"])})
    t1 = time.time()
    emit({"type": "stage", "stage": "tags", "status": "done", "sec": round(t1 - t0, 3)})
    idx = expand_candidates(cand, [t for t, v in tag_probs.items() if v >= 0.5 and t in EVENT_TAGS], PROC_TAGS)
    req = build_noul_candidates_request(query, [PROCS[i] for i in idx])
    emit({"type": "stage", "stage": "judge", "status": "start", "total": len(idx)})
    probs = {}
    for n, (qid, q) in enumerate(req["questions"].items(), 1):
        probs[int(qid[1:])] = local_noul(model, req["state"], q["instructions"])
        emit({"type": "progress", "stage": "judge", "done": n, "total": len(idx)})
    emit({"type": "stage", "stage": "judge", "status": "done", "sec": round(time.time() - t1, 3)})
    return finish(probs, tag_probs, len(idx))


def systemone(req):
    return post("/v1/systemone", {"model": DECISION_MODEL, "state": req["state"], "questions": req["questions"]})["answers"]


def run_decision_pipeline(query, cand, emit):
    """ローカルの判定特化モデル(Ollama /v1/systemone)。タグは1リクエスト、候補は CHUNK 問ずつ。"""
    t0 = time.time()
    emit({"type": "stage", "stage": "tags", "status": "start"})
    tag_probs = {tag_from_qid(q): a["noul"] for q, a in systemone(build_tag_request(query)).items()}
    t1 = time.time()
    emit({"type": "stage", "stage": "tags", "status": "done", "sec": round(t1 - t0, 3)})
    idx = expand_candidates(cand, [t for t, v in tag_probs.items() if v >= 0.5 and t in EVENT_TAGS], PROC_TAGS)
    req = build_noul_candidates_request(query, [PROCS[i] for i in idx])
    items = list(req["questions"].items())
    emit({"type": "stage", "stage": "judge", "status": "start", "total": len(idx)})
    probs = {}
    for k in range(0, len(items), CHUNK):
        ans = systemone({"state": req["state"], "questions": dict(items[k:k + CHUNK])})
        probs.update({int(q[1:]): a["noul"] for q, a in ans.items()})
        emit({"type": "progress", "stage": "judge", "done": len(probs), "total": len(idx)})
    emit({"type": "stage", "stage": "judge", "status": "done", "sec": round(time.time() - t1, 3)})
    return finish(probs, tag_probs, len(idx))


def meta():
    """デモの相談の正解と、5問の検証での精度(結果ファイルから)。"""
    tests = json.load(open(os.path.join(os.path.dirname(HERE), "eval", "testset_multi.json"), encoding="utf-8"))["items"]

    def bench(name, sec_key=None):
        path = os.path.join(RESULTS, name)
        if not os.path.exists(path):
            return None
        d = json.load(open(path, encoding="utf-8"))
        rows = [{**r, "probs": {int(k): v for k, v in r["probs"].items()}} for r in d["rows"]]
        m = common.multi_metrics(rows)
        secs = sorted(r.get("judge_sec") or r.get("latency_s") for r in d["rows"])
        return {"recall": m["必須の再現率"], "precision": m["出力の適合率"], "false_pos": m["正解外で P(yes)>=0.5 の件数"],
                "n": len(rows), "sec_median": secs[len(secs) // 2]}
    return {"sample": {"q": tests[0]["q"], "required": [PROCS[i]["id"] for i in tests[0]["required"]],
                       "acceptable": [PROCS[i]["id"] for i in tests[0]["acceptable"]]},
            "bench": {"gemini": bench("multi_tags_ev_desc_gemini.json"),
                      "decision": bench(f"systemone_local_{DECISION_MODEL.replace(':', '_')}_c{CHUNK}.json")},
            "decision_model": DECISION_MODEL}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write("  " + (fmt % args) + "\n")

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        self.path = self.path.split("?")[0]
        if self.path in ("/", "/index.html", "/future", "/future.html"):
            page = "future.html" if self.path.startswith("/future") else "index.html"
            b = open(os.path.join(HERE, page), "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif self.path == "/api/meta":
            self._json(meta())
        elif self.path == "/api/samples":
            tests = json.load(open(os.path.join(os.path.dirname(HERE), "eval", "testset_multi.json"), encoding="utf-8"))["items"]
            self._json({"samples": [t["q"] for t in tests]})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        global DEMB
        try:
            body = self._body()
        except Exception as e:  # noqa: BLE001
            return self._json({"error": f"bad request: {e}"}, 400)
        query = (body.get("query") or "").strip()[:500]
        if not query:
            return self._json({"error": "相談文が空です"}, 400)
        if self.path == "/api/retrieve":
            saved = SAVED_CANDIDATES.get(query)
            if saved is not None:  # テストセットの相談は保存済みの検索候補を使う(Ollama 不要)
                return self._json({"candidates": saved[:K], "sec": 0.0, "saved": True})
            try:
                t0 = time.time()
                with DEMB_LOCK:
                    if DEMB is None:
                        DEMB = doc_embeddings(PROCS)
                cand = [p["idx"] for p in retrieve(PROCS, DEMB, query, K)]
                return self._json({"candidates": cand, "sec": round(time.time() - t0, 3)})
            except Exception as e:  # noqa: BLE001
                return self._json({"error": f"検索に失敗しました(Ollama は起動していますか?): {e}"}, 500)
        if self.path == "/api/run":
            cand = [int(i) for i in body.get("candidates", [])][:K]
            engine = body.get("engine")
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

            def emit(ev):
                self.wfile.write((json.dumps(ev, ensure_ascii=False) + "\n").encode())
                self.wfile.flush()

            t0 = time.time()
            try:
                if engine == "gemini":
                    out = run_gemini_pipeline(query, cand, emit)
                elif engine == "decision":
                    out = run_decision_pipeline(query, cand, emit)
                else:
                    out = run_local_pipeline(body.get("model") or "gemma4:12b-it-qat", query, cand, emit)
                out["total_sec"] = round(time.time() - t0, 3)
                emit(out)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except SystemExit as e:  # run_gemini.call / load_key は SystemExit で失敗を返す
                emit({"type": "error", "message": str(e)})
            except Exception as e:  # noqa: BLE001
                emit({"type": "error", "message": f"{type(e).__name__}: {e}"})
            return
        self._json({"error": "not found"}, 404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"手続案内の速度比較: http://127.0.0.1:{a.port}  (Ctrl+C で終了)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
