"""eval/results/ の結果から比較レポート(ルートの 比較結果.html)を作る。
使い方: /usr/bin/python3 -I eval/make_report.py
"""
import html
import json
import os
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, load_procedures, load_testset, load_proc_tags, multi_metrics, EVENT_TAGS  # noqa: E402

R = os.path.join(ROOT, "eval", "results")
P = load_procedures()
TESTS = load_testset()
YEN_PER_USD = 150
GEMINI_USD_PER_TOKEN = 0.10 / 1e6
e = html.escape


def load(name):
    return json.load(open(os.path.join(R, name), encoding="utf-8"))


def title(i):
    return P[int(str(i).lstrip("p"))]["title"]


# ---------- 検証1: choice ----------
def local_choice(model, sfx=""):
    rows = load(f"local_{model.replace(':', '_')}_k20{sfx}.json")
    return [{"q": r["q"], "gold": r["gold"], "choice": r["answer"]["choice"], "conf": r["answer"]["confidence"],
             "correct": r["correct"], "top3": r["correct_top3"], "lat": r["answer"]["_latency_s"]} for r in rows]


def gemini_choice(sfx=""):
    return [{"q": r["q"], "gold": r["gold"], "choice": r["choice"], "conf": r["confidence"], "correct": r["correct"],
             "top3": r["correct_top3"], "lat": r["latency_s"], "tok": r["input_tokens"]} for r in load(f"gemini_choice{sfx}.json")]


MODELS = [("Gemini(gemini-decision-1)", gemini_choice(), True),
          ("gemma4:12b-it-qat", local_choice("gemma4:12b-it-qat"), False),
          ("gemma4:e4b", local_choice("gemma4:e4b"), False),
          ("qwen3.5:9b", local_choice("qwen3.5:9b"), False)]


def cm(rows):
    n = len(rows)
    ok = [r for r in rows if r["correct"]]
    ng = [r for r in rows if not r["correct"]]
    hi = [r for r in rows if r["conf"] >= 0.9]
    # 初回はモデル読み込みを含むので除いた中央値
    return {"n": n, "top1": len(ok) / n, "top3": sum(r["top3"] for r in rows) / n,
            "oos": f"{sum(r['correct'] for r in rows if not r['gold'])}/{sum(1 for r in rows if not r['gold'])}",
            "conf_ok": st.mean(r["conf"] for r in ok) if ok else None,
            "conf_ng": st.mean(r["conf"] for r in ng) if ng else None,
            "hi_cov": len(hi) / n, "hi_acc": (sum(r["correct"] for r in hi) / len(hi)) if hi else None,
            "lat": st.median(r["lat"] for r in rows[1:]), "wrong": ng}


CM = [(name, cm(rows), g) for name, rows, g in MODELS]
recall = load("summary_local_k20.json")["recall"]
g_tokens = sum(r["tok"] or 0 for r in MODELS[0][1])

# ---------- 検証2: multi ----------
MG = load("multi_gemini.json")
ML = load("multi_local_gemma4_12b-it-qat.json")
CANDS = {c["q"]: set(c["candidates"]) for c in load("../candidates_multi_k30.json")["items"]}


def mid_ratio(d):
    v = [p for r in d["rows"] for p in r["probs"].values()]
    return sum(1 for p in v if 0.1 < p < 0.9) / len(v)


def mlat(d):
    return st.median(r["latency_s"] for r in d["rows"])


g_multi_tokens = sum(r.get("input_tokens") or 0 for r in MG["rows"])


def pct(x):
    return "—" if x is None else f"{x * 100:.0f}%"


def f2(x):
    return "—" if x is None else f"{x:.2f}"


# ---------- 部品 ----------
def bar_chart(items, unit_fmt, max_v, aria):
    """単一系列の横棒。items: [(label, value, tooltip, emphasize)]"""
    out = [f'<div class="bars" role="img" aria-label="{e(aria)}">']
    for label, v, tip, emph in items:
        w = max(0.5, v / max_v * 100)
        out.append(
            f'<div class="bar-row{" emph" if emph else ""}"><div class="bar-label">{e(label)}</div>'
            f'<div class="bar-track" tabindex="0"><div class="bar" style="width:calc((100% - 64px) * {w / 100:.4f})"></div>'
            f'<span class="bar-val">{e(unit_fmt(v))}</span><span class="tip">{e(tip)}</span></div></div>')
    out.append("</div>")
    return "\n".join(out)


def conf_chart():
    out = ['<div class="dots" role="img" aria-label="正解時と誤答時の平均確信度">',
           '<div class="legend"><span class="lg"><i class="dot s1"></i>正解時の平均確信度</span>'
           '<span class="lg"><i class="dot s2 dia"></i>誤答時の平均確信度</span></div>']
    for name, m, g in CM:
        pts = []
        for key, cls, lab in (("conf_ok", "s1", "正解時"), ("conf_ng", "s2 dia", "誤答時")):
            v = m[key]
            if v is None:
                continue
            pts.append(f'<span class="pt" tabindex="0" style="left:{v * 100:.1f}%"><i class="dot {cls}"></i>'
                       f'<span class="tip">{e(name)} {lab}: {v:.2f}(該当 {len(m["wrong"]) if key == "conf_ng" else m["n"] - len(m["wrong"])} 件)</span></span>')
        note = '<span class="dot-note">誤答なし</span>' if m["conf_ng"] is None else ""
        out.append(f'<div class="dot-row{" emph" if g else ""}"><div class="bar-label">{e(name)}</div>'
                   f'<div class="dot-track">{"".join(pts)}{note}</div></div>')
    out.append('<div class="dot-row axis"><div class="bar-label"></div><div class="dot-track ticks">'
               + "".join(f'<span style="left:{t}%">{lab}</span>' for t, lab in ((0, "0"), (25, "0.25"), (50, "0.5"), (75, "0.75"), (100, "1"))) + "</div></div>")
    out.append("</div>")
    return "\n".join(out)


def badge(kind):
    m = {"必須": ("good", "✓ 必須"), "可": ("ok", "○ 可"), "×": ("bad", "✕ 誤検出"), "漏れ": ("miss", "− 漏れ")}
    c, t = m[kind]
    return f'<span class="badge {c}">{t}</span>'


def multi_table(row_g, row_l):
    req, acc = set(row_g["required"]), set(row_g["acceptable"])
    pg = {int(k): v for k, v in row_g["probs"].items()}
    pl = {int(k): v for k, v in row_l["probs"].items()}
    sg, sl = set(row_g["selected"]), set(row_l["selected"])
    ids = sorted(req | sg | sl, key=lambda i: (i not in req, -(pg.get(i, 0) + pl.get(i, 0))))
    cand = CANDS[row_g["q"]]

    def cell(i, probs, sel):
        if i not in cand:
            return '<td class="na">候補外</td>'
        p = probs.get(i)
        if i in sel:
            k = "必須" if i in req else ("可" if i in acc else "×")
        elif i in req:
            k = "漏れ"
        else:
            return f'<td class="num muted">{p:.2f}</td>'
        return f'<td class="num">{p:.2f} {badge(k)}</td>'

    rows = []
    for i in ids:
        kind = "必須" if i in req else ("出ても可" if i in acc else "不要")
        rows.append(f'<tr><td>{e(title(i))}</td><td class="muted">{kind}</td>{cell(i, pg, sg)}{cell(i, pl, sl)}</tr>')
    return ('<table class="tbl"><thead><tr><th>手続</th><th>正解の区分</th><th class="num">Gemini P(yes)</th>'
            '<th class="num">gemma4:12b P(yes)</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table>")


# ---------- 本文 ----------
g = CM[0][1]
l12 = CM[1][1]
wrong12 = "".join(f'<li>「{e(r["q"])}」→ {e(title(r["choice"]) if r["choice"] != "none" else "該当なし")}(確信度 {r["conf"]:.2f})</li>' for r in l12["wrong"])
low_g = sorted([r for r in MODELS[0][1] if r["conf"] < 0.6], key=lambda r: r["conf"])
low_g_html = "".join(f'<li>「{e(r["q"])}」→ {e(title(r["choice"]))}(確信度 {r["conf"]:.2f})</li>' for r in low_g)

choice_rows = "".join(
    f'<tr class="{"emph" if gg else ""}"><td>{e(n)}</td><td class="num">{pct(m["top1"])}</td><td class="num">{pct(m["top3"])}</td>'
    f'<td class="num">{m["oos"]}</td><td class="num">{f2(m["conf_ok"])}</td><td class="num">{f2(m["conf_ng"])}</td>'
    f'<td class="num">{pct(m["hi_cov"])} / {pct(m["hi_acc"])}</td><td class="num">{m["lat"]:.1f}秒</td></tr>'
    for n, m, gg in CM)

mm_g, mm_l = MG["metrics"], ML["metrics"]
multi_summary = f"""
<tr class="emph"><td>Gemini</td><td class="num">{pct(mm_g['必須の再現率'])}</td><td class="num">{pct(mm_g['出力の適合率'])}</td>
<td class="num">{mm_g['出力件数(平均)']}</td><td class="num">{mm_g['正解外で P(yes)>=0.5 の件数']}</td><td class="num">{pct(mid_ratio(MG))}</td><td class="num">{mlat(MG):.1f}秒</td></tr>
<tr><td>gemma4:12b-it-qat</td><td class="num">{pct(mm_l['必須の再現率'])}</td><td class="num">{pct(mm_l['出力の適合率'])}</td>
<td class="num">{mm_l['出力件数(平均)']}</td><td class="num">{mm_l['正解外で P(yes)>=0.5 の件数']}</td><td class="num">{pct(mid_ratio(ML))}</td><td class="num">{mlat(ML):.1f}秒</td></tr>"""

lg = {r["q"]: r for r in ML["rows"]}
multi_details = "".join(
    f'<details{" open" if n == 0 else ""}><summary>{e(r["q"])}</summary>{multi_table(r, lg[r["q"]])}</details>'
    for n, r in enumerate(MG["rows"]))

acc_chart = bar_chart([(n, m["top1"], f"{n}: 正解 {round(m['top1'] * m['n'])}/{m['n']} 問", gg) for n, m, gg in CM],
                      lambda v: f"{v * 100:.0f}%", 1.0, "1つを選ぶ方式の正解率")
lat_chart = bar_chart([(n, m["lat"], f"{n}: 中央値 {m['lat']:.2f} 秒/件", gg) for n, m, gg in CM],
                      lambda v: f"{v:.1f}秒", max(m["lat"] for _, m, _ in CM) * 1.1, "1件あたりの応答時間(中央値)")

cost_choice_yen = g_tokens * GEMINI_USD_PER_TOKEN * YEN_PER_USD

# ---------- 検証3: タグで候補を足す / 検証4: 説明の充実 ----------
PT = load_proc_tags()


def exists(name):
    return os.path.exists(os.path.join(R, name))


def variant(d, how, th=0.5):
    """multi_tags の結果から、候補の作り方を変えた場合を計算する(noul は質問ごとに独立なので厳密に求まる)。"""
    rows = []
    for r in d["rows"]:
        base = set(r["candidates"][:30])
        det = [k for k, v in r["tag_probs"].items() if v >= 0.5]
        if how == "none":
            cand = base
        elif how == "all":
            cand = set(r["candidates"])
        else:
            cand = base | {i for i, ts in PT.items() if set(ts) & {t for t in det if t in EVENT_TAGS}}
        probs = {int(k): v for k, v in r["probs"].items() if int(k) in cand}
        rows.append({"q": r["q"], "required": r["required"], "acceptable": r["acceptable"],
                     "selected": [i for i, p in probs.items() if p >= th], "probs": probs, "n": len(cand)})
    m = multi_metrics(rows)
    m["候補数"] = sum(x["n"] for x in rows) / len(rows)
    return m, rows


def direct(d):
    rows = [{"q": r["q"], "required": r["required"], "acceptable": r["acceptable"], "selected": r["selected"],
             "probs": {int(k): v for k, v in r["probs"].items()}, "n": len(r["candidates"]), "lat": r["latency_s"]} for r in d["rows"]]
    m = multi_metrics(rows)
    m["候補数"] = sum(x["n"] for x in rows) / len(rows)
    m["lat"] = st.median(x["lat"] for x in rows)
    return m, rows


TG = load("multi_tags_gemini.json")
TL = load("multi_tags_local_gemma4_12b-it-qat.json")
V3 = [(mname, label, *variant(d, how)) for mname, d in (("Gemini", TG), ("gemma4:12b-it-qat", TL))
      for label, how in (("検索のみ", "none"), ("タグ全部", "all"), ("ライフイベントのタグだけ", "event"))]

DG_F, DL_F = "multi_tags_ev_desc_gemini.json", "multi_evtags_desc_local_gemma4_12b-it-qat.json"
DESC4 = []  # (model, 説明, metrics, rows)
for mname, d0, f in (("Gemini", TG, DG_F), ("gemma4:12b-it-qat", TL, DL_F)):
    m0, r0 = variant(d0, "event")
    DESC4.append((mname, "なし", m0, r0))
    DESC4.append((mname, "あり", *direct(load(f))) if exists(f) else (mname, "あり", None, None))

CH4 = []  # 1つ選ぶ: (model, 説明, cm)
for mname, f0, f1 in (("Gemini", lambda: gemini_choice(), lambda: gemini_choice("_desc")),
                      ("gemma4:12b-it-qat", lambda: local_choice("gemma4:12b-it-qat"), lambda: local_choice("gemma4:12b-it-qat", "_desc"))):
    CH4.append((mname, "なし", cm(f0())))
    try:
        CH4.append((mname, "あり", cm(f1())))
    except FileNotFoundError:
        CH4.append((mname, "あり", None))
g_desc_tokens = sum(r["tok"] or 0 for r in gemini_choice("_desc")) if exists("gemini_choice_desc.json") else None

MAN = json.load(open(os.path.join(ROOT, "data", "pages_manifest.json"), encoding="utf-8"))
import common as _c  # noqa: E402
DESCS = _c.load_descriptions()
pages_ok = sum(1 for v in MAN.values() if v.get("status") == 200)
if os.path.exists(os.path.join(ROOT, "data", "descriptions.json")):
    desc_total = len(DESCS)
    desc_filled = sum(1 for v in DESCS.values() if any(v.get(k) for k in ("対象者", "必要になる場面", "主な条件", "期限")))
else:
    desc_total, desc_filled = 367, 318  # 本体がないとき(公開リポジトリ)は、検証時の値を使う


def v3_rows():
    out = []
    for mname, label, m, _ in V3:
        best = label == "ライフイベントのタグだけ"
        out.append(f'<tr class="{"emph" if best and mname == "Gemini" else ""}"><td>{e(mname)}</td><td>{e(label)}</td>'
                   f'<td class="num">{pct(m["必須の再現率"])}</td><td class="num">{pct(m["出力の適合率"])}</td>'
                   f'<td class="num">{m["出力件数(平均)"]}</td><td class="num">{m["正解外で P(yes)>=0.5 の件数"]}</td><td class="num">{m["候補数"]:.0f}</td></tr>')
    return "".join(out)


def fmt_lat(m):
    return f"{m['lat']:.1f}秒" if "lat" in m else "—"


def d4_multi_rows():
    out = []
    for mname, lab, m, _ in DESC4:
        if m is None:
            out.append(f'<tr><td>{e(mname)}</td><td>{lab}</td><td colspan="5" class="muted">未実行</td></tr>')
            continue
        out.append(f'<tr class="{"emph" if mname == "Gemini" and lab == "あり" else ""}"><td>{e(mname)}</td><td>{lab}</td>'
                   f'<td class="num">{pct(m["必須の再現率"])}</td><td class="num">{pct(m["出力の適合率"])}</td>'
                   f'<td class="num">{m["出力件数(平均)"]}</td><td class="num">{m["正解外で P(yes)>=0.5 の件数"]}</td>'
                   f'<td class="num">{fmt_lat(m)}</td></tr>')
    return "".join(out)


def d4_choice_rows():
    out = []
    for mname, lab, m in CH4:
        if m is None:
            out.append(f'<tr><td>{e(mname)}</td><td>{lab}</td><td colspan="4" class="muted">未実行</td></tr>')
            continue
        out.append(f'<tr class="{"emph" if mname == "Gemini" and lab == "あり" else ""}"><td>{e(mname)}</td><td>{lab}</td>'
                   f'<td class="num">{pct(m["top1"])}</td><td class="num">{f2(m["conf_ok"])}</td><td class="num">{f2(m["conf_ng"])}</td>'
                   f'<td class="num">{m["lat"]:.1f}秒</td></tr>')
    return "".join(out)


def d4_changes():
    """必須手続の P(yes) が説明の追加で大きく変わったもの。"""
    out = []
    for mname in ("Gemini", "gemma4:12b-it-qat"):
        before = next(r for n, lab, m, r in DESC4 if n == mname and lab == "なし")
        after = next(r for n, lab, m, r in DESC4 if n == mname and lab == "あり")
        if after is None:
            continue
        for b, a in zip(before, after):
            for i in b["required"]:
                p0, p1 = b["probs"].get(i), a["probs"].get(i)
                if p0 is None or p1 is None or abs(p1 - p0) < 0.3:
                    continue
                arrow = "↑" if p1 > p0 else "↓"
                out.append(f'<tr><td>{e(mname)}</td><td>{e(b["q"][:28])}…</td><td>{e(title(i))}</td>'
                           f'<td class="num">{p0:.2f} → {p1:.2f} {arrow}</td></tr>')
    return "".join(out) or '<tr><td colspan="4" class="muted">大きな変化なし</td></tr>'


# ---------- 検証5: ローカルで候補をまとめて1回判定 ----------
BV = load("batch_vs_single_local_gemma4_12b-it-qat.json") if exists("batch_vs_single_local_gemma4_12b-it-qat.json") else None


def v5_rows():
    out = []
    for mode, lab in (("single", "1件ずつ(候補の数だけ呼び出す)"), ("batch", "まとめて1回")):
        d = BV[mode]
        m = d["metrics"]
        out.append(f'<tr><td>{lab}</td><td class="num">{m["判定の時間(平均・秒)"]:.1f} 秒</td><td class="num">{pct(m["必須の再現率"])}</td>'
                   f'<td class="num">{pct(m["出力の適合率"])}</td><td class="num">{m["出力件数(平均)"]}</td>'
                   f'<td class="num">{m["正解外で P(yes)>=0.5 の件数"]}</td><td class="num">{pct(mid_ratio(d))}</td></tr>')
    return "".join(out)


def v5_io():
    rs = [r["batch"] for r in BV["batch"]["rows"]]
    n = len(rs)
    return {"in_tok": sum(r["prompt_tokens"] for r in rs) / n, "in_sec": sum(r["prompt_sec"] for r in rs) / n,
            "out_tok": sum(r["output_tokens"] for r in rs) / n, "out_sec": sum(r["gen_sec"] for r in rs) / n,
            "missing": sum(r["n"] - r["answered"] for r in rs)}


def v5_misses():
    out = []
    for mode, lab in (("single", "1件ずつ"), ("batch", "まとめて1回")):
        for r in BV[mode]["rows"]:
            for i in r["required"]:
                if i not in r["selected"]:
                    out.append(f'<tr><td>{lab}</td><td>{e(r["q"][:28])}…</td><td>{e(title(i))}</td><td class="num">{r["probs"].get(str(i), r["probs"].get(i, 0)):.2f}</td></tr>')
    return "".join(out)


V5 = v5_io() if BV else None
V5S = BV["single"]["metrics"]["判定の時間(平均・秒)"] if BV else None
V5B = BV["batch"]["metrics"]["判定の時間(平均・秒)"] if BV else None


# ---------- 検証6: ローカルの判定特化モデル(Ollama /v1/systemone、nimble) ----------
def _rowsfix(rows):
    return [{**r, "probs": {int(k): v for k, v in r["probs"].items()}} for r in rows]


def v6_rows():
    """同じ候補(説明あり・ライフイベントのタグで追加)に対する判定の段階の比較。"""
    items = []
    gq = load("multi_tags_ev_desc_gemini.json")
    items.append(("Gemini(gemini-decision-1)", "1リクエストにまとめる", _rowsfix(gq["rows"]), st.median(r["latency_s"] for r in gq["rows"])))
    if BV:
        items.append(("gemma4:12b(Y/N の確率で代用)", "候補ごとに1回", _rowsfix(BV["single"]["rows"]), BV["single"]["metrics"]["判定の時間(平均・秒)"]))
        items.append(("gemma4:12b(Y/N の確率で代用)", "1回のプロンプトに全候補", _rowsfix(BV["batch"]["rows"]), BV["batch"]["metrics"]["判定の時間(平均・秒)"]))
    for c, lab in ((1, "1リクエストに1問"), (12, "1リクエストに12問")):
        f = f"systemone_local_nimble_9b-q4_K_M_c{c}.json"
        if exists(f):
            d = load(f)
            items.append(("nimble:9b-q4_K_M(判定特化)", lab, _rowsfix(d["rows"]), d["metrics"]["判定の時間(平均・秒)"]))
    out = []
    for name, how, rows, sec in items:
        m = multi_metrics(rows)
        out.append(f'<tr><td>{e(name)}</td><td>{e(how)}</td><td class="num">{sec:.1f} 秒</td><td class="num">{pct(m["必須の再現率"])}</td>'
                   f'<td class="num">{pct(m["出力の適合率"])}</td><td class="num">{m["正解外で P(yes)>=0.5 の件数"]}</td>'
                   f'<td class="num">{pct(mid_ratio({"rows": rows}))}</td></tr>')
    return "".join(out)


ex_id = 250
ex_before = P[ex_id]["title"] + "(" + P[ex_id]["dept"] + "):" + P[ex_id]["purpose"]
import common as _c  # noqa: E402
_c.enable_desc()
ex_after = _c.option_text(P[ex_id])
_c.DESC = None
gd = next(m for n, lab, m, r in DESC4 if n == "Gemini" and lab == "あり")

HTML = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>練馬区 手続選択の検証:Gemini Decisions API とローカルLLMの比較</title>
<style>
:root {{
  color-scheme: light;
  --surface-0:#f6f6f4; --surface-1:#ffffff; --border:#e2e2de; --grid:#ececea;
  --text-primary:#191919; --text-secondary:#666666;
  --series-1:#257de0; --series-2:#f47230;
  --good:#0aac23; --good-ink:#006c10; --critical:#dc3c3d; --critical-ink:#b42a2b; --neutral:#8a8a8a;
  --accent-bg:#eef5fd;
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    color-scheme: dark;
    --surface-0:#111111; --surface-1:#191919; --border:#333333; --grid:#2a2a2a;
    --text-primary:#efefef; --text-secondary:#9c9c9c;
    --series-1:#338ced; --series-2:#e76624;
    --good-ink:#3ccf55; --critical-ink:#f07a7b; --accent-bg:#16263a;
  }}
}}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--surface-0); color:var(--text-primary);
  font-family:"Hiragino Sans","Hiragino Kaku Gothic ProN","Noto Sans JP","Yu Gothic",system-ui,sans-serif;
  line-height:1.75; font-size:15px; }}
main {{ max-width:980px; margin:0 auto; padding:40px 24px 80px; }}
h1 {{ font-size:26px; line-height:1.4; margin:0 0 6px; }}
h2 {{ font-size:20px; margin:48px 0 12px; padding-top:8px; border-top:1px solid var(--border); }}
h3 {{ font-size:16px; margin:28px 0 8px; }}
p, li {{ max-width:72ch; }}
.meta {{ color:var(--text-secondary); font-size:13px; margin:0 0 24px; }}
.card {{ background:var(--surface-1); border:1px solid var(--border); border-radius:10px; padding:20px 22px; margin:16px 0; }}
.conclusion {{ background:var(--accent-bg); border-color:transparent; }}
.conclusion ol {{ margin:0; padding-left:1.3em; }}
.conclusion li {{ margin:6px 0; }}
.kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:12px; margin:16px 0; }}
.kpi {{ background:var(--surface-1); border:1px solid var(--border); border-radius:10px; padding:14px 16px; }}
.kpi .v {{ font-size:28px; font-weight:700; font-variant-numeric:tabular-nums; }}
.kpi .l {{ color:var(--text-secondary); font-size:13px; }}
.tbl {{ width:100%; border-collapse:collapse; font-size:14px; margin:8px 0; }}
.tbl th, .tbl td {{ padding:7px 10px; border-bottom:1px solid var(--grid); text-align:left; vertical-align:top; }}
.tbl th {{ color:var(--text-secondary); font-weight:600; font-size:12.5px; }}
.tbl .num {{ text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }}
.tbl tr.emph td {{ font-weight:700; }}
.muted {{ color:var(--text-secondary); }}
.na {{ color:var(--text-secondary); text-align:right; font-size:12.5px; }}
.scroll {{ overflow-x:auto; }}
/* 棒グラフ(単一系列) */
.bars, .dots {{ margin:8px 0 4px; }}
.bar-row, .dot-row {{ display:grid; grid-template-columns:200px 1fr; align-items:center; gap:12px; margin:6px 0; }}
.bar-label {{ font-size:13.5px; text-align:right; }}
.emph .bar-label {{ font-weight:700; }}
.bar-track {{ position:relative; height:24px; display:flex; align-items:center; outline:none; }}
.bar {{ flex:none; height:16px; background:var(--series-1); border-radius:0 4px 4px 0; }}
.bar-val {{ margin-left:8px; font-size:13px; font-variant-numeric:tabular-nums; }}
.tip {{ display:none; position:absolute; left:0; bottom:calc(100% + 6px); z-index:5; white-space:nowrap;
  background:var(--text-primary); color:var(--surface-1); font-size:12.5px; padding:4px 8px; border-radius:6px; pointer-events:none; }}
.bar-track:hover .tip, .bar-track:focus .tip, .pt:hover .tip, .pt:focus .tip {{ display:block; }}
.bar-track:hover .bar {{ filter:brightness(1.12); }}
/* 点グラフ(2系列) */
.legend {{ display:flex; gap:18px; font-size:13px; color:var(--text-secondary); margin:0 0 6px 212px; }}
.lg {{ display:inline-flex; align-items:center; gap:6px; }}
.dot-track {{ position:relative; height:26px; border-left:1px solid var(--grid); border-right:1px solid var(--grid);
  background:linear-gradient(90deg, transparent calc(50% - .5px), var(--grid) calc(50% - .5px), var(--grid) calc(50% + .5px), transparent calc(50% + .5px)); }}
.pt {{ position:absolute; top:50%; transform:translate(-50%,-50%); width:22px; height:22px; display:flex; align-items:center; justify-content:center; outline:none; }}
.pt .tip {{ left:50%; transform:translateX(-50%); }}
.dot {{ display:inline-block; width:12px; height:12px; border-radius:50%; box-shadow:0 0 0 2px var(--surface-1); }}
.dot.s1 {{ background:var(--series-1); }}
.dot.s2 {{ background:var(--series-2); }}
.dot.dia {{ border-radius:2px; transform:rotate(45deg); width:11px; height:11px; }}
.dot-note {{ position:absolute; right:6px; top:50%; transform:translateY(-50%); font-size:12px; color:var(--text-secondary); }}
.ticks {{ height:18px; border:none; background:none; }}
.ticks span {{ position:absolute; transform:translateX(-50%); font-size:11.5px; color:var(--text-secondary); }}
/* 判定バッジ(色だけに頼らず記号+文字) */
.badge {{ display:inline-block; font-size:11.5px; padding:0 6px; border-radius:4px; margin-left:6px; border:1px solid; font-weight:600; }}
.badge.good {{ color:var(--good-ink); border-color:var(--good); }}
.badge.ok {{ color:var(--text-secondary); border-color:var(--neutral); }}
.badge.bad {{ color:var(--critical-ink); border-color:var(--critical); }}
.badge.miss {{ color:var(--critical-ink); border-color:var(--critical); border-style:dashed; }}
details {{ background:var(--surface-1); border:1px solid var(--border); border-radius:10px; margin:10px 0; padding:4px 16px; }}
summary {{ cursor:pointer; font-weight:600; padding:8px 0; }}
.note {{ font-size:13px; color:var(--text-secondary); }}
@media (max-width:640px) {{
  .bar-row, .dot-row {{ grid-template-columns:110px 1fr; }}
  .legend {{ margin-left:0; }}
}}
@media print {{ details {{ break-inside:avoid; }} details:not([open]) > *:not(summary) {{ display:block; }} }}
</style>
</head>
<body>
<main>
<h1>練馬区 手続選択の検証<br>Gemini Decisions API とローカルLLMの比較</h1>
<p class="meta">実施日 2026-12-07 ・ データ:練馬区 手続情報一覧(367 件、2023 年 9 月 30 日時点のオープンデータ、CC BY 4.0)</p>

<div class="card conclusion">
<h3 style="margin-top:0">結論</h3>
<ol>
<li><b>Gemini Decisions API は手続の案内に使える水準だった。</b>相談に合う手続を1つ選ぶ方式で、{g['n']} 問中 {round(g['top1'] * g['n'])} 問が正解。1件あたり約 {g['lat']:.1f} 秒、費用は {g['n']} 問で約 {cost_choice_yen:.1f} 円だった。</li>
<li><b>確信度で職員に回す相談を選べるのは Gemini だけだった。</b>Gemini は迷うべき相談で確信度が下がった。ローカルLLM(gemma4:12b)は、間違えた相談でも確信度が平均 {l12['conf_ng']:.2f} だった。</li>
<li><b>ライフイベントで必要な手続を全部出す方式も、工夫すれば Gemini で実用水準になった。</b>最初は検索で候補を絞る段階で漏れが出ていた(必須手続の再現率 {pct(mm_g['必須の再現率'])})。ライフイベントのタグで候補を足し、手続の説明を区の詳細ページから補ったところ、Gemini は必須手続を {pct(gd['必須の再現率'])} 出せた(適合率 {pct(gd['出力の適合率'])})。</li>
<li><b>ローカルLLMはこのマシンでは遅く、工夫しても1問 30〜40 秒かかる。</b>候補をまとめて1回で判定させても、速さは約 {V5S / V5B:.1f} 倍にとどまった(入力の読み込みが遅いため)。精度は、まとめたほうが誤検出が少なかった。</li>
<li><b>ローカルの判定特化モデル(Nimble 9B)は日本語でも動いたが、このマシンでは1問約 27 秒で、Gemini の速さには届かなかった。</b>確率の付け方は gemma より Gemini に近い。</li>
</ol>
</div>

<div class="kpis">
<div class="kpi"><div class="v">{pct(g['top1'])}</div><div class="l">Gemini の正解率(1つ選ぶ・{g['n']} 問)</div></div>
<div class="kpi"><div class="v">{g['lat']:.1f}秒</div><div class="l">Gemini の応答時間(中央値/件)</div></div>
<div class="kpi"><div class="v">{pct(gd['必須の再現率'])}</div><div class="l">Gemini の必須手続の再現率(複数の手続を出す・5 問、タグ+説明あり)<br>適合率 {pct(gd['出力の適合率'])}</div></div>
<div class="kpi"><div class="v">約{cost_choice_yen:.1f}円</div><div class="l">Gemini の費用({g['n']} 問・有料枠の単価で換算)</div></div>
</div>

<h2>検証の方法</h2>
<ul>
<li>住民の相談文を入力し、該当する手続を出させた。相談文は検証用に作った架空のもので、個人情報は含まない。</li>
<li>手続は 361 種類ある。Gemini と Clef の <code>choice</code> は選択肢が最大 255 件なので、2段階にした。<br>
① 埋め込み検索(ローカルの embeddinggemma)で候補を絞る → ② 絞った候補からモデルに判断させる。</li>
<li>ローカルLLM(Ollama)は確率を直接返さないため、回答の最初のトークンの確率(logprobs)から、Gemini と同じ形の確率を作った。</li>
<li>検索だけの精度:正解が上位 1 件に入る割合 {pct(recall['1'])}、上位 10 件では {pct(recall['10'])}。</li>
</ul>

<h2>検証1:相談に合う手続を1つ選ぶ({g['n']} 問)</h2>
<p>検索候補 20 件+「該当なし」から1つ選ばせた。{g['n']} 問のうち 3 問は、正解が「該当なし」(粗大ごみ・パスポート・犬の登録)。</p>

<div class="card">
<h3 style="margin-top:0">正解率</h3>
{acc_chart}
</div>

<div class="card">
<h3 style="margin-top:0">確信度:正解したときと間違えたとき</h3>
<p class="note">右に寄るほど「自信がある」。間違えたときの確信度が低いほど、職員への振り分けに使える。</p>
{conf_chart()}
</div>

<div class="card">
<h3 style="margin-top:0">応答時間(1件あたりの中央値)</h3>
{lat_chart}
<p class="note">ローカルは Mac mini(メモリ 16GB)。初回のモデル読み込みは除いた。</p>
</div>

<div class="card scroll">
<h3 style="margin-top:0">数値の一覧</h3>
<table class="tbl"><thead><tr><th>モデル</th><th class="num">正解率</th><th class="num">上位3件に正解</th><th class="num">該当なしの判定</th>
<th class="num">確信度(正解時)</th><th class="num">確信度(誤答時)</th><th class="num">確信度0.9以上の割合 / その正解率</th><th class="num">応答時間</th></tr></thead>
<tbody>{choice_rows}</tbody></table>
</div>

<h3>Gemini の確信度が低かった相談</h3>
<p>いずれも正解の候補が複数ある相談で、選んだ手続自体は正しかった。</p>
<ul>{low_g_html}</ul>
<h3>gemma4:12b が間違えた相談</h3>
<p>確信度が高いまま間違えている。確信度で「自動で案内するか、職員に回すか」を分ける運用はできない。</p>
<ul>{wrong12}</ul>

<h2>検証2:ライフイベントで必要な手続を全部出す(5 問)</h2>
<p>出産・死亡・転入・離婚・介護の5つの相談について、検索候補 30 件それぞれに「この手続は必要か」を問い(<code>noul</code>)、確率 0.5 以上をすべて出した。</p>

<div class="card scroll">
<table class="tbl"><thead><tr><th>モデル</th><th class="num">必須手続の再現率</th><th class="num">出力の適合率</th><th class="num">出力件数(平均)</th>
<th class="num">誤検出の件数</th><th class="num">中間の確率(0.1〜0.9)の割合</th><th class="num">応答時間/問</th></tr></thead>
<tbody>{multi_summary}</tbody></table>
<p class="note">gemma4:12b は候補ごとに1回ずつ、計 30 回呼び出している。Gemini は 30 問を1リクエストで送った。</p>
</div>

<ul>
<li><b>再現率は同じだが、漏れの多くは検索の段階で起きていた。</b>出産の相談で児童手当、死亡の相談で死亡届が検索候補に入らず、どちらのモデルにも渡っていない(下の表で「候補外」)。</li>
<li><b>誤検出は Gemini のほうが大幅に少なかった。</b>離婚の相談で、gemma4:12b は「ひとり親家庭等認定調書」の各種類や各種の変更届まで、多数を「必要」と判定した。</li>
<li><b>Gemini の確率は中間の値をとるので、しきい値で出す件数を調整できる。</b>ローカルLLMは確率がほぼ 0 か 1 に寄るので、しきい値を変えても出力がほとんど変わらない。</li>
<li><b>Gemini の判断に気になる点もあった。</b>死亡の相談で国保の資格喪失届が低く、介護の相談で介護予防サービス計画作成依頼届(要支援と認定された後の手続)が高かった。</li>
</ul>

<h3>相談ごとの詳細</h3>
<p class="note">表示は、正解の手続と、どちらかのモデルが出した手続。判定:{badge('必須')} 必須を出せた ・ {badge('可')} 出ても可 ・ {badge('×')} 不要なのに出した ・ {badge('漏れ')} 必須なのに出さなかった。バッジなしの数値は、しきい値 0.5 未満で出さなかったもの。</p>
{multi_details}

<h2>検証3:ライフイベントのタグで候補を足す(5 問)</h2>
<p>検証2の漏れ(出産の相談の児童手当、死亡の相談の死亡届)は、検索候補 30 件に入らなかったことが原因だった。そこで、相談のタグ(出産・死亡・子ども・高齢など9種)をまず <code>noul</code> で判定し、そのタグが付いた手続を候補に足した。タグは元アプリ(procedure_ai_search)の <code>tags.json</code> を使った。</p>
<div class="card scroll">
<table class="tbl"><thead><tr><th>モデル</th><th>候補の作り方</th><th class="num">必須の再現率</th><th class="num">適合率</th><th class="num">出力件数</th><th class="num">誤検出の件数</th><th class="num">候補数</th></tr></thead>
<tbody>{v3_rows()}</tbody></table>
<p class="note">「ライフイベントのタグだけ」は、出産・死亡・引っ越し・結婚・妊娠の5つ。noul の各質問は独立に評価されるため、「タグ全部」の結果から候補の一部を取り出して厳密に計算した。</p>
</div>
<ul>
<li><b>ライフイベントのタグで候補を足すと、誤検出を増やさずに漏れが減った。</b>候補は 30 件から平均 3 件ほど増えるだけで済んだ。</li>
<li><b>対象者のタグ(子ども 157 件、高齢 80 件など)まで足すと、誤検出が大きく増えた。</b>範囲が広すぎるため。</li>
<li><b>ローカルLLMは、候補を広げると誤検出がそのまま増える。</b>確率が 1 に寄るため、しきい値で抑えられない。候補数に比例して時間もかかる(タグ全部で 1 問あたり約 3 分)。</li>
</ul>

<h2>検証4:手続の説明を区の詳細ページで補う</h2>
<p>手続の説明(用途の欄)は中央値 26 字と短く、「転入したときにも児童手当の申請が必要」のような情報がなかった。そこで、CSV にある各手続の詳細 URL(練馬区公式サイト)を取得し、Claude Haiku でページ本文から4項目(対象者・必要になる場面・主な条件・期限)を要約して、説明に足した。</p>
<ul>
<li>取得したページ:{len(MAN)} 件中 {pages_ok} 件。残りは 2023 年時点の URL がなくなっていた(404)。説明を補えた手続は {desc_total} 件中 {desc_filled} 件。</li>
<li>要約はページに書かれていることだけから作らせ、書かれていない項目は空欄にした。テストの相談文は要約の担当に見せていない。</li>
</ul>
<div class="card">
<p class="note" style="margin-top:0">例:児童手当の受給資格の認定</p>
<p><b>補う前:</b>{e(ex_before)}</p>
<p style="margin-bottom:0"><b>補った後:</b>{e(ex_after)}</p>
</div>

<h3>ライフイベントで必要な手続を全部出す(5 問、ライフイベントのタグで候補を足す)</h3>
<div class="card scroll">
<table class="tbl"><thead><tr><th>モデル</th><th>説明の補足</th><th class="num">必須の再現率</th><th class="num">適合率</th><th class="num">出力件数</th><th class="num">誤検出の件数</th><th class="num">応答時間/問</th></tr></thead>
<tbody>{d4_multi_rows()}</tbody></table>
</div>
<h3>説明の補足で確率が大きく変わった必須手続</h3>
<div class="card scroll">
<table class="tbl"><thead><tr><th>モデル</th><th>相談</th><th>手続</th><th class="num">P(yes) 補う前 → 後</th></tr></thead>
<tbody>{d4_changes()}</tbody></table>
</div>

<h3>相談に合う手続を1つ選ぶ({g['n']} 問)</h3>
<div class="card scroll">
<table class="tbl"><thead><tr><th>モデル</th><th>説明の補足</th><th class="num">正解率</th><th class="num">確信度(正解時)</th><th class="num">確信度(誤答時)</th><th class="num">応答時間</th></tr></thead>
<tbody>{d4_choice_rows()}</tbody></table>
<p class="note">説明を補うと、Gemini の入力トークンは {g['n']} 問で {g_tokens:,} から {g_desc_tokens or 0:,} に増えた(約 {(g_desc_tokens or 0) * GEMINI_USD_PER_TOKEN * YEN_PER_USD:.1f} 円)。</p>
</div>

<h2>検証5:ローカルLLMで候補をまとめて1回で判定する(5 問)</h2>
<p>ローカルLLMは候補の数だけ呼び出すので遅い。そこで、候補を番号付きで1つのプロンプトに並べ、「01:Y」「02:N」…の形で全件に1回で答えさせた。各行の Y/N の位置の確率(logprobs)から P(yes) を作った。モデルは gemma4:12b-it-qat。候補は検証4と同じもの(説明あり、ライフイベントのタグで追加、30〜37 件)。同じ起動中に両方の方式を実行して、判定の段階の時間を比べた。</p>
<div class="card scroll">
<table class="tbl"><thead><tr><th>判定のしかた</th><th class="num">判定の時間/問</th><th class="num">必須の再現率</th><th class="num">適合率</th><th class="num">出力件数</th><th class="num">誤検出の件数</th><th class="num">中間の確率(0.1〜0.9)の割合</th></tr></thead>
<tbody>{v5_rows()}</tbody></table>
<p class="note">まとめて1回の内訳(1問の平均):入力 {V5['in_tok']:.0f} トークンの読み込みに {V5['in_sec']:.1f} 秒、出力 {V5['out_tok']:.0f} トークンに {V5['out_sec']:.1f} 秒。答えの欠けや番号のずれは {V5['missing']} 件だった。</p>
</div>
<ul>
<li><b>速さは約 {V5S / V5B:.1f} 倍にしかならなかった。</b>この Mac mini では入力の読み込みが約 {V5['in_tok'] / V5['in_sec']:.0f} トークン/秒で、それだけで 20 秒以上かかる。呼び出し方を工夫しても1問 30〜40 秒が限界で、Gemini(1〜2 秒)には届かない。</li>
<li><b>精度は、まとめたほうが良かった。</b>必須の再現率は同じで、誤検出が減った。ほかの候補と見比べながら判定できるためと考えられる。ただし 5 問なので、偶然の差である可能性がある。</li>
<li><b>確率は、まとめたほうがさらに 0 と 1 に偏った。</b>確信度で職員に回す相談を選ぶ用途には、どちらの方式も使いにくい。</li>
<li>System One の前提である「質問ごとに独立に評価する」ことからは外れる。リストの並び順に判定が影響されていないかは確かめていない。</li>
</ul>
<h3>漏れた必須手続</h3>
<div class="card scroll">
<table class="tbl"><thead><tr><th>判定のしかた</th><th>相談</th><th>手続</th><th class="num">P(yes)</th></tr></thead>
<tbody>{v5_misses()}</tbody></table>
</div>
<p class="note">速度比較のデモ(Web アプリ、出産の相談1問)は <code>scripts/start-demo.sh</code> で起動できる(README 参照)。</p>

<h2>検証6:ローカルの判定特化モデル(Nimble)</h2>
<p>Ollama は 0.35 から、Jev と同じ形の判定 API(<code>/v1/systemone</code>:state と型付きの questions を送ると確率が返る)に対応している。その判定特化モデルのうち、このPC(メモリ 16GB)で動く <code>nimble:9b-q4_K_M</code>(Bespoke Labs、Qwen3.5-9B を調整、5.6GB、Apache 2.0)を使った。共通形式の state と questions をそのまま送れるので、gemma のように Y/N の確率から作り直す必要がない。候補は検証5と同じで、判定の段階の時間を比べた。</p>
<div class="card scroll">
<table class="tbl"><thead><tr><th>モデル</th><th>送り方</th><th class="num">判定の時間/問</th><th class="num">必須の再現率</th><th class="num">適合率</th><th class="num">誤検出の件数</th><th class="num">中間の確率(0.1〜0.9)の割合</th></tr></thead>
<tbody>{v6_rows()}</tbody></table>
<p class="note">Gemini の時間は1リクエストの応答時間(中央値)。ローカルは Mac mini(メモリ 16GB)で、モデルの読み込み時間を除く。</p>
</div>
<ul>
<li><b>日本語でも動いた。</b>Nimble は日本語の評価が公表されていないが、出産の相談では必須の4件をすべて 0.99 以上で出した。</li>
<li><b>速さは gemma より少し良い程度で、Gemini には遠い。</b>12 問ずつ送ると1問約 27 秒。Nimble は質問ごとに「状態+同じリクエストの全質問」を読むため、全候補を1リクエストに入れると上限(8,192 トークン)を超えた。分けて送る必要がある。</li>
<li><b>確率の付け方は gemma より Gemini に近い。</b>中間の値をとる割合が高く、しきい値で出力の数を調整できる余地がある。1問ずつ送ると誤検出が増え、12 問ずつだと減った(同じリクエスト内の他の候補と見比べるためと考えられる)。</li>
<li><b>漏れは gemma と似ている。</b>国保の資格喪失届・資格取得届、離婚届は、ここでも漏れた。説明文の書き方の影響が大きいと考えられる。</li>
<li>ダウンロードの前に、配布元(Ollama 公式ライブラリ、開発元 Bespoke Labs)、形式(GGUF、実行コードなし)、ライセンス(Apache 2.0)、ハッシュ値の照合を確認した。</li>
</ul>

<h2>費用と速度</h2>
<div class="card scroll">
<table class="tbl"><thead><tr><th></th><th>1件あたり</th><th>費用の目安</th><th>データの外部送信</th></tr></thead><tbody>
<tr><td>Gemini(有料枠 $0.10/100万トークン、1ドル={YEN_PER_USD}円で換算)</td><td>{g['lat']:.1f}〜{mlat(MG):.1f}秒</td>
<td>1つ選ぶ:約 {g_tokens / g['n'] * GEMINI_USD_PER_TOKEN * YEN_PER_USD:.3f} 円/件<br>複数の手続(30問):約 {g_multi_tokens / len(MG['rows']) * GEMINI_USD_PER_TOKEN * YEN_PER_USD:.3f} 円/件</td>
<td>あり。無料枠では入力が Google の製品改善に使われる</td></tr>
<tr><td>gemma4:12b(Mac mini 16GB)</td><td>{l12['lat']:.1f}秒/約 {mlat(ML):.0f} 秒<br>まとめて1回:判定 約 {V5B:.0f} 秒</td><td>電気代のみ</td><td>なし</td></tr>
</tbody></table>
<p class="note">使ったトークン数:1つ選ぶ方式 {g['n']} 問で合計 {g_tokens:,}、複数の手続 5 問で合計 {g_multi_tokens:,}。</p>
</div>

<h2>制約と注意点</h2>
<ul>
<li>テストの相談文は {g['n']} 問+5 問と少なく、検証者が作ったもの。窓口の実際の相談文ではない。</li>
<li>正解は検証者が判断した。国保の資格喪失届のように、自治体の運用によって要否が変わる手続も含まれている。</li>
<li>手続一覧は 2023 年 9 月時点のもので、現在の制度と違う可能性がある。実際に、出産育児一時金は CSV では 42 万円、現在の区のページでは 50 万円だった。</li>
<li>検証4の説明は、2026-12-07 に取得した区のページを Claude Haiku が要約したもの。ページがなくなっていた手続には説明を補えていない。また、ページが国保と後期高齢者医療で共通の場合など、手続ごとの違いが説明に出ていないものがある。</li>
<li>Cloudflare Clef は検証の対象外にした。TypeSafe Jev は API キーがないため未検証。</li>
</ul>

<h2>次の検討事項</h2>
<ol>
<li><b>タグを作り直す。</b>使い道ごとに3つの軸(ライフイベント・対象者・手続の種類)に分け、離婚・退職・失業・災害・介護・外国から来た、などのライフイベントを追加する。Gemini で手続ごとに確率付きでタグを付け直す。</li>
<li><b>テストの相談文を増やす。</b>今の 5 問は、離婚以外は既存のタグで足りる。離婚・災害・退職・外国人などの相談を加える。</li>
<li><b>ライフイベントごとの「必ず案内する手続」を固定ルールにする。</b>出生届・死亡届のように必ず必要な手続は、モデルの判断ではなくルールで確実に出す。</li>
<li><b>説明を最新に保つ仕組みを作る。</b>区のページの更新やリンク切れを定期的に確認し、要約を作り直す。</li>
<li><b>事業者向けの質問を検証する。</b>補助金・建築・開発・道路占用など。今の手続一覧には事業者向けの手続がほとんどないため、まず「該当なし」と言えるかを確かめ、その後に事業者向けの手続データを用意する。</li>
<li><b>Jev で同じ検証を行う。</b></li>
<li><b>窓口の相談記録(匿名化したもの)で検証する。</b></li>
</ol>
<p class="note">再現方法:<code>eval/</code> 以下のスクリプト(手順は CLAUDE.md)。このレポートは <code>eval/make_report.py</code> で結果ファイルから生成した。</p>
</main>
</body>
</html>
"""

out = os.path.join(ROOT, "比較結果.html")
open(out, "w", encoding="utf-8").write(HTML)
print("saved", out)


# ---- 同じ内容の Markdown 版(GitHub で読む用)。HTML から機械的に変換するので、内容は常に HTML と同じ ----
from html.parser import HTMLParser


class ToMarkdown(HTMLParser):
    """比較結果.html の構造(見出し・段落・リスト・表・棒グラフ・KPI)だけを想定した簡易変換。"""
    BLOCK = {"p", "div", "ul", "ol", "table", "details", "main"}
    VOID = {"meta", "link", "img", "hr", "input", "br"}
    PUNCT = "。、.,:;!?)」』"

    def __init__(self):
        super().__init__()
        self.out, self.skip, self.stack = [], 0, []
        self.table = self.cell = None
        self.lists = []
        self.row = None  # 棒グラフ・KPI の1行: {"label": [], "value": []}
        self.slot = None
        self.bold = []

    def w(self, s):
        if self.row is not None:
            if self.slot:
                self.row[self.slot].append(s)
        elif self.cell is not None:
            self.cell.append(s)
        else:
            self.out.append(s)

    def handle_starttag(self, tag, attrs):
        cls = (dict(attrs).get("class") or "").split()
        if tag == "br":
            if not self.skip:
                self.w(" " if (self.cell is not None or self.lists or self.row is not None) else "\n")
            return
        if tag in self.VOID:
            return
        if self.row is not None and self.row["dot"] and "tip" in cls:
            self.slot = "value"
            self.row["value"].append(" / " if self.row["value"] else "")
            self.stack.append(("slot", tag))
            return
        if self.skip or tag in ("style", "title", "head") or "tip" in cls or "legend" in cls or "axis" in cls:
            self.skip += 1
            self.stack.append(("skip", tag))
            return
        kind = None
        if self.row is None and ("bar-row" in cls or "dot-row" in cls or "kpi" in cls):
            self.row, kind = {"label": [], "value": [], "dot": "dot-row" in cls}, "row"
        elif self.row is not None:
            if "bar-label" in cls or "l" in cls:
                self.slot, kind = "label", "slot"
            elif "bar-val" in cls or "dot-note" in cls or "v" in cls:
                self.slot, kind = "value", "slot"
            self.stack.append((kind, tag))
            return
        self.stack.append((kind, tag))
        if kind == "row":
            return
        if "badge" in cls:
            self.w(" ")
        if tag in ("h1", "h2", "h3", "h4"):
            self.w("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "summary":
            self.w("\n\n#### ")
        elif tag in ("ul", "ol"):
            self.lists.append(tag)
            self.w("\n")
        elif tag == "li":
            self.w("\n" + ("1. " if self.lists and self.lists[-1] == "ol" else "- "))
        elif tag == "table":
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.table.append([])
        elif tag in ("td", "th") and self.table is not None:
            self.cell = []
        elif tag in ("b", "strong"):
            self.w("**")
        elif tag == "code":
            self.w("`")
        elif tag in self.BLOCK:
            self.w("\n\n")

    def close_bold(self):
        # 日本語の文中で「**…。**相」は GitHub で太字にならないので、句読点を ** の外に出す
        buf = self.row[self.slot] if (self.row is not None and self.slot) else (self.cell if self.cell is not None else self.out)
        text = "".join(buf)
        tail = ""
        while text and text[-1] in self.PUNCT:
            tail, text = text[-1] + tail, text[:-1]
        buf[:] = [text + "**" + tail]

    def handle_endtag(self, tag):
        if tag in self.VOID or not self.stack:
            return
        kind, t = self.stack.pop()
        if kind == "skip":
            self.skip -= 1
            return
        if kind == "slot":
            self.slot = None
            return
        if kind == "row":
            label = " ".join("".join(self.row["label"]).split())
            value = " ".join("".join(self.row["value"]).split())
            if self.row["dot"]:  # ツールチップの「モデル名 正解時: 0.96」からモデル名を除く
                value = value.replace(label + " ", "")
            self.row = None
            self.w("\n- " + label + (":" + value if value else ""))
            return
        if self.row is not None:
            return
        if tag in ("b", "strong"):
            self.close_bold()
        elif tag == "code":
            self.w("`")
        elif tag in ("ul", "ol"):
            self.lists.pop()
            self.w("\n")
        elif tag in ("td", "th") and self.cell is not None:
            self.table[-1].append(" ".join("".join(self.cell).split()).replace("|", "\\|"))
            self.cell = None
        elif tag == "table" and self.table is not None:
            rows = [r for r in self.table if r]
            self.table = None
            if rows:
                n = max(len(r) for r in rows)
                rows = [r + [""] * (n - len(r)) for r in rows]
                lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * n]
                lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
                self.w("\n\n" + "\n".join(lines) + "\n\n")
        elif tag in self.BLOCK or tag in ("h1", "h2", "h3", "h4", "summary"):
            self.w("\n")

    def handle_data(self, data):
        if self.skip:
            return
        self.w(" ".join(data.split()) if data.strip() else (" " if data else ""))


conv = ToMarkdown()
conv.feed(HTML)
md = "".join(conv.out)
md = "\n".join(line.rstrip() for line in md.splitlines())
while "\n\n\n" in md:
    md = md.replace("\n\n\n", "\n\n")
md = ("<!-- eval/make_report.py で 比較結果.html から自動生成。手で編集しない -->\n"
      + md.strip() + "\n")
out_md = os.path.join(ROOT, "比較結果.md")
open(out_md, "w", encoding="utf-8").write(md)
print("saved", out_md)
