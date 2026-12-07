"""クラウドの System One 系 API へのアダプタ。common.build_choice_request の共通形式を各社のリクエストに変換する。

未検証(2026-12-07 時点で API キー未設定)。仕様は CLAUDE.md の「プロバイダごとの差分」に基づく。
キーは環境変数から読む: GEMINI_API_KEY / CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_AUTH_TOKEN / TYPESAFE_API_KEY
"""
import json
import os
import urllib.request


def _post(url, body, headers):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def call_gemini(req):
    # 状態の項目名は state ではなく input
    body = {"model": "gemini-decision-1", "input": req["state"], "questions": req["questions"]}
    return _post("https://generativelanguage.googleapis.com/v1beta/decisions", body,
                 {"x-goog-api-key": os.environ["GEMINI_API_KEY"]})


def call_clef(req, model="clef"):
    acct = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    body = {"model": model, "state": req["state"], "questions": req["questions"]}
    r = _post(f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/@cf/cloudflare/clef", body,
              {"Authorization": f"Bearer {os.environ['CLOUDFLARE_AUTH_TOKEN']}"})
    return r.get("result", r)  # REST は {result: ...} で包まれる想定(要確認)


def call_jev(req):
    body = {"model": "jev-latest", "state": req["state"], "questions": req["questions"]}
    return _post("https://api.typesafe.ai/v1/systemone", body,
                 {"Authorization": f"Bearer {os.environ['TYPESAFE_API_KEY']}"})


PROVIDERS = {"gemini": call_gemini, "clef": call_clef, "jev": call_jev}
