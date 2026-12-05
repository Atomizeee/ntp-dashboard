"use strict";
/* Sign-in page: a globe with the satellites the server hears right now, and the server's own time. */
(function () {
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  const mode = document.body.dataset.preview;
  if (mode === "off") return;
  const $ = (id) => document.getElementById(id);
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const COLORS = { GPS: "#5aa9ff", GLONASS: "#f0883e", Galileo: "#3fcfb0", BeiDou: "#ec6b9a", SBAS: "#b392f0", QZSS: "#e3c341" };
  const R2D = Math.PI / 180;

  /* ---------- time: server time as UTC, kept in step with performance.now() ---------- */
  let base = null; // { ms: server time at perf, perf, rtt }
  async function sample() {
    const t0 = performance.now();
    const r = await fetch("/api/public/time", { cache: "no-store" });
    if (!r.ok) throw new Error(r.status);
    const j = await r.json(), t1 = performance.now();
    return { ms: j.ntp_ms + (t1 - t0) / 2, perf: t1, rtt: t1 - t0 };
  }
  async function sync() {
    let best = null;
    for (let i = 0; i < 6; i++) {
      try { const s = await sample(); if (!best || s.rtt < best.rtt) best = s; } catch (e) { break; }
      await new Promise((r) => setTimeout(r, 120));
    }
    if (best) base = best;
  }
  const serverNow = () => base.ms + (performance.now() - base.perf);
  const pad = (n, w) => String(n).padStart(w, "0");
  function tick() {
    if (base) {
      const d = new Date(serverNow());
      $("clock").innerHTML = `${pad(d.getUTCHours(), 2)}:${pad(d.getUTCMinutes(), 2)}:${pad(d.getUTCSeconds(), 2)}<small>.${pad(d.getUTCMilliseconds(), 3)}</small>`;
      $("date").textContent = d.toUTCString().slice(0, 16) + " UTC";
    }
    requestAnimationFrame(tick);
  }

  /* ---------- facts line ---------- */
  let info = null;
  function facts() {
    const parts = [];
    if (info && info.sync) {
      parts.push("stratum " + info.sync.stratum);
      if (info.sync.offset_s != null) parts.push("offset " + (Math.abs(info.sync.offset_s) * 1e6 < 1000 ? (info.sync.offset_s * 1e6).toFixed(1) + " µs" : (info.sync.offset_s * 1e3).toFixed(2) + " ms"));
    }
    if (info && info.sky) parts.push(info.sky.used + " of " + info.sky.seen + " satellites in use");
    if (base) {
      const diff = Date.now() - serverNow();
      parts.push("your clock " + (diff >= 0 ? "+" : "−") + Math.abs(diff).toFixed(0) + " ms (±" + (base.rtt / 2).toFixed(0) + ")");
    }
    $("facts").textContent = parts.join("  ·  ");
  }
  async function loadInfo() {
    try { const r = await fetch("/api/public", { cache: "no-store" }); if (r.ok) info = await r.json(); } catch (e) { /* keep the last one */ }
  }

  /* ---------- globe ---------- */
  let land = null;
  const cv = $("globe"), g = mode === "full" ? cv.getContext("2d") : null;
  let W = 0, H = 0, dpr = 1;
  const phone = matchMedia("(max-width: 800px)");
  const sideways = matchMedia("(max-height: 520px) and (min-width: 560px)");
  let geo = { R: 100, cx: 0, cy: 0 };
  function size() {
    dpr = Math.min(2, devicePixelRatio || 1);
    W = cv.clientWidth; H = cv.clientHeight;
    cv.width = W * dpr; cv.height = H * dpr;
    geo = geometry();
    placeControls();
  }
  function placeControls() {
    const b = $("recenter"), h = $("hint");
    if (!b || !h) return;
    b.style.left = Math.min(W - 52, geo.cx + geo.R * 1.2) + "px";
    b.style.top = Math.min(H - 52, geo.cy + geo.R * 0.9) + "px";
    h.style.left = geo.cx + "px";
    h.style.top = geo.cy + geo.R * 1.08 + 8 + "px";
  }
  // Where the globe goes. On a phone it sits between the clock at the top and the form card below.
  function geometry() {
    if (phone.matches && !sideways.matches) {
      const top = document.querySelector(".readout").getBoundingClientRect().bottom;
      const card = document.querySelector(".card").getBoundingClientRect().top + scrollY;  // where the card sits when not scrolled
      const room = Math.max(120, card - top - 6);
      const R = Math.max(48, Math.min(W * 0.27, room / 2 / 1.25));
      // sit a little low: the outer satellites may slip behind the glass card, never behind the clock text
      return { R, cx: W / 2, cy: top + 3 + room / 2 + R * 0.3 };
    }
    const room = H - (H < 520 ? 90 : 190);            // keep clear of the clock
    const R = Math.min(W, room) / 2 / 1.9;
    return { R, cx: W / 2, cy: room / 2 };
  }
  /* ---------- turning the globe by hand ---------- */
  // The view starts on the receiver. A drag adds an offset (dLat, dLon); after letting go it keeps
  // turning for a moment, and the round button brings it back.
  const view = { dLat: 0, dLon: 0, vLat: 0, vLon: 0, drag: null, homing: false, sway: 1, last: 0, awayShown: false };
  const home = () => (info && info.sky ? { lat: info.sky.lat, lon: info.sky.lon } : { lat: 20, lon: 10 });
  const clampLat = (d) => Math.max(-85 - home().lat, Math.min(85 - home().lat, d));
  const wrap = (d) => ((((d + 180) % 360) + 360) % 360) - 180;
  const away = () => Math.abs(view.dLat) + Math.abs(view.dLon) > 1;
  function hideHint() { const h = $("hint"); if (h) h.classList.add("gone"); }
  function recenter() { view.vLat = view.vLon = 0; view.homing = true; }
  function setupTouch() {
    cv.addEventListener("pointerdown", (e) => {
      if (e.button !== undefined && e.button > 0) return;
      cv.setPointerCapture(e.pointerId);
      view.drag = { x: e.clientX, y: e.clientY, t: performance.now() };
      view.vLat = view.vLon = 0; view.homing = false;
      cv.classList.add("grabbing"); hideHint();
    });
    cv.addEventListener("pointermove", (e) => {
      const d = view.drag;
      if (!d) return;
      const now = performance.now(), dt = Math.max(1, now - d.t);
      const k = 180 / Math.PI / geo.R;                  // degrees per pixel: the surface follows the finger
      const lat0 = home().lat + view.dLat;
      const dLon = -(e.clientX - d.x) * k / Math.max(0.35, Math.cos(lat0 * R2D));
      const dLat = (e.clientY - d.y) * k;
      view.dLon = wrap(view.dLon + dLon);
      const before = view.dLat;
      view.dLat = clampLat(view.dLat + dLat);
      const cap = (v) => Math.max(-0.6, Math.min(0.6, v));
      view.vLon = cap(0.6 * view.vLon + 0.4 * dLon / dt);
      view.vLat = cap(0.6 * view.vLat + 0.4 * (view.dLat - before) / dt);
      d.x = e.clientX; d.y = e.clientY; d.t = now;
    });
    const end = () => {
      if (!view.drag) return;
      if (performance.now() - view.drag.t > 90 || reduce) view.vLat = view.vLon = 0;   // held still, or no motion wanted
      view.drag = null; cv.classList.remove("grabbing");
    };
    cv.addEventListener("pointerup", end);
    cv.addEventListener("pointercancel", end);
    cv.addEventListener("dblclick", recenter);
    $("recenter").addEventListener("click", recenter);
    setTimeout(hideHint, 7000);
    $("hint").hidden = false;
  }
  function step(dt) {
    if (!view.drag) {
      if (view.homing) {
        const f = Math.min(1, dt / 160);
        view.dLon = wrap(view.dLon - view.dLon * f); view.dLat -= view.dLat * f;
        if (!away()) { view.dLon = view.dLat = 0; view.homing = false; }
      } else if (view.vLat || view.vLon) {
        view.dLon = wrap(view.dLon + view.vLon * dt);
        const before = view.dLat; view.dLat = clampLat(view.dLat + view.vLat * dt);
        if (view.dLat === before) view.vLat = 0;
        const f = Math.exp(-dt / 320); view.vLon *= f; view.vLat *= f;
        if (Math.abs(view.vLon) < 0.002 && Math.abs(view.vLat) < 0.002) view.vLon = view.vLat = 0;
      }
    }
    const idle = !view.drag && !view.homing && !away() && !view.vLat && !view.vLon;
    view.sway += ((idle ? 1 : 0) - view.sway) * Math.min(1, dt / 500);   // the gentle sway only runs at home
    const shown = away();
    if (shown !== view.awayShown) { view.awayShown = shown; $("recenter").hidden = !shown; }
  }
  function project(lat, lon, lat0, lon0, r) {
    const p = lat * R2D, dl = (lon - lon0) * R2D, p0 = lat0 * R2D;
    const x = Math.cos(p) * Math.sin(dl);
    const y = Math.cos(p0) * Math.sin(p) - Math.sin(p0) * Math.cos(p) * Math.cos(dl);
    const z = Math.sin(p0) * Math.sin(p) + Math.cos(p0) * Math.cos(p) * Math.cos(dl);
    return [x * r, y * r, z * r];
  }
  // not to scale: orbits are drawn on a compressed shell so they stay on screen next to the globe
  const shellR = (alt) => Math.min(1.85, 1 + 0.5 * Math.pow(alt / 20200, 0.6));
  function draw(t) {
    if (document.hidden) return;
    const sky = info && info.sky;
    const h = home(), sway = reduce ? 0 : view.sway;
    const lat0 = Math.max(-85, Math.min(85, h.lat + view.dLat + sway * Math.sin(t / 9000) * 3));
    const lon0 = h.lon + view.dLon + sway * Math.sin(t / 13000) * 6;
    const { R, cx, cy } = geo;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    // atmosphere and ocean
    const halo = g.createRadialGradient(cx, cy, R * 0.9, cx, cy, R * 1.25);
    halo.addColorStop(0, "rgba(90,169,255,.35)"); halo.addColorStop(1, "rgba(90,169,255,0)");
    g.fillStyle = halo; g.beginPath(); g.arc(cx, cy, R * 1.25, 0, 7); g.fill();
    const sea = g.createRadialGradient(cx - R * .3, cy - R * .35, R * .1, cx, cy, R);
    sea.addColorStop(0, "#1c3a5e"); sea.addColorStop(1, "#0b1a2e");
    g.fillStyle = sea; g.beginPath(); g.arc(cx, cy, R, 0, 7); g.fill();
    // land
    if (land) {
      g.fillStyle = "#2c4f6f"; g.strokeStyle = "rgba(160,200,240,.35)"; g.lineWidth = 0.8;
      for (const ring of land) {
        let any = false; const pts = [];
        for (let i = 0; i < ring.length; i += 2) {
          const [x, y, z] = project(ring[i + 1], ring[i], lat0, lon0, 1);
          if (z >= 0) any = true;
          if (z < 0) { const l = Math.hypot(x, y) || 1; pts.push([x / l, y / l]); } else pts.push([x, y]);
        }
        if (!any) continue;
        g.beginPath();
        pts.forEach((p, i) => (i ? g.lineTo(cx + p[0] * R, cy - p[1] * R) : g.moveTo(cx + p[0] * R, cy - p[1] * R)));
        g.closePath(); g.fill(); g.stroke();
      }
    }
    // shading toward the edge
    const sh = g.createRadialGradient(cx, cy, R * .55, cx, cy, R);
    sh.addColorStop(0, "rgba(0,0,0,0)"); sh.addColorStop(1, "rgba(0,0,0,.45)");
    g.fillStyle = sh; g.beginPath(); g.arc(cx, cy, R, 0, 7); g.fill();
    if (!sky) return;
    // where the receiver is (rounded to whole degrees on the server)
    const [ox, oy, oz] = project(sky.lat, sky.lon, lat0, lon0, 1);
    const homeVisible = oz > 0.02;                      // the receiver is on the far side when turned away
    const pulse = reduce ? 0 : (t % 2000) / 2000;
    g.strokeStyle = "#e8a33d"; g.fillStyle = "#e8a33d";
    if (homeVisible) {
      g.beginPath(); g.arc(cx + ox * R, cy - oy * R, 4, 0, 7); g.fill();
      g.globalAlpha = 1 - pulse; g.beginPath(); g.arc(cx + ox * R, cy - oy * R, 4 + pulse * 18, 0, 7); g.stroke(); g.globalAlpha = 1;
    }
    // satellites on an exaggerated shell so they stay visible next to the globe
    for (const s of sky.sats) {
      const rr = shellR(s.alt_km);
      const [x, y, z] = project(s.lat, s.lon, lat0, lon0, rr);
      if (z < 0 && x * x + y * y < 1) continue; // behind the globe
      const px = cx + x * R, py = cy - y * R, col = COLORS[s.gnss] || "#8b95a7";
      g.globalAlpha = s.used ? 1 : 0.45;
      if (s.used && homeVisible) { g.strokeStyle = col; g.globalAlpha = 0.18; g.beginPath(); g.moveTo(cx + ox * R, cy - oy * R); g.lineTo(px, py); g.stroke(); g.globalAlpha = 1; }
      g.fillStyle = col; g.beginPath(); g.arc(px, py, s.used ? 3.6 : 2.6, 0, 7); g.fill();
      g.globalAlpha = s.used ? .9 : .4; g.fillStyle = "#cfd6e4"; g.font = "10px system-ui, sans-serif"; g.fillText(s.id, px + 6, py + 3);
      g.globalAlpha = 1;
    }
  }
  function frame(t) {
    const dt = view.last ? Math.min(64, t - view.last) : 16;
    view.last = t;
    if (g) { step(dt); draw(t); }
    setTimeout(() => requestAnimationFrame(frame), 33);
  }

  /* ---------- start ---------- */
  async function start() {
    tick();
    if (g) {
      setupTouch();
      size(); addEventListener("resize", size); addEventListener("load", size);
      if (window.visualViewport) visualViewport.addEventListener("resize", size);
      setTimeout(size, 600);                           // fonts and the error box can change the layout
      fetch("/login-assets/land.json").then((r) => r.json()).then((j) => { land = j.rings; }).catch(() => {});
      requestAnimationFrame(frame);
    }
    await Promise.all([sync(), loadInfo()]);
    facts();
    setInterval(facts, 1000);
    setInterval(loadInfo, 5000);
    setInterval(sync, 30000);
  }
  start();
})();
