(() => {
  const API_BASE = window.SHOWCASE_API_BASE || window.FEEDBACK_API_BASE || "https://generic-3d-feedback.onrender.com";
  const TOKEN_KEY = "generic3d_session_token";

  function getToken() {
    try { return localStorage.getItem(TOKEN_KEY) || ""; } catch (_) { return ""; }
  }
  function setToken(tok) {
    try {
      if (tok) localStorage.setItem(TOKEN_KEY, tok);
      else localStorage.removeItem(TOKEN_KEY);
    } catch (_) {}
  }
  function logout() {
    setToken("");
    location.reload();
  }

  async function apiFetch(path, opts = {}, onStatus = null) {
    const url = `${API_BASE}${path}`;
    const headers = Object.assign({}, opts.headers || {});
    const tok = getToken();
    if (tok) headers["Authorization"] = `Bearer ${tok}`;
    const reqOpts = Object.assign({}, opts, { headers, cache: "no-store" });

    let lastErr = null;
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const res = await fetch(url, reqOpts);
        const data = await res.json().catch(() => ({}));
        if (res.status === 401) {
          if (path !== "/api/login") setToken("");
          const e = new Error(data.error || "Authentication required.");
          e.status = 401;
          throw e;
        }
        if (!res.ok) {
          const e = new Error(data.error || `HTTP ${res.status}`);
          e.status = res.status;
          throw e;
        }
        return data;
      } catch (err) {
        if (err && (err.status === 400 || err.status === 401 || err.status === 404 || err.status === 429)) {
          throw err;
        }
        lastErr = err;
        if (attempt < 2) {
          if (onStatus) onStatus("Waking private auth server (cold start ~15–30s)…");
          await new Promise(r => setTimeout(r, 3000));
        }
      }
    }
    throw lastErr || new Error("Network error contacting auth server.");
  }

  function showLoginGate(onAuthenticated) {
    // Warm up Render service immediately
    fetch(`${API_BASE}/healthz`, { mode: "cors" }).catch(() => {});

    let gate = document.getElementById("g3d-login-gate");
    if (!gate) {
      gate = document.createElement("div");
      gate.id = "g3d-login-gate";
      gate.innerHTML = `
        <style>
          #g3d-login-gate {
            position: fixed; inset: 0; z-index: 9999;
            background: radial-gradient(circle at 50% 25%, #161d2b 0%, #0c0e13 72%);
            display: flex; align-items: center; justify-content: center;
            padding: 20px; color: #eef2f8;
            font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", sans-serif;
          }
          .g3d-login-card {
            width: 100%; max-width: 400px;
            background: #141821; border: 1px solid #262e40;
            border-radius: 16px; padding: 28px 26px 24px;
            box-shadow: 0 24px 64px rgba(0,0,0,0.55);
          }
          .g3d-login-brand { font-size: 15px; font-weight: 700; color: #eef2f8; margin-bottom: 14px; }
          .g3d-login-brand span { color: #f6c445; }
          .g3d-login-card h1 { margin: 0 0 8px; font-size: 22px; letter-spacing: -0.02em; }
          .g3d-login-card p { margin: 0 0 18px; font-size: 13.5px; color: #98a4b8; line-height: 1.5; }
          .g3d-login-card label {
            display: block; font-size: 11.5px; font-weight: 700; color: #98a4b8;
            text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 6px;
          }
          .g3d-login-card input {
            width: 100%; box-sizing: border-box;
            background: #0e121a; color: #eef2f8;
            border: 1px solid #2e384e; border-radius: 10px;
            padding: 12px 13px; font-size: 15px; margin-bottom: 14px;
          }
          .g3d-login-card input:focus { outline: none; border-color: #f6c445; }
          .g3d-login-card button {
            width: 100%; background: #f6c445; color: #111318; border: none;
            border-radius: 10px; padding: 12px 16px; font-size: 14.5px; font-weight: 700;
            cursor: pointer; transition: opacity 0.15s ease;
          }
          .g3d-login-card button:disabled { opacity: 0.6; cursor: wait; }
          .g3d-login-msg {
            margin-top: 12px; min-height: 18px; font-size: 12.5px; color: #98a4b8;
          }
          .g3d-login-msg.err { color: #ff7b7b; }
          .g3d-login-msg.ok { color: #4de2c8; }
          .g3d-login-foot {
            margin-top: 14px; padding-top: 12px; border-top: 1px solid #222a3b;
            font-size: 11.5px; color: #6f7c92;
          }
        </style>
        <div class="g3d-login-card">
          <div class="g3d-login-brand">generic<span>.tech</span> / 3d</div>
          <h1>Private 3D Showcase</h1>
          <p>Enter the showcase password to unlock the gallery, 3D PBR viewer, audit sheets, and private Supabase storage.</p>
          <form id="g3d-login-form">
            <label for="g3d-pw">Password</label>
            <input id="g3d-pw" type="password" autocomplete="current-password" placeholder="Enter password…" required autofocus>
            <button id="g3d-login-btn" type="submit">Unlock Showcase</button>
            <div class="g3d-login-msg" id="g3d-login-msg"></div>
          </form>
          <div class="g3d-login-foot">Protected by server-enforced auth &amp; short-lived signed Supabase Storage URLs.</div>
        </div>
      `;
      document.body.appendChild(gate);
    }

    const form = gate.querySelector("#g3d-login-form");
    const input = gate.querySelector("#g3d-pw");
    const btn = gate.querySelector("#g3d-login-btn");
    const msg = gate.querySelector("#g3d-login-msg");

    form.onsubmit = async (e) => {
      e.preventDefault();
      const pw = input.value;
      if (!pw) return;
      btn.disabled = true;
      msg.className = "g3d-login-msg";
      msg.textContent = "Verifying password…";
      try {
        const res = await apiFetch(
          "/api/login",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ password: pw }),
          },
          (statusText) => { msg.textContent = statusText; }
        );
        setToken(res.token);
        msg.className = "g3d-login-msg ok";
        msg.textContent = "Unlocked! Loading private showcase…";
        gate.remove();
        onAuthenticated(res.token);
      } catch (err) {
        msg.className = "g3d-login-msg err";
        msg.textContent = err.message || "Login failed.";
        btn.disabled = false;
        input.focus();
        input.select();
      }
    };
  }

  async function requireAuth(onAuthenticated) {
    const tok = getToken();
    if (!tok) {
      showLoginGate(onAuthenticated);
      return;
    }
    // Let the caller try loading immediately with existing token; if 401 occurs, caller calls requireAuth again
    onAuthenticated(tok);
  }

  window.ShowcaseAuth = {
    API_BASE,
    getToken,
    setToken,
    logout,
    apiFetch,
    showLoginGate,
    requireAuth,
  };
})();
