"""手続の詳細URL(練馬区公式サイト)の本文を取得して data/pages/ に保存する。
- robots.txt を確認し、許可された URL だけを 2 秒間隔で取得する
- 本文テキストは data/pages/<id>.txt(git 管理外)。取得結果の一覧は data/pages_manifest.json(git 管理)
- 取得済みはスキップするので、中断しても再実行で続きから取れる
使い方: /usr/bin/python3 -I eval/fetch_pages.py
"""
import csv
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, CSV_PATH  # noqa: E402

PAGES = os.path.join(ROOT, "data", "pages")
MANIFEST = os.path.join(ROOT, "data", "pages_manifest.json")
UA = "Mozilla/5.0 (compatible; procedure-eval/0.1; research on public procedure data)"
INTERVAL = 2.0


def page_id(url):
    return hashlib.sha1(url.encode()).hexdigest()[:12]


def extract(raw):
    s = raw[raw.find("<h1"):] if "<h1" in raw else raw
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", s, flags=re.S)
    t = html.unescape(re.sub(r"<[^>]+>", "\n", s))
    t = "\n".join(x.strip() for x in t.splitlines() if x.strip())
    t = t.split("\nお問い合わせ\n")[0]  # 末尾の問い合わせ先・関連リンク以降を落とす
    t = re.sub(r"\n現在のページ\n.*?\nページ番号：", "\nページ番号：", t, count=1, flags=re.S)  # パンくず
    return t[:8000]


def main():
    rows = list(csv.DictReader(open(CSV_PATH, encoding="utf-8")))
    urls = sorted({r["URL"].split(",")[0].strip() for r in rows if r["URL"].strip()})
    rp = urllib.robotparser.RobotFileParser("https://www.city.nerima.tokyo.jp/robots.txt")
    rp.read()
    os.makedirs(PAGES, exist_ok=True)
    manifest = json.load(open(MANIFEST, encoding="utf-8")) if os.path.exists(MANIFEST) else {}
    todo = [u for u in urls if manifest.get(u, {}).get("status") != 200]
    print(f"URL {len(urls)} 件、取得対象 {len(todo)} 件", flush=True)
    for n, u in enumerate(todo, 1):
        if not rp.can_fetch(UA, u):
            manifest[u] = {"status": "robots_disallow"}
            continue
        rec = {"id": page_id(u), "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        try:
            req = urllib.request.Request(u, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read().decode("utf-8", errors="replace")
                rec.update(status=r.status, final_url=r.geturl())
            text = extract(raw)
            open(os.path.join(PAGES, rec["id"] + ".txt"), "w", encoding="utf-8").write(text)
            rec["chars"] = len(text)
            rec["title"] = text.splitlines()[0] if text else ""
        except urllib.error.HTTPError as e:
            rec["status"] = e.code
        except Exception as e:  # noqa: BLE001
            rec["status"] = f"error: {type(e).__name__}"
        manifest[u] = rec
        print(f"  {n}/{len(todo)} {rec['status']} {u[len('https://www.city.nerima.tokyo.jp'):][:60]} {rec.get('title', '')[:30]}", flush=True)
        json.dump(manifest, open(MANIFEST, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        time.sleep(INTERVAL)
    ok = sum(1 for v in manifest.values() if v.get("status") == 200)
    print(f"完了: 取得成功 {ok}/{len(urls)}")


if __name__ == "__main__":
    main()
