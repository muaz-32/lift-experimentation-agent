// Lift website: theme toggle, mobile menu, the season chart, the week switcher, bar tooltips.
// Every page works without this file; it only adds interaction.
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];

  // ---- theme: two-state toggle over the system preference ----
  const meta = $('meta[name="color-scheme"]');
  const sysDark = matchMedia("(prefers-color-scheme: dark)");
  const rendered = () => (meta.content === "light dark" ? (sysDark.matches ? "dark" : "light") : meta.content);
  const btn = $(".theme-btn");
  const label = () => btn && btn.setAttribute("aria-label", `Switch to ${rendered() === "dark" ? "light" : "dark"} mode`);
  if (btn) {
    label();
    btn.addEventListener("click", () => {
      const target = rendered() === "dark" ? "light" : "dark";
      const system = sysDark.matches ? "dark" : "light";
      try { target === system ? localStorage.removeItem("color-scheme") : localStorage.setItem("color-scheme", target); } catch {}
      meta.content = target === system ? "light dark" : target;
      label();
    });
    sysDark.addEventListener("change", label);
    addEventListener("storage", (e) => { if (e.key === "color-scheme") { meta.content = e.newValue ?? "light dark"; label(); } });
  }

  // ---- mobile menu ----
  const menuBtn = $(".menu-btn"), menu = $("#mobile-nav");
  if (menuBtn && menu) menuBtn.addEventListener("click", () => {
    const open = menu.hidden;
    menu.hidden = !open;
    menuBtn.setAttribute("aria-expanded", String(open));
  });

  // ---- week switcher (agent / checklist) ----
  $$(".seg").forEach((seg) => {
    const buttons = $$("button", seg);
    buttons.forEach((b) => b.addEventListener("click", () => {
      buttons.forEach((x) => {
        x.setAttribute("aria-pressed", String(x === b));
        const panel = document.getElementById(x.getAttribute("aria-controls"));
        if (panel) panel.hidden = x !== b;
      });
    }));
  });

  // ---- bar tooltips ----
  $$(".bars").forEach((bars) => {
    const tip = document.createElement("div"); tip.className = "tip"; tip.hidden = true;
    bars.style.position = "relative"; bars.appendChild(tip);
    $$(".bar", bars).forEach((b) => {
      const show = () => {
        tip.innerHTML = "";
        const th = document.createElement("div"); th.className = "th"; th.textContent = b.dataset.metric; tip.appendChild(th);
        const r = document.createElement("div"); r.className = "row";
        r.innerHTML = `<span class="key k-${b.classList.contains("agent") ? "s1" : "s2"}"></span><b></b><span></span>`;
        r.children[1].textContent = b.dataset.pct + "%"; r.children[2].textContent = b.dataset.say; tip.appendChild(r);
        tip.hidden = false;
        const cr = bars.getBoundingClientRect(), br = b.getBoundingClientRect();
        tip.style.left = Math.max(0, Math.min(cr.width - tip.offsetWidth, br.left - cr.left + (br.width * b.dataset.pct) / 100 - 40)) + "px";
        tip.style.top = br.top - cr.top - tip.offsetHeight - 8 + "px";
      };
      b.addEventListener("pointerenter", show); b.addEventListener("focus", show);
      b.addEventListener("pointerleave", () => (tip.hidden = true)); b.addEventListener("blur", () => (tip.hidden = true));
    });
  });

  // ---- season chart ----
  const box = $("#chart"), src = $("#chart-data");
  if (!box || !src) return;
  const D = JSON.parse(src.textContent);
  const NS = "http://www.w3.org/2000/svg";
  const sv = (tag, attrs = {}) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
  const money = (x) => (x < 0 ? "−$" : "$") + Math.abs(Math.round(x)).toLocaleString("en-US");
  const short = (x) => { const a = Math.abs(x); const s = a >= 1e6 ? (a / 1e6).toFixed(1) + "M" : a >= 1e3 ? Math.round(a / 1e3) + "k" : String(Math.round(a)); return (x < 0 ? "−$" : "$") + s; };
  const SERIES = D.series, days = D.days;
  const tip = document.createElement("div"); tip.className = "tip"; tip.hidden = true; box.appendChild(tip);
  let focusX = null;

  function draw() {
    const W = box.clientWidth, narrow = W < 620;
    const H = narrow ? 300 : 380;
    const m = { top: 32, right: narrow ? 14 : 150, bottom: 30, left: 50 };
    const iw = W - m.left - m.right, ih = H - m.top - m.bottom;
    const all = SERIES.flatMap((s) => s.data);
    const step = 100000, yMax = Math.ceil(Math.max(...all) / step) * step, yMin = Math.min(0, Math.floor(Math.min(...all) / step) * step);
    const x = (i) => m.left + (i / days) * iw, y = (v) => m.top + ih - ((v - yMin) / (yMax - yMin)) * ih;
    const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", tabindex: "0",
      "aria-label": "Line chart of cumulative extra revenue by day for each policy. Use the left and right arrow keys to read values; the table below has the same numbers." });
    box.querySelector("svg")?.remove();
    box.prepend(svg);
    const grid = sv("g", { class: "grid" });
    for (let v = yMin; v <= yMax; v += step) {
      grid.appendChild(sv("line", { x1: m.left, x2: m.left + iw, y1: y(v), y2: y(v) }));
      const t = sv("text", { class: "tick", x: m.left - 8, y: y(v) + 4, "text-anchor": "end" }); t.textContent = short(v); svg.appendChild(t);
    }
    svg.prepend(grid);
    svg.appendChild(sv("line", { class: "axis-base", x1: m.left, x2: m.left + iw, y1: y(0), y2: y(0) }));
    for (let w = 0; w <= days / 7; w += narrow ? 2 : 1) {
      const t = sv("text", { class: "tick", x: x(w * 7), y: H - 8, "text-anchor": w === 0 ? "start" : w * 7 >= days ? "end" : "middle" });
      t.textContent = w * 7 >= days ? "End" : `Wk ${w + 1}`; svg.appendChild(t);
    }
    let prevEnd = -Infinity, row = 0;
    for (const b of D.bugs) {
      const i = b.start_day - D.start_day; if (i <= 0 || i >= days) continue;
      row = x(i) < prevEnd + 8 ? row + 1 : 0;
      const ty = m.top - 12 + row * 16;
      svg.appendChild(sv("line", { class: "mark-line", x1: x(i), x2: x(i), y1: ty + 4, y2: m.top + ih }));
      const t = sv("text", { class: "mark-text", x: x(i) + 5, y: ty });
      t.textContent = narrow ? "bug" : b.label;
      svg.appendChild(t);
      prevEnd = x(i) + 5 + t.getComputedTextLength();
    }
    const ends = [];
    for (const s of SERIES) {
      const d = s.data.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
      svg.appendChild(sv("path", { class: "series " + s.cls, d }));
      const i = s.data.length - 1;
      svg.appendChild(sv("circle", { class: "end-dot", cx: x(i), cy: y(s.data[i]), r: 4, fill: `var(--${s.cls})` }));
      ends.push({ s, i, yy: y(s.data[i]) });
    }
    if (!narrow) {
      ends.sort((a, b) => a.yy - b.yy);
      let last = -Infinity;
      for (const e of ends) {
        const atEdge = e.i === days;
        const ly = atEdge ? Math.max(e.yy + 4, last + 30) : e.yy - 12;
        const t = sv("text", { class: "end-label", x: atEdge ? x(e.i) + 10 : x(e.i), y: ly, "text-anchor": atEdge ? "start" : "middle" });
        if (atEdge) {
          t.appendChild(document.createTextNode(e.s.short));
          const v = sv("tspan", { class: "v", x: x(e.i) + 10, dy: 15 }); v.textContent = short(e.s.data[e.i]); t.appendChild(v);
          last = ly + 15;
        } else t.textContent = `${e.s.short} · ${short(e.s.data[e.i])}`;
        svg.appendChild(t);
      }
    }
    const cross = sv("line", { class: "cross", y1: m.top, y2: m.top + ih, visibility: "hidden" });
    const dots = SERIES.map((s) => sv("circle", { class: "hover-dot", r: 5, fill: `var(--${s.cls})`, visibility: "hidden" }));
    svg.appendChild(cross); dots.forEach((dt) => svg.appendChild(dt));
    const hit = sv("rect", { x: m.left, y: 0, width: iw, height: H, fill: "transparent" });
    svg.appendChild(hit);
    const show = (i) => {
      i = Math.max(0, Math.min(days, i)); focusX = i;
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
      SERIES.forEach((s, k) => {
        const dt = dots[k];
        if (i < s.data.length) { dt.setAttribute("cx", x(i)); dt.setAttribute("cy", y(s.data[i])); dt.setAttribute("visibility", "visible"); }
        else dt.setAttribute("visibility", "hidden");
      });
      tip.innerHTML = "";
      const day = D.start_day + i, week = Math.min(D.weeks, Math.floor(Math.max(0, i - 1) / 7) + 1);
      const th = document.createElement("div"); th.className = "th"; th.textContent = i === 0 ? "Start of the season" : `After day ${day - 1} · week ${week}`; tip.appendChild(th);
      SERIES.filter((s) => i < s.data.length).sort((a, b) => b.data[i] - a.data[i]).forEach((s) => {
        const r = document.createElement("div"); r.className = "row";
        r.innerHTML = `<span class="key k-${s.cls}"></span><b></b><span></span>`;
        r.children[1].textContent = money(s.data[i]); r.children[2].textContent = s.short; tip.appendChild(r);
      });
      tip.hidden = false;
      const tw = tip.offsetWidth, px = x(i);
      tip.style.left = Math.max(0, Math.min(W - tw, px > W / 2 ? px - tw - 14 : px + 14)) + "px";
      tip.style.top = m.top + "px";
    };
    const hide = () => { cross.setAttribute("visibility", "hidden"); dots.forEach((dt) => dt.setAttribute("visibility", "hidden")); tip.hidden = true; };
    const fromEvent = (ev) => { const r = svg.getBoundingClientRect(); return Math.round((((ev.clientX - r.left) * (W / r.width) - m.left) / iw) * days); };
    hit.addEventListener("pointermove", (ev) => show(fromEvent(ev)));
    hit.addEventListener("pointerdown", (ev) => show(fromEvent(ev)));
    svg.addEventListener("pointerleave", hide);
    svg.addEventListener("blur", hide);
    svg.addEventListener("focus", () => show(focusX ?? days));
    svg.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") { ev.preventDefault(); show((focusX ?? days) + (ev.key === "ArrowRight" ? 1 : -1) * (ev.shiftKey ? 7 : 1)); }
      if (ev.key === "Escape") hide();
    });
  }
  draw();
  let rt, lastW = box.clientWidth;
  new ResizeObserver(() => { if (box.clientWidth === lastW) return; lastW = box.clientWidth; clearTimeout(rt); rt = setTimeout(draw, 60); }).observe(box);
})();
