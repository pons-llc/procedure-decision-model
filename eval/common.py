"""手続データの読み込み、System One 共通形式の質問組み立て、評価指標。標準ライブラリのみ。"""
import csv
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_PATH = os.path.join(ROOT, "data", "tetuzuki.utf8.csv")
USECASES_PATH = os.path.join(ROOT, "data", "procedure_ai_search", "preprocess", "usecases.json")
TESTSET_PATH = os.path.join(ROOT, "eval", "testset.json")
NONE_ID = "none"


def clean(s):
    return " ".join((s or "").split())


def load_procedures():
    """[{id: 'p026', idx, title, dept, purpose, notes, usecases}]"""
    usecases = json.load(open(USECASES_PATH, encoding="utf-8"))
    rows = list(csv.DictReader(open(CSV_PATH, encoding="utf-8")))
    procs = []
    for i, r in enumerate(rows):
        key = f"{r['手続名称']}|{r['担当課']}"  # usecases.json のキーは改行込みの生の名称
        procs.append({
            "id": f"p{i:03d}", "idx": i,
            "title": clean(r["手続名称"]), "dept": clean(r["担当課"]),
            "purpose": clean(r["用途"]), "notes": clean(r["留意事項"]),
            "usecases": usecases.get(key, []),
        })
    return procs


def load_testset():
    return json.load(open(TESTSET_PATH, encoding="utf-8"))["items"]


DESC = None  # enable_desc() で data/descriptions.json を読み込むと、選択肢の説明に要約を足す
DESC_FIELDS = [("対象者", "対象"), ("必要になる場面", "必要な場面"), ("主な条件", "条件"), ("期限", "期限")]


def enable_desc():
    global DESC
    DESC = load_descriptions()


def load_descriptions():
    """手続の説明(区のページの要約)。本体 data/descriptions.json は公開リポジトリに含めないので、
    ないときは3件だけの見本 data/descriptions.example.json を読む(作り方は README)。"""
    path = os.path.join(ROOT, "data", "descriptions.json")
    if not os.path.exists(path):
        import sys
        print("注意: data/descriptions.json がないので、見本(descriptions.example.json、3件)を使います。"
              "説明ありの検証を再現するには README の手順で作ってください", file=sys.stderr)
        path = os.path.join(ROOT, "data", "descriptions.example.json")
    return json.load(open(path, encoding="utf-8"))


def option_text(p, max_len=90):
    t = f"{p['title']}({p['dept'] or '担当課不明'}):{p['purpose']}"
    if DESC is None:
        return t[:max_len]
    d = DESC.get(p["id"], {})
    extra = " ".join(f"{lab}:{d[k]}" for k, lab in DESC_FIELDS if d.get(k))
    return (t[:90] + (" " + extra if extra else ""))[:260]


def build_choice_request(query, candidates):
    """System One 共通形式の state / questions。プロバイダ別の差分は providers.py で吸収する。"""
    criteria = {p["id"]: option_text(p) for p in candidates}
    criteria[NONE_ID] = "上のどの手続にも当てはまらない、または練馬区の手続ではない"
    return {
        "state": f"練馬区の窓口に寄せられた住民の相談:\n{query}",
        "questions": {
            "procedure": {
                "type": "choice",
                "instructions": "この相談に対して、住民が行うべき練馬区の手続として最も適切なものはどれか。",
                "criteria": criteria,
            }
        },
    }


# 対象者・ライフイベントのタグ(元アプリ procedure_ai_search の tags.json と同じ定義)
TAGS = {
    "children": "子どもがいる(子育て・育児・就学・出産・保育・乳幼児など、子ども全般に関わる)",
    "single-parent": "ひとり親(母子・父子家庭)",
    "elderly": "高齢・介護(高齢者本人、または介護する家族)",
    "disability": "障害がある(身体・知的・精神障害のある方、またはその家族)",
    "marriage": "結婚(婚姻届・氏名変更・住所変更など結婚に伴う)",
    "pregnancy": "妊娠(妊娠届・母子手帳・妊婦健診など妊娠中)",
    "childbirth": "出産(出生届・児童手当・乳幼児医療など出産後)",
    "moving": "引っ越し(転入・転出・転居など住所変更に伴う)",
    "death": "死亡(死亡届・相続・年金停止など死亡に伴う)",
}
EVENT_TAGS = ["childbirth", "death", "moving", "marriage", "pregnancy"]  # 候補を足すのに使うライフイベントのタグ
TAGS_PATH = os.path.join(ROOT, "data", "procedure_ai_search", "preprocess", "tags.json")


def load_proc_tags():
    """{行番号: [tag, ...]}。tags.json のキーは「手続名称|担当課」(改行込みの生の値)。"""
    tags = json.load(open(TAGS_PATH, encoding="utf-8"))
    rows = list(csv.DictReader(open(CSV_PATH, encoding="utf-8")))
    return {i: tags.get(f"{r['手続名称']}|{r['担当課']}", []) for i, r in enumerate(rows)}


def build_tag_request(query):
    """相談がどの対象者・ライフイベントに当てはまるかを、タグごとの noul で問う。"""
    return {
        "state": f"練馬区の窓口に寄せられた住民の相談:\n{query}",
        "questions": {f"tag_{t.replace('-', '_')}": {"type": "noul", "instructions": f"この相談者は「{d}」に当てはまる。"}
                      for t, d in TAGS.items()},
    }


def tag_from_qid(qid):
    return qid[4:].replace("_", "-")


def expand_candidates(retrieved_idx, detected_tags, proc_tags):
    """検索候補に、判定したタグが付いた手続を加える(絞り込みには使わない)。"""
    extra = [i for i, ts in proc_tags.items() if set(ts) & set(detected_tags) and i not in retrieved_idx]
    return list(retrieved_idx) + extra


def build_noul_candidates_request(query, candidates):
    """複数手続の抽出用: 候補ごとに「この手続は必要か」を noul で問う。"""
    return {
        "state": f"練馬区の窓口に寄せられた住民の相談:\n{query}",
        "questions": {p["id"]: {"type": "noul",
                                "instructions": f"この相談者は、練馬区の手続「{option_text(p)}」を行う必要がある。"}
                      for p in candidates},
    }


def multi_metrics(rows, procs_count=None):
    """rows: [{required, acceptable, selected(idx list), probs{idx: p}}]。acceptable は誤検出として数えない。"""
    req_hit = sum(len(set(r["required"]) & set(r["selected"])) for r in rows)
    req_all = sum(len(r["required"]) for r in rows)
    sel_all = sum(len(r["selected"]) for r in rows)
    sel_ok = sum(len(set(r["selected"]) & (set(r["required"]) | set(r["acceptable"]))) for r in rows)
    ng_p = [p for r in rows for i, p in r["probs"].items() if int(i) not in set(r["required"]) | set(r["acceptable"])]
    return {
        "必須の再現率": round(req_hit / req_all, 3),
        "出力の適合率": round(sel_ok / sel_all, 3) if sel_all else None,
        "出力件数(平均)": round(sel_all / len(rows), 1),
        "必須の P(yes) 平均": round(sum(p for r in rows for i, p in r["probs"].items() if int(i) in r["required"]) / req_all, 3),
        "正解外の P(yes) 平均": round(sum(ng_p) / len(ng_p), 3) if ng_p else None,
        "正解外で P(yes)>=0.5 の件数": sum(1 for p in ng_p if p >= 0.5),
    }


def is_correct(choice_id, gold_idx):
    if not gold_idx:
        return choice_id == NONE_ID
    return choice_id != NONE_ID and int(choice_id[1:]) in gold_idx
