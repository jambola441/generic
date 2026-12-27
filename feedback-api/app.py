import json
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone

import requests
from flask import Flask, jsonify, request

app = Flask(__name__)

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "tiles")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
FEEDBACK_OBJECT_PATH = os.environ.get("FEEDBACK_OBJECT_PATH", "3d-showcase/feedback.json")

ALLOWED_ORIGINS = {
    "https://generic.tech",
    "https://www.generic.tech",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
}

VALID_CATEGORIES = {"fix", "polish", "request", "general"}
VALID_PRIORITIES = {"normal", "high"}
VALID_STATUSES = {"open", "in_progress", "fixed", "wontfix"}

_write_lock = threading.Lock()
_rate_buckets = defaultdict(deque)
RATE_LIMIT_MAX = 30
RATE_LIMIT_WINDOW_S = 60


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _check_rate_limit(ip: str) -> bool:
    now = time.time()
    q = _rate_buckets[ip]
    while q and now - q[0] > RATE_LIMIT_WINDOW_S:
        q.popleft()
    if len(q) >= RATE_LIMIT_MAX:
        return False
    q.append(now)
    return True


@app.after_request
def add_cors_headers(resp):
    origin = request.headers.get("Origin", "")
    if origin in ALLOWED_ORIGINS or origin.startswith("http://localhost:") or origin.startswith("http://127.0.0.1:"):
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
    else:
        resp.headers["Access-Control-Allow-Origin"] = "https://generic.tech"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _public_url() -> str:
    return f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_BUCKET}/{FEEDBACK_OBJECT_PATH}"


def _auth_object_url() -> str:
    return f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_BUCKET}/{FEEDBACK_OBJECT_PATH}"


def _headers(content_type: str | None = None) -> dict:
    h = {
        "Authorization": f"Bearer {SUPABASE_SECRET_KEY}",
        "apikey": SUPABASE_SECRET_KEY,
    }
    if content_type:
        h["Content-Type"] = content_type
    return h


def load_store() -> dict:
    if not SUPABASE_URL or not SUPABASE_SECRET_KEY:
        raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SECRET_KEY")
    # Fetch directly via authenticated Storage API (bypasses CDN edge caching)
    r = requests.get(_auth_object_url(), headers=_headers(), timeout=15)
    if r.status_code == 404 or r.status_code == 400:
        return {"version": 1, "updated_at": _now_iso(), "items": []}
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return {"version": 1, "updated_at": _now_iso(), "items": []}
    return data


def save_store(data: dict) -> None:
    data["version"] = 1
    data["updated_at"] = _now_iso()
    payload = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
    h = _headers("application/json")
    h["x-upsert"] = "true"
    h["cache-control"] = "max-age=0"
    r = requests.post(_auth_object_url(), headers=h, data=payload, timeout=15)
    r.raise_for_status()


@app.route("/healthz", methods=["GET", "OPTIONS"])
def healthz():
    if request.method == "OPTIONS":
        return ("", 204)
    return jsonify({"ok": True, "ts": _now_iso()})


@app.route("/api/feedback", methods=["GET", "POST", "OPTIONS"])
def feedback_collection():
    if request.method == "OPTIONS":
        return ("", 204)

    if request.method == "GET":
        try:
            return jsonify(load_store())
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()
    if not _check_rate_limit(ip):
        return jsonify({"error": "Rate limit exceeded; try again shortly."}), 429

    body = request.get_json(silent=True) or {}
    note = str(body.get("note", "")).strip()
    if not note:
        return jsonify({"error": "Feedback note cannot be empty."}), 400
    if len(note) > 2000:
        return jsonify({"error": "Feedback note exceeds 2000 character limit."}), 400

    asset = str(body.get("asset", "general")).strip()[:120] or "general"
    asset_title = str(body.get("asset_title", "")).strip()[:160] or (
        "General / All Assets" if asset == "general" else asset
    )
    category = str(body.get("category", "fix")).strip().lower()
    if category not in VALID_CATEGORIES:
        category = "fix"
    priority = str(body.get("priority", "normal")).strip().lower()
    if priority not in VALID_PRIORITIES:
        priority = "normal"

    now = _now_iso()
    item = {
        "id": f"fb_{int(time.time())}_{secrets.token_hex(3)}",
        "asset": asset,
        "asset_title": asset_title,
        "category": category,
        "priority": priority,
        "note": note,
        "status": "open",
        "created_at": now,
        "updated_at": now,
        "agent_reply": "",
        "opus_seen": False,
    }

    with _write_lock:
        try:
            store = load_store()
            store["items"].insert(0, item)
            # Cap history at 500 entries to keep payload snappy
            store["items"] = store["items"][:500]
            save_store(store)
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    return jsonify({"item": item, "store": store}), 201


@app.route("/api/feedback/<item_id>", methods=["PATCH", "DELETE", "OPTIONS"])
def feedback_item(item_id: str):
    if request.method == "OPTIONS":
        return ("", 204)

    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()
    if not _check_rate_limit(ip):
        return jsonify({"error": "Rate limit exceeded; try again shortly."}), 429

    with _write_lock:
        try:
            store = load_store()
            items = store["items"]
            idx = next((i for i, x in enumerate(items) if x.get("id") == item_id), None)
            if idx is None:
                return jsonify({"error": "Feedback item not found."}), 404

            if request.method == "DELETE":
                removed = items.pop(idx)
                save_store(store)
                return jsonify({"deleted": removed["id"], "store": store})

            body = request.get_json(silent=True) or {}
            item = items[idx]
            if "note" in body:
                new_note = str(body["note"]).strip()
                if not new_note or len(new_note) > 2000:
                    return jsonify({"error": "Invalid note length."}), 400
                item["note"] = new_note
            if "status" in body:
                st = str(body["status"]).strip().lower()
                if st in VALID_STATUSES:
                    item["status"] = st
            if "priority" in body:
                pr = str(body["priority"]).strip().lower()
                if pr in VALID_PRIORITIES:
                    item["priority"] = pr
            if "category" in body:
                cat = str(body["category"]).strip().lower()
                if cat in VALID_CATEGORIES:
                    item["category"] = cat
            item["updated_at"] = _now_iso()
            save_store(store)
            return jsonify({"item": item, "store": store})
        except Exception as e:
            return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5055"))
    app.run(host="0.0.0.0", port=port)
