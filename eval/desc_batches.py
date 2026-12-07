"""手続の説明を充実させるための、要約バッチの作成と結果の統合。

  /usr/bin/python3 -I eval/desc_batches.py make [--n 8]   # data/desc_work/batch_XX.md を作る(ページ本文+対象手続)
  /usr/bin/python3 -I eval/desc_batches.py merge          # data/desc_work/out_XX.json を data/descriptions.json に統合

要約はサブエージェント(Haiku)が batch_XX.md を読んで out_XX.json に書く。テストセットは渡さない。
data/desc_work/ は git 管理外(ページ本文を含むため)。data/descriptions.json は要約のみで git 管理。
"""
import argparse
import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, CSV_PATH, load_procedures  # noqa: E402

WORK = os.path.join(ROOT, "data", "desc_work")
MANIFEST = os.path.join(ROOT, "data", "pages_manifest.json")
OUT = os.path.join(ROOT, "data", "descriptions.json")
FIELDS = ["対象者", "必要になる場面", "主な条件", "期限"]

INSTRUCTIONS = """# 手続の説明の要約

あなたは練馬区の手続情報を整理する担当です。下の各ページ本文(練馬区公式サイト)を読み、
「対象手続」に挙げた手続それぞれについて、次の4項目を日本語で書いてください。

- 対象者: 誰がこの手続をするか(例: 国民健康保険に加入している世帯主)
- 必要になる場面: どんなときにこの手続が必要になるか。きっかけになる出来事を具体的に(例: 出生したとき、区外から転入したとき)
- 主な条件: 所得制限・年齢・加入している保険など、対象になる条件
- 期限: 届出・申請の期限(例: 出生日から14日以内)

厳守すること:
- ページ本文に書かれていることだけを書く。一般知識や推測で補わない。書かれていなければ空文字 "" にする。
- 1つのページに複数の手続が載っている場合は、その手続に当てはまる部分だけを使う。
- ページが手続と無関係・取得失敗の場合は4項目すべて "" にし、note に理由を書く。
- 各項目は60字以内。全体で150字程度に収める。

出力: 指定されたパスに、次の形の JSON を1つだけ書く(手続IDごと)。
{"p026": {"対象者": "...", "必要になる場面": "...", "主な条件": "...", "期限": "...", "note": ""}, ...}
"""


def make(n):
    procs = load_procedures()
    rows = list(csv.DictReader(open(CSV_PATH, encoding="utf-8")))
    man = json.load(open(MANIFEST, encoding="utf-8"))
    by_url = {}
    for p, r in zip(procs, rows):
        u = r["URL"].split(",")[0].strip()
        by_url.setdefault(u, []).append(p)
    pages = sorted(by_url.items(), key=lambda kv: kv[0])
    os.makedirs(WORK, exist_ok=True)
    # 文字数でおおよそ均等に分ける
    sizes = []
    for u, _ in pages:
        m = man.get(u, {})
        sizes.append(m.get("chars", 0) + 300)
    target = sum(sizes) / n
    batches, cur, acc = [], [], 0
    for item, sz in zip(pages, sizes):
        cur.append(item)
        acc += sz
        if acc >= target and len(batches) < n - 1:
            batches.append(cur)
            cur, acc = [], 0
    if cur:
        batches.append(cur)
    for b, items in enumerate(batches):
        parts = [INSTRUCTIONS, f"\n出力先: data/desc_work/out_{b:02d}.json\n"]
        for u, ps in items:
            m = man.get(u, {})
            text = ""
            if m.get("status") == 200:
                text = open(os.path.join(ROOT, "data", "pages", m["id"] + ".txt"), encoding="utf-8").read()
            parts.append(f"\n---\n## ページ: {u}\n取得状態: {m.get('status', '未取得')}\n\n### 対象手続\n"
                         + "\n".join(f"- {p['id']}: {p['title']}({p['dept'] or '担当課不明'}) 用途: {p['purpose']}" for p in ps)
                         + f"\n\n### ページ本文\n{text or '(本文なし)'}\n")
        open(os.path.join(WORK, f"batch_{b:02d}.md"), "w", encoding="utf-8").write("".join(parts))
        print(f"batch_{b:02d}.md: ページ {len(items)} 件、手続 {sum(len(ps) for _, ps in items)} 件、{len(''.join(parts)):,} 文字")


def merge():
    procs = load_procedures()
    rows = list(csv.DictReader(open(CSV_PATH, encoding="utf-8")))
    man = json.load(open(MANIFEST, encoding="utf-8"))
    merged, missing = {}, []
    for f in sorted(os.listdir(WORK)):
        if f.startswith("out_") and f.endswith(".json"):
            merged.update(json.load(open(os.path.join(WORK, f), encoding="utf-8")))
    out = {}
    for p, r in zip(procs, rows):
        d = merged.get(p["id"])
        if d is None:
            missing.append(p["id"])
            continue
        u = r["URL"].split(",")[0].strip()
        out[p["id"]] = {**{k: (d.get(k) or "").strip() for k in FIELDS}, "note": d.get("note", ""),
                        "source_url": u, "fetched_at": man.get(u, {}).get("fetched_at")}
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    filled = sum(1 for v in out.values() if any(v[k] for k in FIELDS))
    print(f"統合: {len(out)} 件(何か書かれている {filled} 件)。欠落 {len(missing)} 件: {missing[:20]}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["make", "merge"])
    ap.add_argument("--n", type=int, default=8)
    a = ap.parse_args()
    make(a.n) if a.cmd == "make" else merge()
