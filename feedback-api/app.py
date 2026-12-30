import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from functools import wraps

import requests
from flask import Flask, jsonify, request

app = Flask(__name__)

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "3d-showcase-private")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
FEEDBACK_OBJECT_PATH = os.environ.get("FEEDBACK_OBJECT_PATH", "feedback.json")
CATALOG_OBJECT_PATH = os.environ.get("CATALOG_OBJECT_PATH", "catalog.json")
PERSONS_FEEDBACK_OBJECT_PATH = os.environ.get("PERSONS_FEEDBACK_OBJECT_PATH", "persons/feedback.json")
PERSONS_CATALOG_OBJECT_PATH = os.environ.get("PERSONS_CATALOG_OBJECT_PATH", "persons/catalog.json")

SHOWCASE_PASSWORD_HASH = os.environ.get("SHOWCASE_PASSWORD_HASH", "").strip()
SESSION_SECRET = os.environ.get("SESSION_SECRET", "").strip()
SESSION_TTL_S = int(os.environ.get("SESSION_TTL_S", str(14 * 24 * 3600)))  # 14 days

ALLOWED_ORIGINS = {
    "https://generic.tech",
    "https://www.generic.tech",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
}

VALID_CATEGORIES = {"fix", "polish", "request", "general"}
VALID_PRIORITIES = {"normal", "high"}
VALID_STATUSES = {"open", "in_progress", "fixed", "wontfix"}
SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,120}$")

_write_lock = threading.Lock()
_rate_buckets = defaultdict(deque)
_login_buckets = defaultdict(deque)
RATE_LIMIT_MAX = 60
RATE_LIMIT_WINDOW_S = 60
LOGIN_LIMIT_MAX = 12
LOGIN_LIMIT_WINDOW_S = 300


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _client_ip() -> str:
    return request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()


def _check_bucket(buckets: dict, key: str, limit: int, window_s: int) -> bool:
    now = time.time()
    q = buckets[key]
    while q and now - q[0] > window_s:
        q.popleft()
    if len(q) >= limit:
        return False
    q.append(now)
    return True


def _verify_password(candidate: str) -> bool:
    """Constant-time PBKDF2-HMAC-SHA256 password verification. Always fails closed if unset."""
    if not SHOWCASE_PASSWORD_HASH or not candidate:
        return False
    try:
        scheme, salt_hex, expected_hex = SHOWCASE_PASSWORD_HASH.split("$", 2)
        parts = scheme.split(":")
        if len(parts) != 3 or parts[0] != "pbkdf2" or parts[1] != "sha256":
            return False
        iters = int(parts[2])
        dk = hashlib.pbkdf2_hmac("sha256", candidate.encode("utf-8"), bytes.fromhex(salt_hex), iters)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def _issue_token() -> tuple[str, int]:
    if not SESSION_SECRET:
        raise RuntimeError("SESSION_SECRET not configured")
    exp = int(time.time()) + SESSION_TTL_S
    payload = json.dumps({"v": 1, "exp": exp, "jti": secrets.token_hex(8)}, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    sig = hmac.new(SESSION_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}", exp


def _verify_token(token: str) -> dict | None:
    if not SESSION_SECRET or not token or "." not in token:
        return None
    try:
        b64, sig = token.split(".", 1)
        expected = hmac.new(SESSION_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        pad = "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(b64 + pad).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return data
    except Exception:
        return None


def _extract_token() -> str:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get("g3d_session", "").strip()


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if request.method == "OPTIONS":
            return ("", 204)
        if not SHOWCASE_PASSWORD_HASH or not SESSION_SECRET:
            return jsonify({"error": "Server authentication not configured."}), 503
        tok_data = _verify_token(_extract_token())
        if not tok_data:
            return jsonify({"error": "Authentication required."}), 401
        return fn(*args, **kwargs)
    return wrapper


@app.after_request
def add_cors_headers(resp):
    origin = request.headers.get("Origin", "")
    if origin in ALLOWED_ORIGINS or origin.startswith("http://localhost:") or origin.startswith("http://127.0.0.1:"):
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
    else:
        resp.headers["Access-Control-Allow-Origin"] = "https://generic.tech"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _headers(content_type: str | None = None) -> dict:
    h = {
        "Authorization": f"Bearer {SUPABASE_SECRET_KEY}",
        "apikey": SUPABASE_SECRET_KEY,
    }
    if content_type:
        h["Content-Type"] = content_type
    return h


def _auth_object_url(obj_path: str) -> str:
    return f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_BUCKET}/{obj_path.lstrip('/')}"


def _load_json_object(obj_path: str, default: dict) -> dict:
    if not SUPABASE_URL or not SUPABASE_SECRET_KEY:
        raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SECRET_KEY")
    r = requests.get(_auth_object_url(obj_path), headers=_headers(), timeout=15)
    if r.status_code in (400, 404):
        return default
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, dict) else default


def _save_json_object(obj_path: str, data: dict) -> None:
    payload = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
    h = _headers("application/json")
    h["x-upsert"] = "true"
    h["cache-control"] = "max-age=0"
    r = requests.post(_auth_object_url(obj_path), headers=h, data=payload, timeout=15)
    r.raise_for_status()


def _sign_paths(paths: list[str], expires_in: int = 3600) -> dict[str, str]:
    """Batch-signs private Supabase Storage object paths into full HTTPS signed URLs."""
    clean = [p.lstrip("/") for p in dict.fromkeys(paths) if p]
    if not clean:
        return {}
    url = f"{SUPABASE_URL}/storage/v1/object/sign/{SUPABASE_BUCKET}"
    out = {}
    for i in range(0, len(clean), 100):
        chunk = clean[i:i + 100]
        r = requests.post(
            url,
            headers=_headers("application/json"),
            json={"expiresIn": expires_in, "paths": chunk},
            timeout=25,
        )
        r.raise_for_status()
        for entry in r.json():
            p = entry.get("path")
            su = entry.get("signedURL") or entry.get("signedUrl")
            if p and su:
                if su.startswith("http://") or su.startswith("https://"):
                    out[p] = su
                elif su.startswith("/storage/v1"):
                    out[p] = f"{SUPABASE_URL}{su}"
                else:
                    out[p] = f"{SUPABASE_URL}/storage/v1{su if su.startswith('/') else '/' + su}"
    return out


def load_store(obj_path: str = FEEDBACK_OBJECT_PATH) -> dict:
    data = _load_json_object(obj_path, {"version": 1, "updated_at": _now_iso(), "items": []})
    if not isinstance(data.get("items"), list):
        return {"version": 1, "updated_at": _now_iso(), "items": []}
    return data


def save_store(data: dict, obj_path: str = FEEDBACK_OBJECT_PATH) -> None:
    data["version"] = 1
    data["updated_at"] = _now_iso()
    _save_json_object(obj_path, data)


def load_catalog(obj_path: str = CATALOG_OBJECT_PATH) -> dict:
    data = _load_json_object(obj_path, {"version": 1, "count": 0, "items": []})
    if not isinstance(data.get("items"), list):
        return {"version": 1, "count": 0, "items": []}
    return data


@app.route("/healthz", methods=["GET", "OPTIONS"])
def healthz():
    if request.method == "OPTIONS":
        return ("", 204)
    return jsonify({"ok": True, "auth_enabled": bool(SHOWCASE_PASSWORD_HASH and SESSION_SECRET), "ts": _now_iso()})


@app.route("/api/login", methods=["POST", "OPTIONS"])
def api_login():
    if request.method == "OPTIONS":
        return ("", 204)
    if not SHOWCASE_PASSWORD_HASH or not SESSION_SECRET:
        return jsonify({"error": "Server authentication not configured."}), 503

    ip = _client_ip()
    if not _check_bucket(_login_buckets, ip, LOGIN_LIMIT_MAX, LOGIN_LIMIT_WINDOW_S):
        return jsonify({"error": "Too many login attempts. Please wait a few minutes."}), 429

    body = request.get_json(silent=True) or {}
    password = str(body.get("password", ""))
    if not _verify_password(password):
        time.sleep(0.35)
        return jsonify({"error": "Incorrect password."}), 401

    token, exp = _issue_token()
    return jsonify({"ok": True, "token": token, "expires_at": exp})


@app.route("/api/me", methods=["GET", "OPTIONS"])
@require_auth
def api_me():
    data = _verify_token(_extract_token())
    return jsonify({"authenticated": True, "expires_at": data["exp"]})


@app.route("/api/catalog", methods=["GET", "OPTIONS"])
@require_auth
def api_catalog():
    try:
        cat = load_catalog()
        items = cat.get("items", [])
        thumb_paths = [it.get("thumb", "") for it in items if it.get("thumb")]
        signed = _sign_paths(thumb_paths, expires_in=3600)
        enriched = []
        for it in items:
            row = {
                "slug": it.get("slug", ""),
                "title": it.get("title", ""),
                "viewer_title": it.get("viewer_title", it.get("title", "")),
                "badge": it.get("badge", ""),
                "size_tag": it.get("size_tag", ""),
                "max_dim_m": it.get("max_dim_m"),
                "scale_class": it.get("scale_class", ""),
                "desc": it.get("desc", ""),
                "specs": it.get("specs", []),
                "version": it.get("version", ""),
                "thumb_url": signed.get(it.get("thumb", "").lstrip("/"), ""),
            }
            enriched.append(row)
        return jsonify({"count": len(enriched), "items": enriched, "atomicization": cat.get("atomicization"), "expires_in": 3600})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/model-url/<slug>", methods=["GET", "OPTIONS"])
@require_auth
def api_model_url(slug: str):
    if not SLUG_RE.fullmatch(slug):
        return jsonify({"error": "Invalid asset slug."}), 400
    try:
        cat = load_catalog()
        item = next((x for x in cat.get("items", []) if x.get("slug") == slug), None)
        model_path = (item.get("model") if item else None) or f"models/{slug}.glb"
        signed = _sign_paths([model_path], expires_in=1800)
        url = signed.get(model_path.lstrip("/"))
        if not url:
            return jsonify({"error": "Model file not found in private storage."}), 404
        return jsonify({
            "slug": slug,
            "title": (item.get("title") if item else slug),
            "viewer_title": (item.get("viewer_title") if item else slug),
            "model_url": url,
            "version": (item.get("version") if item else ""),
            "expires_in": 1800,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/audit/<slug>", methods=["GET", "OPTIONS"])
@require_auth
def api_audit(slug: str):
    if not SLUG_RE.fullmatch(slug):
        return jsonify({"error": "Invalid asset slug."}), 400
    try:
        cat = load_catalog()
        items = cat.get("items", [])
        item = next((x for x in items if x.get("slug") == slug), None)
        if not item:
            return jsonify({"error": "Asset not found."}), 404
        rr_paths = item.get("audit_realrefs", [])
        rr_meta = item.get("audit_realref_meta", [])
        sh_paths = item.get("audit_sheets", [])
        signed = _sign_paths(rr_paths + sh_paths, expires_in=3600)
        realrefs_signed = [signed[p.lstrip("/")] for p in rr_paths if p.lstrip("/") in signed]
        realref_items = []
        for idx, p in enumerate(rr_paths):
            sp = signed.get(p.lstrip("/"))
            if not sp:
                continue
            m = rr_meta[idx] if isinstance(rr_meta, list) and idx < len(rr_meta) and isinstance(rr_meta[idx], dict) else {}
            realref_items.append({
                "url": sp,
                "role": m.get("role", ""),
                "caption": m.get("caption", ""),
                "source": m.get("source", ""),
                "author": m.get("author", ""),
                "license": m.get("license", ""),
                "page_url": m.get("page_url", ""),
                "cropped": bool(m.get("cropped", False)),
            })
        return jsonify({
            "slug": slug,
            "title": item.get("title", slug),
            "viewer_title": item.get("viewer_title", item.get("title", slug)),
            "audit_meta": item.get("audit_meta", ""),
            "badge": item.get("badge", ""),
            "size_tag": item.get("size_tag", ""),
            "specs": item.get("specs", []),
            "desc": item.get("desc", ""),
            "total_assets": len(items),
            "realrefs": realrefs_signed,
            "realref_items": realref_items,
            "sheets": [signed[p.lstrip("/")] for p in sh_paths if p.lstrip("/") in signed],
            "expires_in": 3600,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/assembly/<name>", methods=["GET", "OPTIONS"])
@require_auth
def api_assembly(name: str):
    if not SLUG_RE.fullmatch(name):
        return jsonify({"error": "Invalid assembly name."}), 400
    try:
        manifest = _load_json_object(f"assemblies/{name}_assembly.json", {})
        if not manifest or not isinstance(manifest.get("parts"), list):
            return jsonify({"error": "Assembly manifest not found."}), 404
        cat = load_catalog()
        by_slug = {it.get("slug"): it for it in cat.get("items", []) if it.get("slug")}
        paths = []
        for p in manifest["parts"]:
            slug = p.get("slug", "")
            it = by_slug.get(slug, {})
            mp = (it.get("model") or f"models/{slug}.glb").lstrip("/")
            p["_model_path"] = mp
            paths.append(mp)
        signed = _sign_paths(paths, expires_in=3600)
        enriched_parts = []
        for p in manifest["parts"]:
            slug = p.get("slug", "")
            it = by_slug.get(slug, {})
            mp = p.pop("_model_path", f"models/{slug}.glb")
            row = dict(p)
            row["title"] = it.get("title", slug)
            row["viewer_title"] = it.get("viewer_title", row["title"])
            row["badge"] = it.get("badge", "")
            row["size_tag"] = it.get("size_tag", "")
            row["model_url"] = signed.get(mp, "")
            enriched_parts.append(row)
        out = dict(manifest)
        out["parts"] = enriched_parts
        out["expires_in"] = 3600
        return jsonify(out)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/feedback", methods=["GET", "POST", "OPTIONS"])
@require_auth
def feedback_collection():
    if request.method == "GET":
        try:
            return jsonify(load_store())
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    ip = _client_ip()
    if not _check_bucket(_rate_buckets, ip, RATE_LIMIT_MAX, RATE_LIMIT_WINDOW_S):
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
            store["items"] = store["items"][:500]
            save_store(store)
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    return jsonify({"item": item, "store": store}), 201


@app.route("/api/feedback/<item_id>", methods=["PATCH", "DELETE", "OPTIONS"])
@require_auth
def feedback_item(item_id: str):
    ip = _client_ip()
    if not _check_bucket(_rate_buckets, ip, RATE_LIMIT_MAX, RATE_LIMIT_WINDOW_S):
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


# ---------------- Isolated /3d/persons Showcase Endpoints ----------------

@app.route("/api/persons/catalog", methods=["GET", "OPTIONS"])
@require_auth
def api_persons_catalog():
    try:
        cat = load_catalog(PERSONS_CATALOG_OBJECT_PATH)
        items = cat.get("items", [])
        thumb_paths = [it.get("thumb", "") for it in items if it.get("thumb")]
        signed = _sign_paths(thumb_paths, expires_in=3600)
        enriched = []
        for it in items:
            row = {
                "slug": it.get("slug", ""),
                "title": it.get("title", ""),
                "viewer_title": it.get("viewer_title", it.get("title", "")),
                "badge": it.get("badge", ""),
                "base_source": it.get("base_source", ""),
                "size_tag": it.get("size_tag", ""),
                "max_dim_m": it.get("max_dim_m"),
                "scale_class": it.get("scale_class", ""),
                "desc": it.get("desc", ""),
                "specs": it.get("specs", []),
                "rig": it.get("rig", ""),
                "anims": it.get("anims", []),
                "facs_count": it.get("facs_count", 0),
                "version": it.get("version", ""),
                "thumb_url": signed.get(it.get("thumb", "").lstrip("/"), ""),
            }
            enriched.append(row)
        return jsonify({"count": len(enriched), "items": enriched, "atomicization": cat.get("atomicization"), "expires_in": 3600})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/persons/model-url/<slug>", methods=["GET", "OPTIONS"])
@require_auth
def api_persons_model_url(slug: str):
    if not SLUG_RE.fullmatch(slug):
        return jsonify({"error": "Invalid asset slug."}), 400
    try:
        cat = load_catalog(PERSONS_CATALOG_OBJECT_PATH)
        item = next((x for x in cat.get("items", []) if x.get("slug") == slug), None)
        model_path = (item.get("model") if item else None) or f"persons/models/{slug}.glb"
        signed = _sign_paths([model_path], expires_in=1800)
        url = signed.get(model_path.lstrip("/"))
        if not url:
            return jsonify({"error": "Person model not found in private storage."}), 404
        return jsonify({
            "slug": slug,
            "title": (item.get("title") if item else slug),
            "viewer_title": (item.get("viewer_title") if item else slug),
            "model_url": url,
            "version": (item.get("version") if item else ""),
            "expires_in": 1800,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/persons/audit/<slug>", methods=["GET", "OPTIONS"])
@require_auth
def api_persons_audit(slug: str):
    if not SLUG_RE.fullmatch(slug):
        return jsonify({"error": "Invalid asset slug."}), 400
    try:
        cat = load_catalog(PERSONS_CATALOG_OBJECT_PATH)
        items = cat.get("items", [])
        item = next((x for x in items if x.get("slug") == slug), None)
        if not item:
            return jsonify({"error": "Person asset not found."}), 404
        rr_paths = item.get("audit_realrefs", [])
        sh_paths = item.get("audit_sheets", [])
        signed = _sign_paths(rr_paths + sh_paths, expires_in=3600)
        return jsonify({
            "slug": slug,
            "title": item.get("title", slug),
            "viewer_title": item.get("viewer_title", item.get("title", slug)),
            "audit_meta": item.get("audit_meta", ""),
            "badge": item.get("badge", ""),
            "base_source": item.get("base_source", ""),
            "size_tag": item.get("size_tag", ""),
            "specs": item.get("specs", []),
            "desc": item.get("desc", ""),
            "total_assets": len(items),
            "realrefs": [signed[p.lstrip("/")] for p in rr_paths if p.lstrip("/") in signed],
            "sheets": [signed[p.lstrip("/")] for p in sh_paths if p.lstrip("/") in signed],
            "expires_in": 3600,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/persons/feedback", methods=["GET", "POST", "OPTIONS"])
@require_auth
def persons_feedback_collection():
    if request.method == "GET":
        try:
            return jsonify(load_store(PERSONS_FEEDBACK_OBJECT_PATH))
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    ip = _client_ip()
    if not _check_bucket(_rate_buckets, ip, RATE_LIMIT_MAX, RATE_LIMIT_WINDOW_S):
        return jsonify({"error": "Rate limit exceeded; try again shortly."}), 429

    body = request.get_json(silent=True) or {}
    note = str(body.get("note", "")).strip()
    if not note:
        return jsonify({"error": "Feedback note cannot be empty."}), 400
    if len(note) > 2000:
        return jsonify({"error": "Feedback note exceeds 2000 character limit."}), 400

    asset = str(body.get("asset", "general")).strip()[:120] or "general"
    asset_title = str(body.get("asset_title", "")).strip()[:160] or (
        "General / All Persons" if asset == "general" else asset
    )
    category = str(body.get("category", "fix")).strip().lower()
    if category not in VALID_CATEGORIES:
        category = "fix"
    priority = str(body.get("priority", "normal")).strip().lower()
    if priority not in VALID_PRIORITIES:
        priority = "normal"

    now = _now_iso()
    item = {
        "id": f"pfb_{int(time.time())}_{secrets.token_hex(3)}",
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
            store = load_store(PERSONS_FEEDBACK_OBJECT_PATH)
            store["items"].insert(0, item)
            store["items"] = store["items"][:500]
            save_store(store, PERSONS_FEEDBACK_OBJECT_PATH)
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    return jsonify({"item": item, "store": store}), 201


@app.route("/api/persons/feedback/<item_id>", methods=["PATCH", "DELETE", "OPTIONS"])
@require_auth
def persons_feedback_item(item_id: str):
    ip = _client_ip()
    if not _check_bucket(_rate_buckets, ip, RATE_LIMIT_MAX, RATE_LIMIT_WINDOW_S):
        return jsonify({"error": "Rate limit exceeded; try again shortly."}), 429

    with _write_lock:
        try:
            store = load_store(PERSONS_FEEDBACK_OBJECT_PATH)
            items = store["items"]
            idx = next((i for i, x in enumerate(items) if x.get("id") == item_id), None)
            if idx is None:
                return jsonify({"error": "Feedback item not found."}), 404

            if request.method == "DELETE":
                removed = items.pop(idx)
                save_store(store, PERSONS_FEEDBACK_OBJECT_PATH)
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
            save_store(store, PERSONS_FEEDBACK_OBJECT_PATH)
            return jsonify({"item": item, "store": store})
        except Exception as e:
            return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5055"))
    app.run(host="0.0.0.0", port=port)
