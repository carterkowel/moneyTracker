"""
The eating-out score API, for a desk gadget or anything else on your network.

    python src/api.py

Then GET http://<this computer>:8051/api/spending-score with your key in an
X-API-Key header returns, for example:

    {"score":5,"label":"A bit over","period":"2026-11","spent":463.0,"target":400.0,
     "prev_score":4,"streak":0,"so_far":180.0,"as_of":"2026-12-12","import_due":false,
     "rides":77.0}

core/score.py explains the score and each field. It runs apart from the app and serves only
the score, so the app itself, which has no login, can stay on this computer
alone (127.0.0.1). It reads your data and can't change it.

Settings, in .env:
    MONEYTRACKER_API_KEY   required: a long random string, which the gadget sends
    MONEYTRACKER_API_HOST  default 0.0.0.0, every network this computer is on
    MONEYTRACKER_API_PORT  default 8051

Requests are plain HTTP, so anyone on the same network who can watch traffic
could read the key and the score. Use it on a network you trust.
"""
import hmac
import json
import os
import sqlite3
import sys

import flask

from config import settings
from core import score

MIN_KEY_LENGTH = 16


def create_app(key):
    app = flask.Flask(__name__)

    @app.get("/api/spending-score")
    def spending_score():
        given = flask.request.headers.get("X-API-Key", "")
        if not hmac.compare_digest(given.encode(), key.encode()):
            return _json({"error": "bad key"}, 401)
        try:
            return _json(score.for_api(settings.DB_PATH))
        except sqlite3.Error:
            return _json({"score": None, "label": score.load_config()["no_data_label"]})

    return app


def _json(body, status=200):
    response = flask.Response(json.dumps(body, separators=(",", ":")), status, mimetype="application/json")
    response.headers["Cache-Control"] = "no-store"
    return response


def main():
    if settings.DEMO_MODE:
        sys.exit("The spending score API serves your own data, so it doesn't run in demo mode.")
    key = os.getenv("MONEYTRACKER_API_KEY", "")
    if len(key) < MIN_KEY_LENGTH:
        sys.exit(f"Set MONEYTRACKER_API_KEY in .env to a random string of at least {MIN_KEY_LENGTH} characters. "
                 "To make one: python -c \"import secrets; print(secrets.token_urlsafe(24))\"")
    host = os.getenv("MONEYTRACKER_API_HOST", "0.0.0.0")
    port = int(os.getenv("MONEYTRACKER_API_PORT", "8051"))
    print(f"[moneyTracker] Serving the spending score at http://{host}:{port}/api/spending-score")
    create_app(key).run(host=host, port=port)


if __name__ == "__main__":
    main()
