(() => {
  const FB_ENDPOINT = (window.FEEDBACK_API_PATH || "/api/feedback").replace(/\/+$/, "");
  const MODE = document.body.dataset.feedbackMode || (document.getElementById("asset-grid") ? "index" : "viewer");
  let store = { version: 1, updated_at: "", items: [] };
  let activeFilter = "open";
  let isOpen = false;
  let catalogAssets = [];

  const css = `
    .fb-pill-btn {
      display: inline-flex; align-items: center; gap: 6px;
      background: rgba(246, 196, 69, 0.12); color: #f6c445;
      border: 1px solid rgba(246, 196, 69, 0.36);
      padding: 5px 12px; border-radius: 999px; font: 600 12.5px/1.2 inherit;
      cursor: pointer; transition: background 0.15s ease, transform 0.12s ease;
      text-decoration: none;
    }
    .fb-pill-btn:hover { background: rgba(246, 196, 69, 0.22); }
    .fb-count {
      background: #f6c445; color: #111318; font-weight: 800; font-size: 11px;
      padding: 1px 6px; border-radius: 999px; min-width: 18px; text-align: center;
    }
    .fb-card-btn {
      background: #1c2230; color: #dce6f5; border: 1px solid #323d54;
      border-radius: 9px; padding: 10px 11px; font-size: 13.5px; cursor: pointer;
      display: inline-flex; align-items: center; justify-content: center;
      transition: background 0.15s ease, border-color 0.15s ease;
    }
    .fb-card-btn:hover { background: #263147; border-color: #f6c445; }
    .fb-card-btn.has-notes { border-color: rgba(246,196,69,0.65); color: #f6c445; }

    /* Index page collapsible section */
    #fb-section {
      margin: 4px 0 26px; background: #141821; border: 1px solid #262e40;
      border-radius: 14px; overflow: hidden;
    }
    .fb-hdr {
      display: flex; align-items: center; justify-content: space-between;
      gap: 12px; flex-wrap: wrap; padding: 14px 18px;
      background: linear-gradient(180deg, #191f2c 0%, #141821 100%);
      border-bottom: 1px solid #262e40; cursor: pointer; user-select: none;
    }
    .fb-hdr-left { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .fb-hdr h2 { margin: 0; font-size: 16px; font-weight: 700; color: #eef2f8; }
    .fb-sub { font-size: 12.5px; color: #98a4b8; }
    .fb-sync-tag {
      font-size: 11px; font-weight: 600; color: #4de2c8;
      background: rgba(77, 226, 200, 0.10); border: 1px solid rgba(77, 226, 200, 0.25);
      padding: 3px 8px; border-radius: 999px;
    }
    .fb-body { padding: 18px; display: none; }
    #fb-section.open .fb-body { display: block; }
    .fb-layout { display: grid; grid-template-columns: minmax(290px, 380px) 1fr; gap: 20px; align-items: start; }
    @media (max-width: 860px) { .fb-layout { grid-template-columns: 1fr; } }

    .fb-form {
      background: #10141c; border: 1px solid #262e40; border-radius: 11px; padding: 14px;
      display: flex; flex-direction: column; gap: 10px;
    }
    .fb-row { display: flex; gap: 8px; flex-wrap: wrap; }
    .fb-field { display: flex; flex-direction: column; gap: 4px; flex: 1; min-width: 120px; }
    .fb-field label { font-size: 11.5px; font-weight: 600; color: #98a4b8; text-transform: uppercase; letter-spacing: 0.04em; }
    .fb-input, .fb-select, .fb-textarea {
      width: 100%; background: #171d2a; color: #eef2f8;
      border: 1px solid #2d374d; border-radius: 8px; padding: 8px 10px;
      font: 13.5px/1.4 -apple-system, BlinkMacSystemFont, "Inter", sans-serif;
    }
    .fb-input:focus, .fb-select:focus, .fb-textarea:focus { outline: none; border-color: #f6c445; }
    .fb-textarea { min-height: 86px; resize: vertical; }
    .fb-submit-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
    .fb-submit {
      background: #f6c445; color: #111318; border: none; border-radius: 8px;
      padding: 9px 16px; font: 700 13.5px/1 inherit; cursor: pointer;
    }
    .fb-submit:disabled { opacity: 0.55; cursor: wait; }
    .fb-msg { font-size: 12px; color: #98a4b8; }
    .fb-msg.ok { color: #4de2c8; }
    .fb-msg.err { color: #ff7b7b; }

    .fb-feed-hdr {
      display: flex; align-items: center; justify-content: space-between; gap: 8px;
      flex-wrap: wrap; margin-bottom: 10px;
    }
    .fb-tabs { display: flex; gap: 6px; flex-wrap: wrap; }
    .fb-tab {
      background: #1c2230; color: #b7c3d6; border: 1px solid #2b354a;
      border-radius: 999px; padding: 4px 11px; font-size: 12px; font-weight: 600; cursor: pointer;
    }
    .fb-tab.active { background: #f6c445; color: #111318; border-color: #f6c445; }
    .fb-list { display: flex; flex-direction: column; gap: 10px; max-height: 460px; overflow-y: auto; padding-right: 4px; }
    .fb-item {
      background: #10141c; border: 1px solid #252e42; border-radius: 10px; padding: 12px 13px;
      display: flex; flex-direction: column; gap: 6px;
    }
    .fb-item.priority-high { border-left: 3px solid #f6c445; }
    .fb-item-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
    .fb-badges { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
    .fb-tag {
      font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 6px;
      background: #1c2230; color: #dce6f5; border: 1px solid #2e3950;
    }
    .fb-tag.asset { color: #f6c445; border-color: rgba(246,196,69,0.35); background: rgba(246,196,69,0.09); }
    .fb-tag.st-open { color: #ffd166; border-color: rgba(255,209,102,0.35); background: rgba(255,209,102,0.08); }
    .fb-tag.st-in_progress { color: #7cc4ff; border-color: rgba(124,196,255,0.35); background: rgba(124,196,255,0.09); }
    .fb-tag.st-fixed { color: #4de2c8; border-color: rgba(77,226,200,0.35); background: rgba(77,226,200,0.09); }
    .fb-tag.opus { color: #c79bff; border-color: rgba(199,155,255,0.35); background: rgba(199,155,255,0.09); }
    .fb-note-text { font-size: 13.5px; color: #eef2f8; line-height: 1.48; white-space: pre-wrap; word-break: break-word; }
    .fb-reply {
      margin-top: 2px; padding: 8px 10px; border-radius: 8px;
      background: rgba(77, 226, 200, 0.07); border: 1px solid rgba(77, 226, 200, 0.22);
      font-size: 12.5px; color: #cdeee7; line-height: 1.45;
    }
    .fb-reply strong { color: #4de2c8; }
    .fb-item-meta { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 11px; color: #7e8ba1; }
    .fb-mini-actions { display: flex; gap: 6px; }
    .fb-mini-btn {
      background: transparent; color: #98a4b8; border: 1px solid #2b354a;
      border-radius: 6px; padding: 2px 7px; font-size: 11px; cursor: pointer;
    }
    .fb-mini-btn:hover { color: #eef2f8; border-color: #4f6184; }
    .fb-empty { padding: 22px 12px; text-align: center; color: #7e8ba1; font-size: 13px; border: 1px dashed #262e40; border-radius: 10px; }

    /* Viewer floating drawer */
    #fb-drawer {
      position: fixed; right: 14px; top: 62px; bottom: 56px; width: min(380px, calc(100vw - 28px));
      z-index: 45; background: rgba(14, 18, 24, 0.95); border: 1px solid rgba(255,255,255,0.14);
      border-radius: 12px; backdrop-filter: blur(14px); box-shadow: 0 12px 38px rgba(0,0,0,0.55);
      display: none; flex-direction: column; overflow: hidden; pointer-events: auto;
    }
    #fb-drawer.open { display: flex; }
    #fb-drawer .fb-drawer-hdr {
      display: flex; align-items: center; justify-content: space-between; gap: 8px;
      padding: 11px 14px; border-bottom: 1px solid rgba(255,255,255,0.10);
      font-weight: 700; font-size: 13px; color: #f6c445;
    }
    #fb-drawer .fb-drawer-body {
      padding: 12px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; flex: 1;
    }
  `;

  const styleEl = document.createElement("style");
  styleEl.textContent = css;
  document.head.appendChild(styleEl);

  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, c => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  function relTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    const s = Math.floor((Date.now() - d.getTime()) / 1000);
    if (isNaN(s)) return iso;
    if (s < 60) return "just now";
    if (s < 3600) return `${Math.floor(s / 60)}m ago`;
    if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
    return `${Math.floor(s / 86400)}d ago`;
  }

  function discoverAssetsFromGrid() {
    const assets = [{ slug: "general", title: "General / All Assets (Pipeline & Style Rules)" }];
    const seen = new Set(["general"]);
    document.querySelectorAll("#asset-grid .card").forEach(card => {
      const a = card.querySelector("a.thumb-link");
      const titleEl = card.querySelector(".title");
      const href = a ? a.getAttribute("href") || "" : "";
      const m = href.match(/3d-showcase\/([^/?&]+)\.glb/i);
      const slug = m ? m[1] : "";
      const title = titleEl ? titleEl.textContent.trim() : slug;
      if (slug && !seen.has(slug)) {
        seen.add(slug);
        assets.push({ slug, title });
        card.dataset.assetSlug = slug;
        card.dataset.assetTitle = title;
      }
    });
    return assets;
  }

  function getViewerAsset() {
    const params = new URLSearchParams(location.search);
    const explicitSlug = (params.get("slug") || "").trim();
    const model = params.get("model") || "";
    const title = params.get("title") || "";
    const m = model.match(/\/([^/?#]+)\.glb/i);
    const slug = explicitSlug || (m ? m[1] : "general");
    return { slug, title: title || slug };
  }

  async function fetchLiveStore() {
    if (!window.ShowcaseAuth || !window.ShowcaseAuth.getToken()) return store;
    try {
      const data = await window.ShowcaseAuth.apiFetch(FB_ENDPOINT, { method: "GET" });
      if (data && Array.isArray(data.items)) {
        store = data;
      }
    } catch (_) {}
    return store;
  }

  async function apiRequest(path, opts, onStatus) {
    return window.ShowcaseAuth.apiFetch(path, opts, onStatus ? (m => onStatus(m, "")) : null);
  }

  function renderItems(listEl, items, emptyText) {
    if (!items.length) {
      listEl.innerHTML = `<div class="fb-empty">${esc(emptyText)}</div>`;
      return;
    }
    listEl.innerHTML = items.map(it => {
      const stLabel = it.status === "in_progress" ? "In Progress" : it.status === "fixed" ? "Fixed" : it.status === "wontfix" ? "Closed" : "Open";
      const toggleNext = it.status === "fixed" ? "open" : "fixed";
      const toggleLabel = it.status === "fixed" ? "Reopen" : "Mark Fixed";
      return `
        <div class="fb-item ${it.priority === "high" ? "priority-high" : ""}" data-id="${esc(it.id)}">
          <div class="fb-item-top">
            <div class="fb-badges">
              <span class="fb-tag asset">${esc(it.asset_title || it.asset)}</span>
              <span class="fb-tag">${esc((it.category || "fix").toUpperCase())}</span>
              ${it.priority === "high" ? '<span class="fb-tag" style="color:#ff9d5c;border-color:rgba(255,157,92,0.4)">HIGH</span>' : ""}
              <span class="fb-tag st-${esc(it.status)}">${stLabel}</span>
              ${it.opus_seen ? '<span class="fb-tag opus">Opus 5.6 Seen ✓</span>' : ""}
            </div>
          </div>
          <div class="fb-note-text">${esc(it.note)}</div>
          ${it.agent_reply ? `<div class="fb-reply"><strong>Driver / Opus:</strong> ${esc(it.agent_reply)}</div>` : ""}
          <div class="fb-item-meta">
            <span>${relTime(it.created_at)} · ${esc(it.asset)}</span>
            <div class="fb-mini-actions">
              <button class="fb-mini-btn" data-act="toggle" data-next="${toggleNext}" data-id="${esc(it.id)}">${toggleLabel}</button>
              <button class="fb-mini-btn" data-act="delete" data-id="${esc(it.id)}" title="Delete note">Delete</button>
            </div>
          </div>
        </div>
      `;
    }).join("");
  }

  function initIndexMode() {
    const assets = [{ slug: "general", title: "General / All Assets" }];
    const topbarRight = document.getElementById("topbar-right");
    const mainEl = document.querySelector("main.wrap");
    if (!mainEl) return;

    // 1. Add topbar Feedback button
    const topBtn = document.createElement("button");
    topBtn.className = "fb-pill-btn";
    topBtn.id = "fb-top-toggle";
    topBtn.innerHTML = `💬 Feedback <span class="fb-count" id="fb-open-count">0</span>`;
    if (topbarRight) {
      const logoutBtn = document.getElementById("btn-logout");
      if (logoutBtn) topbarRight.insertBefore(topBtn, logoutBtn);
      else topbarRight.appendChild(topBtn);
    }

    // 2. Build collapsible Feedback & Opus Review Board section
    const section = document.createElement("section");
    section.id = "fb-section";
    section.innerHTML = `
      <div class="fb-hdr" id="fb-hdr-toggle">
        <div class="fb-hdr-left">
          <h2>💬 Feedback &amp; Opus 5.6 Review Board</h2>
          <span class="fb-sync-tag">Auto-checked every 5m · Shared with Opus 5.6</span>
          <span class="fb-sub" id="fb-hdr-summary">Drop per-asset fixes, polish notes, or new requests here.</span>
        </div>
        <button class="fb-mini-btn" id="fb-collapse-label" type="button" style="padding:5px 11px;font-size:12px;">Open Board ▾</button>
      </div>
      <div class="fb-body">
        <div class="fb-layout">
          <form class="fb-form" id="fb-form">
            <div class="fb-field">
              <label for="fb-asset">Asset (or General)</label>
              <select class="fb-select" id="fb-asset">
                ${assets.map(a => `<option value="${esc(a.slug)}">${esc(a.title)}</option>`).join("")}
              </select>
            </div>
            <div class="fb-row">
              <div class="fb-field">
                <label for="fb-category">Type</label>
                <select class="fb-select" id="fb-category">
                  <option value="fix">Fix (Accuracy / Bug)</option>
                  <option value="polish">Polish (Material / Detail)</option>
                  <option value="request">New Asset Request</option>
                  <option value="general">General Style Rule</option>
                </select>
              </div>
              <div class="fb-field">
                <label for="fb-priority">Priority</label>
                <select class="fb-select" id="fb-priority">
                  <option value="normal">Normal</option>
                  <option value="high">High Priority</option>
                </select>
              </div>
            </div>
            <div class="fb-field">
              <label for="fb-note">Feedback Note</label>
              <textarea class="fb-textarea" id="fb-note" placeholder="e.g. Make the standpipe brass caps brighter yellow, or check the back of the sign..." required></textarea>
            </div>
            <div class="fb-submit-row">
              <button class="fb-submit" id="fb-submit-btn" type="submit">Post Feedback</button>
              <span class="fb-msg" id="fb-msg"></span>
            </div>
          </form>

          <div>
            <div class="fb-feed-hdr">
              <div class="fb-tabs" id="fb-tabs">
                <button class="fb-tab active" data-filter="open" type="button">Open (<span id="cnt-open">0</span>)</button>
                <button class="fb-tab" data-filter="in_progress" type="button">In Progress (<span id="cnt-prog">0</span>)</button>
                <button class="fb-tab" data-filter="fixed" type="button">Fixed (<span id="cnt-fixed">0</span>)</button>
                <button class="fb-tab" data-filter="all" type="button">All (<span id="cnt-all">0</span>)</button>
              </div>
              <button class="fb-mini-btn" id="fb-refresh" type="button">↻ Refresh</button>
            </div>
            <div class="fb-list" id="fb-list"></div>
          </div>
        </div>
      </div>
    `;
    mainEl.insertBefore(section, mainEl.firstChild);

    // 3. Dynamically inject quick 💬 button onto rendered cards & sync asset selector
    function wireCardsAndDropdown(items) {
      if (Array.isArray(items) && items.length) {
        catalogAssets = items;
        const curVal = assetSel.value || "general";
        assetSel.innerHTML = `<option value="general">General / All Assets</option>` +
          items.map(a => `<option value="${esc(a.slug)}">${esc(a.title)}</option>`).join("");
        if (Array.from(assetSel.options).some(o => o.value === curVal)) assetSel.value = curVal;
      }
      document.querySelectorAll("#asset-grid .card").forEach(card => {
        const slug = card.dataset.slug || card.dataset.assetSlug;
        const actions = card.querySelector(".actions");
        if (!slug || !actions || actions.querySelector(".fb-card-btn")) return;
        const title = card.querySelector(".title")?.textContent?.trim() || slug;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "fb-card-btn";
        btn.title = `Leave feedback on ${title}`;
        btn.textContent = "💬";
        btn.dataset.slug = slug;
        btn.addEventListener("click", () => openBoard(slug));
        actions.appendChild(btn);
      });
    }

    const assetSel = document.getElementById("fb-asset");
    const catSel = document.getElementById("fb-category");
    const priSel = document.getElementById("fb-priority");
    const noteEl = document.getElementById("fb-note");
    const submitBtn = document.getElementById("fb-submit-btn");
    const msgEl = document.getElementById("fb-msg");
    const listEl = document.getElementById("fb-list");

    let feedbackLoadedOnce = false;
    window.addEventListener("showcase:catalog-ready", (ev) => {
      wireCardsAndDropdown(ev.detail?.items || []);
      if (!feedbackLoadedOnce) {
        feedbackLoadedOnce = true;
        fetchLiveStore().then(() => {
          updateUI();
          const preSlug = new URLSearchParams(location.search).get("feedback");
          if (preSlug) openBoard(preSlug);
        });
      } else {
        updateUI();
      }
    });

    function setOpen(next) {
      isOpen = next;
      section.classList.toggle("open", isOpen);
      document.getElementById("fb-collapse-label").textContent = isOpen ? "Collapse ▴" : "Open Board ▾";
    }

    function openBoard(slug) {
      setOpen(true);
      if (slug) {
        if (!Array.from(assetSel.options).some(o => o.value === slug)) {
          const opt = document.createElement("option");
          opt.value = slug; opt.textContent = slug;
          assetSel.appendChild(opt);
        }
        assetSel.value = slug;
      }
      section.scrollIntoView({ behavior: "smooth", block: "start" });
      setTimeout(() => noteEl.focus(), 250);
    }

    topBtn.addEventListener("click", () => {
      if (!isOpen) openBoard();
      else setOpen(false);
    });
    document.getElementById("fb-hdr-toggle").addEventListener("click", () => setOpen(!isOpen));

    function updateUI() {
      const items = store.items || [];
      const openItems = items.filter(x => x.status === "open");
      const progItems = items.filter(x => x.status === "in_progress");
      const fixedItems = items.filter(x => x.status === "fixed" || x.status === "wontfix");

      document.getElementById("fb-open-count").textContent = openItems.length + progItems.length;
      document.getElementById("cnt-open").textContent = openItems.length;
      document.getElementById("cnt-prog").textContent = progItems.length;
      document.getElementById("cnt-fixed").textContent = fixedItems.length;
      document.getElementById("cnt-all").textContent = items.length;

      // Highlight cards with active feedback
      const openBySlug = new Map();
      for (const x of [...openItems, ...progItems]) {
        openBySlug.set(x.asset, (openBySlug.get(x.asset) || 0) + 1);
      }
      document.querySelectorAll(".fb-card-btn").forEach(b => {
        const c = openBySlug.get(b.dataset.slug) || 0;
        b.classList.toggle("has-notes", c > 0);
        b.textContent = c > 0 ? `💬 ${c}` : "💬";
      });

      let filtered = items;
      if (activeFilter === "open") filtered = openItems;
      else if (activeFilter === "in_progress") filtered = progItems;
      else if (activeFilter === "fixed") filtered = fixedItems;

      const emptyMsg = activeFilter === "open"
        ? "No open feedback notes yet. Drop a note on the left — I check every 5 min and share it with Opus 5.6!"
        : "No notes in this tab.";
      renderItems(listEl, filtered, emptyMsg);
    }

    document.getElementById("fb-tabs").addEventListener("click", e => {
      const btn = e.target.closest(".fb-tab");
      if (!btn) return;
      activeFilter = btn.dataset.filter;
      document.querySelectorAll(".fb-tab").forEach(t => t.classList.toggle("active", t === btn));
      updateUI();
    });

    document.getElementById("fb-refresh").addEventListener("click", async () => {
      msgEl.className = "fb-msg"; msgEl.textContent = "Refreshing…";
      await fetchLiveStore(true);
      updateUI();
      msgEl.className = "fb-msg ok"; msgEl.textContent = "Synced!";
      setTimeout(() => { msgEl.textContent = ""; }, 2000);
    });

    document.getElementById("fb-form").addEventListener("submit", async e => {
      e.preventDefault();
      const note = noteEl.value.trim();
      if (!note) return;
      const slug = assetSel.value;
      const title = assetSel.options[assetSel.selectedIndex]?.textContent || slug;
      submitBtn.disabled = true;
      msgEl.className = "fb-msg"; msgEl.textContent = "Saving…";
      try {
        const res = await apiRequest(FB_ENDPOINT, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            asset: slug,
            asset_title: title,
            category: catSel.value,
            priority: priSel.value,
            note,
          }),
        }, (m, cls) => { msgEl.className = `fb-msg ${cls}`; msgEl.textContent = m; });
        if (res.store) store = res.store;
        noteEl.value = "";
        activeFilter = "open";
        document.querySelectorAll(".fb-tab").forEach(t => t.classList.toggle("active", t.dataset.filter === "open"));
        updateUI();
        msgEl.className = "fb-msg ok"; msgEl.textContent = "Saved! Driver & Opus 5.6 will pick this up automatically.";
      } catch (err) {
        msgEl.className = "fb-msg err"; msgEl.textContent = `Save failed: ${err.message}`;
      } finally {
        submitBtn.disabled = false;
      }
    });

    listEl.addEventListener("click", async e => {
      const btn = e.target.closest("button[data-act]");
      if (!btn) return;
      const id = btn.dataset.id;
      const act = btn.dataset.act;
      btn.disabled = true;
      try {
        if (act === "toggle") {
          const res = await apiRequest(`${FB_ENDPOINT}/${encodeURIComponent(id)}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: btn.dataset.next }),
          });
          if (res.store) store = res.store;
        } else if (act === "delete") {
          const res = await apiRequest(`${FB_ENDPOINT}/${encodeURIComponent(id)}`, { method: "DELETE" });
          if (res.store) store = res.store;
        }
        updateUI();
      } catch (err) {
        msgEl.className = "fb-msg err"; msgEl.textContent = `Update failed: ${err.message}`;
        btn.disabled = false;
      }
    });

    fetchLiveStore(false).then(() => {
      updateUI();
      const params = new URLSearchParams(location.search);
      const preSlug = params.get("feedback");
      if (preSlug) openBoard(preSlug);
    });
  }

  function initViewerMode() {
    const asset = getViewerAsset();
    const firstGroup = document.querySelector("header .group");
    if (!firstGroup) return;

    const btn = document.createElement("button");
    btn.id = "btn-viewer-feedback";
    btn.title = "Leave feedback on this 3D asset for Driver & Opus 5.6";
    btn.innerHTML = `💬 Note <span id="vfb-cnt" style="opacity:0.8"></span>`;
    btn.style.color = "#f6c445";
    firstGroup.appendChild(btn);

    const drawer = document.createElement("aside");
    drawer.id = "fb-drawer";
    drawer.innerHTML = `
      <div class="fb-drawer-hdr">
        <span>💬 Feedback · ${esc(asset.title)}</span>
        <button id="vfb-close" type="button" style="color:#dce4ec;font-size:13px;">✕</button>
      </div>
      <div class="fb-drawer-body">
        <form class="fb-form" id="vfb-form">
          <div class="fb-row">
            <div class="fb-field">
              <label for="vfb-cat">Type</label>
              <select class="fb-select" id="vfb-cat">
                <option value="fix">Fix</option>
                <option value="polish">Polish</option>
                <option value="general">General Rule</option>
              </select>
            </div>
            <div class="fb-field">
              <label for="vfb-pri">Priority</label>
              <select class="fb-select" id="vfb-pri">
                <option value="normal">Normal</option>
                <option value="high">High</option>
              </select>
            </div>
          </div>
          <div class="fb-field">
            <label for="vfb-note">Note for Driver &amp; Opus 5.6</label>
            <textarea class="fb-textarea" id="vfb-note" placeholder="What should we fix or adjust on this model?" required></textarea>
          </div>
          <div class="fb-submit-row">
            <button class="fb-submit" id="vfb-submit" type="submit">Post Note</button>
            <span class="fb-msg" id="vfb-msg"></span>
          </div>
        </form>
        <div style="font-size:11.5px;color:#98a4b8;font-weight:700;letter-spacing:0.04em;text-transform:uppercase;">Notes for this asset</div>
        <div class="fb-list" id="vfb-list" style="max-height:none;"></div>
      </div>
    `;
    document.body.appendChild(drawer);

    const listEl = document.getElementById("vfb-list");
    const msgEl = document.getElementById("vfb-msg");
    const noteEl = document.getElementById("vfb-note");
    const submitBtn = document.getElementById("vfb-submit");

    function updateViewerUI() {
      const mine = (store.items || []).filter(x => x.asset === asset.slug);
      const openCnt = mine.filter(x => x.status === "open" || x.status === "in_progress").length;
      document.getElementById("vfb-cnt").textContent = openCnt > 0 ? `(${openCnt})` : "";
      renderItems(listEl, mine, "No notes on this asset yet. Drop one above while inspecting!");
    }

    btn.addEventListener("click", () => {
      drawer.classList.toggle("open");
      if (drawer.classList.contains("open")) {
        fetchLiveStore(false).then(updateViewerUI);
        setTimeout(() => noteEl.focus(), 120);
      }
    });
    document.getElementById("vfb-close").addEventListener("click", () => drawer.classList.remove("open"));

    document.getElementById("vfb-form").addEventListener("submit", async e => {
      e.preventDefault();
      const note = noteEl.value.trim();
      if (!note) return;
      submitBtn.disabled = true;
      msgEl.className = "fb-msg"; msgEl.textContent = "Saving…";
      try {
        const res = await apiRequest(FB_ENDPOINT, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            asset: asset.slug,
            asset_title: asset.title,
            category: document.getElementById("vfb-cat").value,
            priority: document.getElementById("vfb-pri").value,
            note,
          }),
        }, (m, cls) => { msgEl.className = `fb-msg ${cls}`; msgEl.textContent = m; });
        if (res.store) store = res.store;
        noteEl.value = "";
        updateViewerUI();
        msgEl.className = "fb-msg ok"; msgEl.textContent = "Saved!";
      } catch (err) {
        msgEl.className = "fb-msg err"; msgEl.textContent = `Error: ${err.message}`;
      } finally {
        submitBtn.disabled = false;
      }
    });

    listEl.addEventListener("click", async e => {
      const b = e.target.closest("button[data-act]");
      if (!b) return;
      b.disabled = true;
      try {
        if (b.dataset.act === "toggle") {
          const res = await apiRequest(`${FB_ENDPOINT}/${encodeURIComponent(b.dataset.id)}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: b.dataset.next }),
          });
          if (res.store) store = res.store;
        } else if (b.dataset.act === "delete") {
          const res = await apiRequest(`${FB_ENDPOINT}/${encodeURIComponent(b.dataset.id)}`, { method: "DELETE" });
          if (res.store) store = res.store;
        }
        updateViewerUI();
      } catch (err) {
        msgEl.className = "fb-msg err"; msgEl.textContent = err.message;
        b.disabled = false;
      }
    });

    fetchLiveStore(false).then(updateViewerUI);
  }

  if (MODE === "index") initIndexMode();
  else initViewerMode();
})();
