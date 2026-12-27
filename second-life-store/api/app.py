import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from functools import wraps

import requests
from flask import Flask, jsonify, request

app = Flask(__name__)

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "second-life-store-private")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
MANIFEST_OBJECT_PATH = os.environ.get("MANIFEST_OBJECT_PATH", "manifest.json")

SHOWCASE_PASSWORD_HASH = os.environ.get("SHOWCASE_PASSWORD_HASH", "").strip()
SESSION_SECRET = os.environ.get("SESSION_SECRET", "").strip()
SESSION_TTL_S = int(os.environ.get("SESSION_TTL_S", str(14 * 24 * 3600)))  # 14 days

ALLOWED_ORIGINS = {
    "https://generic.tech",
    "https://www.generic.tech",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
}

ALLOWED_PATH_RE = re.compile(
    r"^(models/[a-z0-9-]+/(high|mid|low|lowest|physics)\.glb"
    r"|downloads/[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.zip"
    r"|assets/[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.jpg)$"
)

_rate_buckets: dict[str, deque] = defaultdict(deque)
_login_buckets: dict[str, deque] = defaultdict(deque)
RATE_LIMIT_MAX = 120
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
    payload = json.dumps({"v": 1, "scope": "sl", "exp": exp, "jti": secrets.token_hex(8)}, separators=(",", ":")).encode("utf-8")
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
        if data.get("scope") != "sl":
            return None
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return data
    except Exception:
        return None


def _extract_token() -> str:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get("gsl_session", "").strip()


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
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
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


def _load_manifest() -> dict:
    if not SUPABASE_URL or not SUPABASE_SECRET_KEY:
        raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SECRET_KEY")
    url = f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_BUCKET}/{MANIFEST_OBJECT_PATH.lstrip('/')}"
    r = requests.get(url, headers=_headers(), timeout=15)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, dict):
        raise RuntimeError("Invalid manifest payload")
    return data


def _sign_paths(paths: list[str], expires_in: int = 1800) -> dict[str, str]:
    clean = [p.lstrip("/") for p in dict.fromkeys(paths) if p]
    if not clean:
        return {}
    url = f"{SUPABASE_URL}/storage/v1/object/sign/{SUPABASE_BUCKET}"
    r = requests.post(
        url,
        headers=_headers("application/json"),
        json={"expiresIn": expires_in, "paths": clean},
        timeout=20,
    )
    r.raise_for_status()
    out = {}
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


@app.route("/healthz", methods=["GET", "OPTIONS"])
def healthz():
    if request.method == "OPTIONS":
        return ("", 204)
    return jsonify({
        "ok": True,
        "service": "second-life-store-auth",
        "auth_enabled": bool(SHOWCASE_PASSWORD_HASH and SESSION_SECRET),
        "ts": _now_iso(),
    })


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


@app.route("/api/manifest", methods=["GET", "OPTIONS"])
@require_auth
def api_manifest():
    try:
        manifest = _load_manifest()
        img_paths: list[str] = []
        extras = manifest.get("extras") or {}
        for k in ("tex_sheet", "mod_sheet"):
            if extras.get(k):
                img_paths.append(extras[k])
        for p in manifest.get("pieces") or []:
            if p.get("sheet"):
                img_paths.append(p["sheet"])

        signed = _sign_paths(img_paths, expires_in=3600)
        if extras.get("tex_sheet"):
            extras["tex_sheet_url"] = signed.get(extras["tex_sheet"].lstrip("/"), "")
        if extras.get("mod_sheet"):
            extras["mod_sheet_url"] = signed.get(extras["mod_sheet"].lstrip("/"), "")
        for p in manifest.get("pieces") or []:
            sh = (p.get("sheet") or "").lstrip("/")
            p["sheet_url"] = signed.get(sh, "")

        manifest["expires_in"] = 3600
        return jsonify(manifest)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/sign", methods=["POST", "OPTIONS"])
@require_auth
def api_sign():
    ip = _client_ip()
    if not _check_bucket(_rate_buckets, ip, RATE_LIMIT_MAX, RATE_LIMIT_WINDOW_S):
        return jsonify({"error": "Rate limit exceeded; try again shortly."}), 429

    body = request.get_json(silent=True) or {}
    raw_paths = body.get("paths")
    if not isinstance(raw_paths, list) or not raw_paths or len(raw_paths) > 12:
        return jsonify({"error": "Provide 1 to 12 object paths."}), 400

    clean_paths: list[str] = []
    for raw in raw_paths:
        p = str(raw or "").strip().lstrip("/")
        if ".." in p or not ALLOWED_PATH_RE.fullmatch(p):
            return jsonify({"error": f"Forbidden or invalid path: {p}"}), 400
        clean_paths.append(p)

    try:
        signed = _sign_paths(clean_paths, expires_in=1800)
        return jsonify({"urls": signed, "expires_in": 1800})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5056"))
    app.run(host="0.0.0.0", port=port)
