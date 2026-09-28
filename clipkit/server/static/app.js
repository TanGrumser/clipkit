const $ = (s) => document.querySelector(s);
const video = $("#video");
const S = { data: null, zoom: 1, sel: null, tab: "open", loadedVersion: null, replyOpen: null, focus: null,
  general: false, variant: new URLSearchParams(location.search).get("variant") };
const LAYOUT_COLORS = {
  "full": "var(--l-full)", "screen-only": "var(--l-full)", "screen-main": "var(--l-screen-main)",
  "cam-main": "var(--l-cam-main)", "cam-only": "var(--l-cam-only)",
};
const LAYOUT_NAMES = {
  "full": "Nur Quelle", "screen-only": "Nur Bildschirm", "screen-main": "Bildschirm groß",
  "cam-main": "Kamera groß", "cam-only": "Nur Kamera",
};

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (t) => { t = Math.max(0, t || 0); const m = Math.floor(t / 60); return `${m}:${(t - m * 60).toFixed(2).padStart(5, "0")}`; };
const api = async (url, method = "GET", body) => {
  const r = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
};

const tl = () => S.data?.timeline;
const clips = () => tl()?.clips || [];
const duration = () => tl()?.duration || 0;
const clipAt = (t) => clips().find((c) => t >= c.start && t < c.end) || clips()[clips().length - 1];
const pps = () => ($("#scroller").clientWidth / Math.max(1, duration())) * S.zoom;

// ---- loading ------------------------------------------------------------------------
async function load() {
  try {
    S.data = await api(`/api/state${S.variant ? `?variant=${encodeURIComponent(S.variant)}` : ""}`);
  } catch (err) {
    if (!S.variant) throw err;
    S.variant = null;  // variant deleted meanwhile: fall back to the active one
    return load();
  }
  S.variant = S.data.variant.name;
  const v = tl() ? `${S.variant}@${tl().version}` : null;
  if (v && v !== S.loadedVersion) {
    const t = video.currentTime, playing = !video.paused;
    video.src = `/media/${encodeURIComponent(S.variant)}/preview.mp4?v=${tl().version}`;
    video.addEventListener("loadedmetadata", () => {
      video.currentTime = Math.min(t, video.duration || t);
      if (playing) video.play();
    }, { once: true });
    S.loadedVersion = v;
  }
  if (!tl()) { video.removeAttribute("src"); video.load(); S.loadedVersion = null; }
  $("#empty").classList.toggle("hidden", !!tl());
  renderAll();
}

function renderAll() {
  renderHeader();
  renderTimeline();
  renderInspector();
  renderAnchor();
  renderList();
}

function renderHeader() {
  const d = S.data;
  $("#title").textContent = d.project.title || "";
  $("#version").textContent = `v${d.variant.version}`;
  $("#variant").innerHTML = d.variants.map((v) => `<option value="${esc(v.name)}" ${v.name === S.variant ? "selected" : ""}>${esc(v.name)} · v${v.version}${v.name === d.project.active ? " ★" : ""}</option>`).join("");
  const cur = d.variants.find((v) => v.name === S.variant);
  $("#variant").title = cur?.forked_from ? `dupliziert aus ${cur.forked_from.variant} v${cur.forked_from.version}` : "Variante";
  const st = (d.status && d.status.variant === S.variant) ? d.status : {}, el = $("#status");
  el.className = "pill status";
  el.title = "";
  if (st.state === "rendering") {
    el.classList.add("rendering");
    el.textContent = `Rendert ${st.done ?? 0}/${st.total ?? "?"}`;
  } else if (st.state === "error") {
    el.classList.add("error");
    el.textContent = "Render-Fehler";
    el.title = st.message || "";
  } else if (tl() && tl().version < d.variant.version) {
    el.classList.add("rendering");
    el.textContent = `Vorschau veraltet (v${tl().version})`;
  } else if (tl()) {
    el.classList.add("idle");
    el.textContent = "Vorschau aktuell";
  } else {
    el.textContent = "Noch nicht gerendert";
  }
  const drafts = d.comments.comments.filter((c) => c.status === "draft").length;
  const btn = $("#submit");
  btn.textContent = drafts ? `Runde ${d.comments.round} abschicken (${drafts})` : "Runde abschicken";
  btn.disabled = !drafts;
}

// ---- timeline ----------------------------------------------------------------------------
function renderTimeline() {
  if (!tl()) return;
  const W = Math.max($("#scroller").clientWidth, duration() * pps());
  const track = $("#track");
  track.style.width = `${W}px`;
  const px = pps();

  const ruler = $("#ruler");
  const step = [1, 2, 5, 10, 15, 30, 60].find((s) => s * px >= 70) || 120;
  let html = "";
  for (let t = 0; t <= duration(); t += step) html += `<i style="left:${t * px}px"></i><span style="left:${t * px}px">${fmt(t).replace(/\.\d+$/, "")}</span>`;
  ruler.innerHTML = html;

  const active = clipAt(video.currentTime)?.id;
  $("#clips").innerHTML = clips().map((c) => `
    <div class="clip ${c.id === active ? "active" : ""}" data-id="${c.id}"
      style="left:${c.start * px}px;width:${Math.max(2, (c.end - c.start) * px - 2)}px;background-image:url('/media/thumbs/${c.thumb}')"
      title="${esc(c.id + " · " + (LAYOUT_NAMES[c.layout] || c.layout) + "\n" + (c.text || ""))}">
      <span class="id">${c.id}</span>
      ${c.speed !== 1 ? `<span class="sp">${c.speed}×</span>` : ""}
      <div class="bar" style="background:${LAYOUT_COLORS[c.layout] || "var(--l-full)"}"></div>
    </div>`).join("");

  drawWave(W);
  renderMarks();
  updatePlayhead();
}

function drawWave(W) {
  const cv = $("#wave"), wf = tl().waveform || [];
  const dpr = window.devicePixelRatio || 1, H = 36;
  cv.width = W * dpr; cv.height = H * dpr; cv.style.width = `${W}px`; cv.style.height = `${H}px`;
  const ctx = cv.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.fillStyle = "#3b4350";
  const per = W / Math.max(1, wf.length);
  wf.forEach((v, i) => { const h = Math.max(1, Math.min(1, v * 1.4) * H); ctx.fillRect(i * per, (H - h) / 2, Math.max(1, per - 0.3), h); });
}

function anchorTime(a) {
  if (a.type === "general") return [null, null];
  if (a.type === "range") {
    // follow the clips the range was drawn on, so marks survive later edits
    const f = a.from && clips().find((c) => c.id === a.from.clip), t = a.to && clips().find((c) => c.id === a.to.clip);
    if (f && t) return [f.start + a.from.at, Math.max(f.start + a.from.at, t.start + a.to.at)];
    return [a.start, a.end];
  }
  const c = clips().find((c) => c.id === a.clip);
  return c ? [c.start + (a.at || 0), null] : [null, null];
}

function renderMarks() {
  const px = pps();
  $("#marks").innerHTML = myComments().filter((c) => c.status !== "wontfix").map((c) => {
    const [a, b] = anchorTime(c.anchor);
    if (a === null) return "";
    const w = b !== null ? Math.max(4, (b - a) * px) : 6;
    return `<div class="mark ${c.status}" data-cid="${c.id}" style="left:${a * px - (b === null ? 3 : 0)}px;width:${w}px" title="${esc(c.text)}"></div>`;
  }).join("");
  const sel = $("#selection");
  if (S.sel) {
    sel.classList.remove("hidden");
    sel.style.left = `${S.sel.start * px}px`;
    sel.style.width = `${(S.sel.end - S.sel.start) * px}px`;
  } else sel.classList.add("hidden");
}

function updatePlayhead() {
  if (!tl()) return;
  const t = video.currentTime;
  $("#playhead").style.left = `${t * pps()}px`;
  $("#clock").textContent = `${fmt(t)} / ${fmt(duration())}`;
  const c = clipAt(t);
  if (c && c.id !== S.focus) {
    S.focus = c.id;
    document.querySelectorAll(".clip").forEach((el) => el.classList.toggle("active", el.dataset.id === c.id));
    renderInspector();
    if (!S.sel) renderAnchor();
  }
}

function seek(t) {
  video.currentTime = Math.max(0, Math.min(duration() - 0.01, t));
  updatePlayhead();
}

// drag = range selection, click = seek
(() => {
  const track = $("#track");
  let down = null;
  const tAt = (e) => (e.clientX - track.getBoundingClientRect().left) / pps();
  track.addEventListener("mousedown", (e) => {
    if (e.target.classList.contains("mark")) return;
    down = { x: e.clientX, t: tAt(e) };
  });
  window.addEventListener("mousemove", (e) => {
    if (!down || Math.abs(e.clientX - down.x) < 5) return;
    const t = Math.max(0, Math.min(duration(), tAt(e)));
    S.sel = { start: Math.min(down.t, t), end: Math.max(down.t, t) };
    renderMarks();
    renderAnchor();
  });
  window.addEventListener("mouseup", (e) => {
    if (!down) return;
    if (Math.abs(e.clientX - down.x) < 5) { S.sel = null; seek(down.t); renderMarks(); renderAnchor(); }
    else if (S.sel) seek(S.sel.start);
    down = null;
  });
  $("#marks").addEventListener("click", (e) => {
    const id = e.target.dataset.cid;
    if (!id) return;
    const c = S.data.comments.comments.find((c) => c.id === id);
    seek(anchorTime(c.anchor)[0]);
    S.tab = ["done", "wontfix"].includes(c.status) ? "done" : "open";
    renderList(id);
  });
})();

// ---- inspector ------------------------------------------------------------------------------
function renderInspector() {
  const c = clipAt(video.currentTime), el = $("#inspector");
  if (!c) { el.innerHTML = ""; return; }
  const src = c.camera ? `${c.source} + ${c.camera}` : c.source;
  el.innerHTML = `
    <h3><span class="layout-dot" style="background:${LAYOUT_COLORS[c.layout]}"></span>${c.id}
      <span class="meta">${LAYOUT_NAMES[c.layout] || c.layout} · ${src} · ${fmt(c.start)}–${fmt(c.end)}${c.speed !== 1 ? ` · ${c.speed}×` : ""}${c.label ? ` · „${esc(c.label)}“` : ""}</span></h3>
    <div class="trim">
      <span class="lbl">Anfang</span>
      <span><button class="small" data-trim="in:-0.5">−.5</button> <button class="small" data-trim="in:-0.1">−.1</button></span>
      <span><button class="small" data-trim="in:0.1">+.1</button> <button class="small" data-trim="in:0.5">+.5</button></span>
      <span class="lbl">Ende</span>
      <span><button class="small" data-trim="out:-0.5">−.5</button> <button class="small" data-trim="out:-0.1">−.1</button></span>
      <span><button class="small" data-trim="out:0.1">+.1</button> <button class="small" data-trim="out:0.5">+.5</button></span>
      <span></span><span class="val mono" style="grid-column: span 2">${c.in.toFixed(2)} → ${c.out.toFixed(2)} s</span>
    </div>
    <div class="text">${c.mute ? '<span class="muted">(stumm)</span> ' : ""}${esc(c.text) || '<span class="muted">—</span>'}</div>
    ${c.why ? `<div class="why">Warum: ${esc(c.why)}</div>` : ""}`;
}

$("#inspector").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-trim]");
  if (!b) return;
  const [edge, delta] = b.dataset.trim.split(":");
  const c = clipAt(video.currentTime);
  b.disabled = true;
  try { await api("/api/trim", "POST", { variant: S.variant, clip: c.id, edge, delta: parseFloat(delta) }); }
  catch (err) { alert(err.message); }
  b.disabled = false;
});

// ---- comments -------------------------------------------------------------------------------
const myComments = () => S.data.comments.comments.filter((c) => (c.variant || S.data.project.active) === S.variant);

function currentAnchor() {
  if (S.general) return { type: "general" };
  if (S.sel) {
    const ids = clips().filter((c) => c.end > S.sel.start && c.start < S.sel.end).map((c) => c.id);
    const rel = (t) => { const c = clipAt(t); return { clip: c.id, at: +(t - c.start).toFixed(2) }; };
    return { type: "range", start: +S.sel.start.toFixed(2), end: +S.sel.end.toFixed(2), clips: ids,
      from: rel(S.sel.start), to: rel(Math.max(S.sel.start, S.sel.end - 0.001)), version: tl()?.version };
  }
  const c = clipAt(video.currentTime);
  return c ? { type: "clip", clip: c.id, at: +(video.currentTime - c.start).toFixed(2) } : null;
}

function anchorLabel(a) {
  if (!a) return "—";
  if (a.type === "general") return "Ganzes Video";
  if (a.type === "range") return `Bereich ${fmt(a.start)}–${fmt(a.end)}`;
  return `Clip ${a.clip} (+${(a.at || 0).toFixed(1)} s)`;
}

function renderAnchor() {
  $("#anchor").textContent = anchorLabel(currentAnchor());
  $("#anchor").classList.toggle("general", S.general);
  $("#general").classList.toggle("on", S.general);
  $("#clearSel").classList.toggle("hidden", !S.sel || S.general);
}

async function addComment() {
  const text = $("#text").value.trim(), anchor = currentAnchor();
  if (!text || !anchor) return;
  await api("/api/comments", "POST", { variant: S.variant, text, anchor });
  $("#text").value = "";
  S.general = false;
  S.tab = "open";
  await load();
}

const STATUS_DE = { draft: "Entwurf", open: "Offen", working: "In Arbeit", done: "Erledigt", question: "Rückfrage", wontfix: "Verworfen" };

function renderList(highlight) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === S.tab));
  const list = $("#list");
  if (S.tab === "history") {
    const h = [...(S.data.history || [])].reverse();
    const fr = S.data.variants.find((v) => v.name === S.variant)?.forked_from;
    list.innerHTML = h.map((x) => `<div class="hist"><span class="v">v${x.version}</span><span class="muted">${x.author === "user" ? "Du" : "Claude"} · ${new Date(x.time * 1000).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" })}</span><div>${esc(x.note) || '<span class="muted">—</span>'}</div></div>`).join("") || `<div class="empty-list">Noch kein Verlauf.</div>`;
    if (fr) list.innerHTML += `<div class="hist muted">Dupliziert aus <b>${esc(fr.variant)}</b> v${fr.version}</div>`;
    return;
  }
  const doneSet = ["done", "wontfix"];
  const items = myComments().filter((c) => (S.tab === "done") === doneSet.includes(c.status)).reverse();
  list.innerHTML = items.map((c) => `
    <div class="card" data-cid="${c.id}" style="${c.id === highlight ? "border-color:var(--accent)" : ""}">
      <div class="top"><span class="badge ${c.status}">${STATUS_DE[c.status] || c.status}</span>
        <span class="chip ${c.anchor.type === "general" ? "general" : ""}">${esc(anchorLabel(c.anchor))}</span>
        <span class="muted">${c.round ? `Runde ${c.round}` : ""}</span><span class="spacer"></span><span class="muted">${c.id}</span></div>
      <div class="body">${esc(c.text)}</div>
      ${c.replies.map((r) => `<div class="reply"><b>${r.author === "user" ? "Du" : "Claude"}${r.version ? ` · v${r.version}` : ""}:</b> ${esc(r.text)}</div>`).join("")}
      <div class="actions">
        ${c.status === "draft" ? `<button class="small ghost" data-act="delete">Löschen</button>` : ""}
        ${["done", "question", "wontfix"].includes(c.status) ? `<button class="small ghost" data-act="reply">Antworten / wieder öffnen</button>` : ""}
      </div>
      ${S.replyOpen === c.id ? `<div class="row" style="margin-top:8px"><textarea rows="2" data-reply></textarea><button class="small" data-act="send">Senden</button></div>` : ""}
    </div>`).join("") || `<div class="empty-list">${S.tab === "done" ? "Noch nichts erledigt." : "Keine offenen Kommentare."}</div>`;
}

$("#list").addEventListener("click", async (e) => {
  const card = e.target.closest(".card");
  if (!card) return;
  const id = card.dataset.cid, act = e.target.dataset.act;
  const c = S.data.comments.comments.find((c) => c.id === id);
  if (act === "delete") { await api(`/api/comments/${id}`, "DELETE"); return load(); }
  if (act === "reply") { S.replyOpen = S.replyOpen === id ? null : id; renderList(); card.querySelector("textarea")?.focus(); return; }
  if (act === "send") {
    const text = card.querySelector("[data-reply]").value.trim();
    if (!text) return;
    await api(`/api/comments/${id}`, "PATCH", { reply: text, reopen: true });
    S.replyOpen = null;
    return load();
  }
  if (e.target.tagName === "TEXTAREA") return;
  const [t] = anchorTime(c.anchor);
  if (t !== null) seek(t);
});

document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => { S.tab = t.dataset.tab; renderList(); }));
$("#add").addEventListener("click", addComment);
$("#text").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) addComment(); });
$("#clearSel").addEventListener("click", () => { S.sel = null; renderMarks(); renderAnchor(); });
$("#submit").addEventListener("click", async () => {
  const r = await api("/api/submit", "POST");
  await load();
  alert(`Runde ${r.round} mit ${r.comments.length} Kommentar(en) abgeschickt.\nSag Claude im Terminal „weiter“.`);
});
$("#rerender").addEventListener("click", () => api("/api/render", "POST", { variant: S.variant }));
$("#general").addEventListener("click", () => { S.general = !S.general; renderAnchor(); $("#text").focus(); });

function switchVariant(name) {
  S.variant = name;
  S.sel = null;
  S.focus = null;
  S.replyOpen = null;
  const u = new URL(location.href);
  u.searchParams.set("variant", name);
  history.replaceState(null, "", u);
  load();
}
$("#variant").addEventListener("change", (e) => switchVariant(e.target.value));
$("#fork").addEventListener("click", async () => {
  const name = prompt(`Neue Variante aus „${S.variant}“ – Name (z. B. youtube, v2-kurz):`);
  if (!name) return;
  try {
    const r = await api("/api/variants", "POST", { from: S.variant, name: name.trim().toLowerCase() });
    switchVariant(r.name);
  } catch (err) { alert(err.message); }
});
$("#zoomIn").addEventListener("click", () => { S.zoom = Math.min(40, S.zoom * 1.6); renderTimeline(); });
$("#zoomOut").addEventListener("click", () => { S.zoom = Math.max(1, S.zoom / 1.6); renderTimeline(); });

// ---- playback & keys -------------------------------------------------------------------------
video.addEventListener("timeupdate", updatePlayhead);
(function tick() { if (!video.paused) updatePlayhead(); requestAnimationFrame(tick); })();
window.addEventListener("resize", renderTimeline);
window.addEventListener("keydown", (e) => {
  if (["TEXTAREA", "INPUT"].includes(document.activeElement.tagName)) return;
  if (e.code === "Space") { e.preventDefault(); video.paused ? video.play() : video.pause(); }
  if (e.key === "ArrowLeft") seek(video.currentTime - (e.shiftKey ? 5 : 1));
  if (e.key === "ArrowRight") seek(video.currentTime + (e.shiftKey ? 5 : 1));
  if (e.key === "c") { e.preventDefault(); $("#text").focus(); }
});

// ---- live updates -----------------------------------------------------------------------------
let pending = null;
const es = new URLSearchParams(location.search).has("noevents") ? {} : new EventSource("/api/events");
es.onmessage = (m) => {
  const msg = JSON.parse(m.data);
  if (msg.type !== "changed") return;
  clearTimeout(pending);
  pending = setTimeout(load, 150);
};

load();
