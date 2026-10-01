"use strict";
(function () {
  const DATA = JSON.parse(document.getElementById("diagram-data").textContent);
  const svg = document.getElementById("canvas");
  const wrap = document.getElementById("canvas-wrap");
  const profileSelect = document.getElementById("profile");
  const searchInput = document.getElementById("search");
  const linksButton = document.getElementById("links");
  const SVG_NS = "http://www.w3.org/2000/svg";

  let profile = null;
  let view = { x: 0, y: 0, k: 1 };
  let selected = null;
  let showLinks = false;
  let nodeElements = new Map();
  let layer = null;

  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    if (attrs) for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function svgEl(tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    if (attrs) for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }
  function jump(label, id) {
    const b = el("button", { class: "jump", type: "button" }, label);
    b.addEventListener("click", () => { select(id, true); });
    return b;
  }
  function fitText(text, width, charWidth) {
    const max = Math.max(1, Math.floor((width - 8) / charWidth));
    return text.length > max ? text.slice(0, Math.max(1, max - 1)) + "…" : text;
  }

  // ---- rendering -------------------------------------------------------
  function render() {
    clear(svg);
    nodeElements = new Map();
    layer = svgEl("g", { id: "layer" });
    svg.appendChild(layer);
    if (profile.blocked) {
      const t = svgEl("text", { class: "row-label", x: 20, y: 40, "font-size": 14 });
      t.textContent = `Profile "${profile.name}" is documented but was not elaborated: ${profile.blocked.reason}`;
      layer.appendChild(t);
      const t2 = svgEl("text", { class: "row-label", x: 20, y: 64 });
      t2.textContent = "No instance boxes are drawn because no instance data exists. See the Unreached and Provenance tabs.";
      layer.appendChild(t2);
      return;
    }
    const L = profile.layout;
    const rows = Object.entries(L.rows).sort((a, b) => Number(a[0]) - Number(b[0]));
    for (const [depth, row] of rows) {
      const t = svgEl("text", { class: "row-label", x: 6, y: row.top + 12 });
      t.textContent = "depth " + depth;
      layer.appendChild(t);
    }
    const edges = svgEl("g", { id: "edges" });
    const links = svgEl("g", { id: "slinks", style: showLinks ? "" : "display:none" });
    const nodes = svgEl("g", { id: "nodes" });
    layer.appendChild(edges); layer.appendChild(links); layer.appendChild(nodes);
    for (const inst of profile.instances) {
      const p = L.nodes[String(inst.id)];
      if (inst.parent !== null) {
        const q = L.nodes[String(inst.parent)];
        const x1 = q.x + q.w / 2, y1 = q.y + q.h, x2 = p.x + p.w / 2, y2 = p.y;
        const my = (y1 + y2) / 2;
        edges.appendChild(svgEl("path", { class: "edge", d: `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}` }));
      }
      const mod = profile.modules[inst.module];
      const g = svgEl("g", { class: "node " + mod.category, tabindex: "0", role: "button", "data-id": inst.id });
      g.setAttribute("aria-label", `${inst.path}, module ${inst.module}, ${mod.loc} lines`);
      g.appendChild(svgEl("rect", { x: p.x, y: p.y, width: p.w, height: p.h }));
      const t1 = svgEl("text", { class: "inst", x: p.x + 5, y: p.y + 14, "font-size": 12 });
      t1.textContent = fitText(inst.name, p.w, 7);
      g.appendChild(t1);
      if (p.h >= 30) {
        const t2 = svgEl("text", { class: "mod", x: p.x + 5, y: p.y + 27, "font-size": 10.5 });
        t2.textContent = fitText(mod.orig_name + (mod.specialization ? " #" + mod.specialization : ""), p.w, 6.1);
        g.appendChild(t2);
      }
      if (p.h >= 44) {
        const t3 = svgEl("text", { class: "loc", x: p.x + 5, y: p.y + p.h - 6, "font-size": 10 });
        t3.textContent = fitText(`${mod.loc} LOC` + (mod.opaque ? " · opaque" : "") + (inst.gen_scope ? " · " + inst.gen_scope : ""), p.w, 5.8);
        g.appendChild(t3);
      }
      const title = svgEl("title");
      title.textContent = `${inst.path}\n${inst.module} — ${mod.loc} LOC (${mod.category})`;
      g.appendChild(title);
      g.addEventListener("click", (e) => { e.stopPropagation(); select(inst.id, false); });
      g.addEventListener("focus", () => { select(inst.id, false); });
      g.addEventListener("dblclick", (e) => { e.stopPropagation(); zoomTo(inst.id); });
      nodes.appendChild(g);
      nodeElements.set(inst.id, g);
    }
    for (const [a, b, count] of L.sibling_links) {
      const pa = L.nodes[String(a)], pb = L.nodes[String(b)];
      const x1 = pa.x + pa.w / 2, x2 = pb.x + pb.w / 2, y = Math.max(pa.y + pa.h, pb.y + pb.h);
      const bulge = 14 + Math.min(40, Math.abs(x2 - x1) / 8);
      const path = svgEl("path", { class: "slink", d: `M${x1},${y} C${x1},${y + bulge} ${x2},${y + bulge} ${x2},${y}` });
      const title = svgEl("title");
      title.textContent = `${profile.instances[a].path} ↔ ${profile.instances[b].path}: ${count} shared net(s)`;
      path.appendChild(title);
      links.appendChild(path);
    }
    applyView();
  }

  function applyView() {
    if (layer) layer.setAttribute("transform", `translate(${view.x},${view.y}) scale(${view.k})`);
  }
  function fit() {
    const L = profile.layout;
    if (!L.width || !L.height) { view = { x: 0, y: 0, k: 1 }; applyView(); return; }
    const W = wrap.clientWidth || 800, H = wrap.clientHeight || 600;
    const k = Math.min(W / L.width, H / L.height, 1.6);
    view = { k, x: (W - L.width * k) / 2, y: (H - L.height * k) / 2 };
    applyView();
  }
  function subtreeBounds(id) {
    const L = profile.layout;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    const stack = [id];
    while (stack.length) {
      const cur = stack.pop();
      const p = L.nodes[String(cur)];
      minX = Math.min(minX, p.x); minY = Math.min(minY, p.y);
      maxX = Math.max(maxX, p.x + p.w); maxY = Math.max(maxY, p.y + p.h);
      for (const c of profile.instances[cur].children) stack.push(c);
    }
    return { x: minX - 30, y: minY - 30, w: maxX - minX + 60, h: maxY - minY + 60 };
  }
  function zoomTo(id) {
    const b = subtreeBounds(id);
    const W = wrap.clientWidth || 800, H = wrap.clientHeight || 600;
    const k = Math.min(W / b.w, H / b.h, 2.5);
    view = { k, x: (W - b.w * k) / 2 - b.x * k, y: (H - b.h * k) / 2 - b.y * k };
    applyView();
  }
  function ensureVisible(id) {
    const p = profile.layout.nodes[String(id)];
    const W = wrap.clientWidth || 800, H = wrap.clientHeight || 600;
    const sx = p.x * view.k + view.x, sy = p.y * view.k + view.y;
    const sw = p.w * view.k, sh = p.h * view.k;
    if (sx < 0) view.x -= sx - 20; else if (sx + sw > W) view.x -= sx + sw - W + 20;
    if (sy < 0) view.y -= sy - 20; else if (sy + sh > H) view.y -= sy + sh - H + 20;
    applyView();
  }

  // ---- selection and details --------------------------------------------
  function select(id, focusNode) {
    selected = id;
    for (const [nid, g] of nodeElements) g.classList.toggle("selected", nid === id);
    renderDetails(id);
    showTab("details");
    ensureVisible(id);
    if (focusNode) nodeElements.get(id).focus({ preventScroll: true });
  }
  function renderDetails(id) {
    const panel = document.getElementById("tab-details");
    clear(panel);
    const inst = profile.instances[id];
    const mod = profile.modules[inst.module];
    const dl = el("dl");
    const add = (k, v) => { dl.appendChild(el("dt", null, k)); const dd = el("dd"); if (typeof v === "string") dd.textContent = v; else dd.appendChild(v); dl.appendChild(dd); };
    add("Instance", el("code", null, inst.path));
    add("Module", el("code", null, mod.orig_name + (mod.specialization ? "  (specialization " + mod.specialization + ")" : "")));
    add("Category", (() => { const s = el("span", { class: "badge " + mod.category }, mod.category); return s; })());
    if (mod.opaque) add("Opaque", "Vendor primitive: internals were NOT elaborated; only the stub's parameter and port names.");
    if (inst.gen_scope) add("Generate scope", el("code", null, inst.gen_scope));
    add("Definition", el("code", null, `${mod.source}:${mod.line}-${mod.end_line}`));
    add("LOC", `${mod.loc} (${DATA.loc_metric.name})`);
    add("Instantiated at", el("code", null, `${inst.source}:${inst.line}`));
    add("Instances of module", String(mod.instance_count));
    const tl = el("div"); tl.appendChild(el("div", null, mod.tldr || "(no summary available)"));
    tl.appendChild(el("div", { class: "mono", style: "color:var(--muted)" }, "source: " + mod.tldr_source));
    add("TL;DR", tl);
    panel.appendChild(dl);
    if (inst.parent !== null) {
      panel.appendChild(el("h4", null, "Parent"));
      const ul = el("ul", { class: "plain" }); const li = el("li"); li.appendChild(jump(profile.instances[inst.parent].path, inst.parent)); ul.appendChild(li); panel.appendChild(ul);
    }
    panel.appendChild(el("h4", null, `Child instances (${inst.children.length})`));
    const ul = el("ul", { class: "plain" });
    const order = (profile.layout.order[String(id)] || inst.children);
    for (const c of order) { const ci = profile.instances[c]; const li = el("li"); li.appendChild(jump(ci.name, c)); li.appendChild(el("span", { class: "mono", style: "color:var(--muted)" }, "  " + ci.module + " · " + profile.modules[ci.module].loc + " LOC")); ul.appendChild(li); }
    if (!order.length) ul.appendChild(el("li", { class: "note" }, "leaf instance"));
    panel.appendChild(ul);
    const others = profile.instances.filter((o) => o.module === inst.module && o.id !== id);
    if (others.length) {
      panel.appendChild(el("h4", null, `Other instances of ${mod.orig_name} (${others.length})`));
      const ul2 = el("ul", { class: "plain" });
      for (const o of others.slice(0, 60)) { const li = el("li"); li.appendChild(jump(o.path, o.id)); ul2.appendChild(li); }
      if (others.length > 60) ul2.appendChild(el("li", { class: "note" }, `… ${others.length - 60} more (use search)`));
      panel.appendChild(ul2);
    }
    if (inst.nets.length) {
      panel.appendChild(el("h4", null, `Parent-scope nets on pins (${inst.nets.length})`));
      panel.appendChild(el("div", { class: "mono", style: "color:var(--muted); word-break: break-all" }, inst.nets.join(", ")));
    }
  }

  // ---- side tabs --------------------------------------------------------
  function showTab(name) {
    for (const b of document.querySelectorAll("nav.tabs button")) b.setAttribute("aria-selected", String(b.dataset.tab === name));
    for (const s of document.querySelectorAll("section.tab")) s.classList.toggle("active", s.id === "tab-" + name);
  }
  function renderModules() {
    const panel = document.getElementById("tab-modules"); clear(panel);
    const table = el("table"); const thead = el("thead"); const hr = el("tr");
    for (const h of ["Module", "Cat.", "LOC", "Inst.", "Source"]) hr.appendChild(el("th", null, h));
    thead.appendChild(hr); table.appendChild(thead);
    const tbody = el("tbody");
    const names = Object.keys(profile.modules).sort((a, b) => profile.modules[b].loc - profile.modules[a].loc || a.localeCompare(b));
    for (const name of names) {
      const m = profile.modules[name]; const tr = el("tr");
      const td1 = el("td"); const first = profile.instances.find((i) => i.module === name);
      td1.appendChild(jump(m.orig_name + (m.specialization ? " #" + m.specialization : ""), first.id)); tr.appendChild(td1);
      const td2 = el("td"); td2.appendChild(el("span", { class: "badge " + m.category }, m.category === "simulation-only" ? "sim" : m.category === "vendor-opaque" ? "vendor" : m.category)); tr.appendChild(td2);
      tr.appendChild(el("td", null, String(m.loc)));
      tr.appendChild(el("td", null, String(m.instance_count)));
      tr.appendChild(el("td", { class: "mono" }, `${m.source}:${m.line}`));
      tbody.appendChild(tr);
    }
    table.appendChild(tbody); panel.appendChild(table);
  }
  function renderPackages() {
    const panel = document.getElementById("tab-packages"); clear(panel);
    panel.appendChild(el("p", { class: "note" }, "Packages are supplemental source information, not instances; they are not drawn as boxes."));
    if (!profile.packages.length) { panel.appendChild(el("p", { class: "note" }, "No packages in this profile.")); return; }
    const ul = el("ul", { class: "plain" });
    for (const p of profile.packages) {
      const li = el("li"); li.appendChild(el("code", null, p.name)); li.appendChild(el("span", null, ` · ${p.loc} LOC · `)); li.appendChild(el("span", { class: "mono" }, `${p.source}:${p.line}-${p.end_line}`));
      if (p.tldr) li.appendChild(el("div", { class: "note" }, p.tldr)); ul.appendChild(li);
    }
    panel.appendChild(ul);
  }
  function renderUnreached() {
    const panel = document.getElementById("tab-unreached"); clear(panel);
    panel.appendChild(el("p", { class: "note" }, profile.blocked ? `Profile "${profile.name}" was not elaborated, so every module definition declared under ${DATA.rtl_roots.join(", ")} is unaccounted for here.` : `Module definitions (name plus source file) declared under ${DATA.rtl_roots.join(", ")} that are NOT instantiated below ${profile.top} in profile "${profile.name}". Backends sharing a module name in different files are separate definitions; only the elaborated file counts as reached. They are listed, not drawn: no instance is fabricated.`));
    const ul = el("ul", { class: "plain" });
    for (const u of profile.unreached_modules) { const li = el("li"); li.appendChild(el("code", null, u.name)); li.appendChild(el("span", { class: "mono", style: "color:var(--muted)" }, ` · ${u.loc} LOC · ${u.source}:${u.line}`)); ul.appendChild(li); }
    if (!profile.unreached_modules.length) ul.appendChild(el("li", { class: "note" }, "Every project RTL module definition is instantiated in this profile."));
    panel.appendChild(ul);
    panel.appendChild(el("h4", null, "Across all documented profiles"));
    const never = DATA.cross_profile.unreached_in_every_profile;
    if (!never.length) panel.appendChild(el("p", { class: "note" }, "Every project RTL module definition (name plus source file) is reached by at least one documented profile."));
    else { const ul2 = el("ul", { class: "plain" }); for (const u of never) { const li = el("li"); li.appendChild(el("code", null, u.name)); li.appendChild(el("span", { class: "mono", style: "color:var(--muted)" }, ` · ${u.source}:${u.line}`)); ul2.appendChild(li); } panel.appendChild(ul2); }
  }
  function renderProvenance() {
    const panel = document.getElementById("tab-provenance"); clear(panel);
    const dl = el("dl");
    const add = (k, v) => { dl.appendChild(el("dt", null, k)); dl.appendChild(el("dd", { class: "mono" }, v)); };
    add("Project", DATA.project);
    add("Repository head", DATA.repository_head);
    add("Profile", `${profile.name} (${profile.kind})`);
    add("Top", profile.top);
    add("Source owner", profile.source_origin);
    add("Defines", profile.defines.join(" ") || "(none)");
    add("Opaque", profile.opaque_modules.length ? profile.opaque_modules.map((m) => `${m} (${(profile.opaque_boundaries || {})[m] ?? "?"} instances)`).join(", ") : "(none)");
    add("Verilator", profile.verilator.version);
    add("Warnings", String(profile.verilator.warnings));
    add("Config", DATA.config_path);
    panel.appendChild(dl);
    panel.appendChild(el("h4", null, "Warning policy"));
    panel.appendChild(el("p", { class: "note" }, profile.verilator.policy || "-Wno-fatal keeps the front end running for metadata extraction only; this record is not lint, timing or physical approval."));
    const warnLines = profile.verilator.warning_lines || [];
    const diagLines = profile.verilator.diagnostics || [];
    panel.appendChild(el("h4", null, `Retained Verilator warnings (${profile.verilator.warnings})`));
    if (!warnLines.length && profile.verilator.warning_lines === undefined) panel.appendChild(el("p", { class: "note" }, "This model predates verbatim warning retention; only the count was recorded. Regenerate to retain text."));
    else if (!warnLines.length) panel.appendChild(el("p", { class: "note" }, "No warnings were emitted."));
    else panel.appendChild(el("pre", { class: "mono", style: "white-space: pre-wrap; word-break: break-all" }, warnLines.join("\n")));
    if (diagLines.length) {
      panel.appendChild(el("h4", null, `Flagged error/other diagnostics (${diagLines.length} lines)`));
      panel.appendChild(el("pre", { class: "mono", style: "white-space: pre-wrap; word-break: break-all" }, diagLines.join("\n")));
    }
    if (profile.blocked) {
      panel.appendChild(el("h4", null, "Blocked elaboration"));
      panel.appendChild(el("p", { class: "note" }, profile.blocked.reason));
      panel.appendChild(el("pre", { class: "mono", style: "white-space: pre-wrap; word-break: break-all" }, profile.blocked.error_excerpt || "(no error excerpt)"));
    }
    panel.appendChild(el("p", { class: "note" }, profile.summary));
    panel.appendChild(el("h4", null, "Elaboration command (repository-relative)"));
    panel.appendChild(el("pre", { class: "mono", style: "white-space: pre-wrap; word-break: break-all" }, profile.verilator.command.join(" ")));
    const closure = profile.closure || { origin: "profile sources only (pre-closure model)", complete: false };
    panel.appendChild(el("h4", null, `Input closure (${profile.sources.length} files) with SHA-256`));
    panel.appendChild(el("p", { class: "note" }, `Origin: ${closure.origin}. ${closure.complete ? "Complete: every file Verilator read is listed." : "NOT claimed complete."} ${closure.note || ""}`));
    if (closure.unresolved_includes && closure.unresolved_includes.length) panel.appendChild(el("p", { class: "mono", style: "color:var(--muted)" }, "Unresolved includes: " + closure.unresolved_includes.join(", ")));
    const ul = el("ul", { class: "plain" });
    for (const s of profile.sources) { const li = el("li", { class: "mono" }); li.textContent = `${s.path} (${s.lines} lines${s.role === "opaque-stub" ? ", opaque stub" : ""})`; li.appendChild(el("div", { style: "color:var(--muted); word-break: break-all" }, s.sha256)); ul.appendChild(li); }
    panel.appendChild(ul);
    panel.appendChild(el("h4", null, "Statistics"));
    const st = profile.stats; panel.appendChild(el("p", { class: "mono" }, `${st.instances} instances · ${st.modules} module specializations · ${st.packages} packages · depth ${st.max_depth} · ${st.unreached_modules} unreached`));
  }
  function renderLegend() {
    const panel = document.getElementById("tab-legend"); clear(panel);
    panel.appendChild(el("h4", null, "Boxes"));
    panel.appendChild(el("p", { class: "note" }, "One box per elaborated instance. Repeated instances of one module each get their own box with identical size. Vertical position is hierarchy depth; children sit below their parent and are ordered so siblings sharing nets are adjacent."));
    const lg = el("div", { class: "legend" });
    for (const [cls, label] of [["product", "project product RTL"], ["common", "common RTL"], ["simulation-only", "simulation-only / DV"], ["vendor-opaque", "opaque vendor boundary (dashed)"], ["other", "other"]]) {
      const s = el("span"); const i = el("i"); i.style.background = `var(--${cls === "simulation-only" ? "sim" : cls === "vendor-opaque" ? "vendor" : cls})`; s.appendChild(i); s.appendChild(document.createTextNode(label)); lg.appendChild(s);
    }
    panel.appendChild(lg);
    panel.appendChild(el("h4", null, "LOC metric"));
    panel.appendChild(el("p", { class: "note" }, DATA.loc_metric.definition));
    panel.appendChild(el("h4", null, "Area scaling"));
    const a = DATA.area_scaling;
    panel.appendChild(el("p", { class: "note" }, a.definition));
    panel.appendChild(el("p", { class: "mono" }, `min ${a.min_area_px2} px², max ${a.max_area_px2} px², loc_scale ${a.loc_scale}, aspect ${a.aspect_ratio}`));
    panel.appendChild(el("h4", null, "Sibling links"));
    panel.appendChild(el("p", { class: "note" }, `Dashed violet arcs join sibling instances whose pins reference the same parent-scope net. Nets reaching more than ${DATA.sibling_link_max_fanout} siblings (clocks, resets, broadcast buses) are not drawn. Toggle with the button or the l key.`));
    panel.appendChild(el("h4", null, "Keyboard"));
    panel.appendChild(el("p", { class: "note" }, "Tab moves between boxes in elaboration order. Arrow keys move to parent (↑), first child (↓) and neighbouring siblings (←/→). Enter opens details, z zooms to the selected subtree, f fits, + and - zoom, l toggles links, / focuses search, Escape clears the search and selection."));
  }

  // ---- search -------------------------------------------------------------
  function applySearch() {
    const q = searchInput.value.trim().toLowerCase();
    let first = null; let hits = 0;
    for (const inst of profile.instances) {
      const g = nodeElements.get(inst.id);
      const mod = profile.modules[inst.module];
      const hit = q && (inst.path.toLowerCase().includes(q) || mod.orig_name.toLowerCase().includes(q) || inst.module.toLowerCase().includes(q));
      g.classList.toggle("hit", Boolean(hit));
      g.classList.toggle("dim", Boolean(q) && !hit);
      if (hit) { hits += 1; if (first === null) first = inst.id; }
    }
    searchInput.setAttribute("aria-description", q ? `${hits} matching instances` : "");
    if (first !== null) ensureVisible(first);
    return first;
  }

  // ---- interaction --------------------------------------------------------
  let drag = null;
  svg.addEventListener("mousedown", (e) => { drag = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y }; svg.classList.add("dragging"); });
  window.addEventListener("mousemove", (e) => { if (!drag) return; view.x = drag.vx + (e.clientX - drag.x); view.y = drag.vy + (e.clientY - drag.y); applyView(); });
  window.addEventListener("mouseup", () => { drag = null; svg.classList.remove("dragging"); });
  svg.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = svg.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    const factor = Math.exp(-e.deltaY * 0.0015);
    const k = Math.min(6, Math.max(0.05, view.k * factor));
    view.x = mx - (mx - view.x) * (k / view.k); view.y = my - (my - view.y) * (k / view.k); view.k = k; applyView();
  }, { passive: false });
  svg.addEventListener("click", () => { /* background click keeps selection */ });
  function zoomBy(f) { const W = wrap.clientWidth, H = wrap.clientHeight; const k = Math.min(6, Math.max(0.05, view.k * f)); view.x = W / 2 - (W / 2 - view.x) * (k / view.k); view.y = H / 2 - (H / 2 - view.y) * (k / view.k); view.k = k; applyView(); }

  document.addEventListener("keydown", (e) => {
    const inInput = e.target === searchInput || e.target.tagName === "SELECT";
    if (e.key === "/" && !inInput) { e.preventDefault(); searchInput.focus(); searchInput.select(); return; }
    if (e.key === "Escape") { searchInput.value = ""; applySearch(); if (inInput) svg.focus(); return; }
    if (inInput) { if (e.key === "Enter" && e.target === searchInput) { const first = applySearch(); if (first !== null) select(first, true); } return; }
    if (e.key === "f") { fit(); return; }
    if (e.key === "l") { toggleLinks(); return; }
    if (e.key === "+" || e.key === "=") { zoomBy(1.25); return; }
    if (e.key === "-") { zoomBy(0.8); return; }
    if (!profile.instances.length) return;  // blocked profile: nothing to navigate
    if (selected === null) { if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Enter"].includes(e.key)) { e.preventDefault(); select(0, true); } return; }
    const inst = profile.instances[selected];
    if (!inst) return;
    if (e.key === "z") { zoomTo(selected); return; }
    if (e.key === "Enter") { showTab("details"); return; }
    if (e.key === "ArrowUp" && inst.parent !== null) { e.preventDefault(); select(inst.parent, true); }
    else if (e.key === "ArrowDown" && inst.children.length) { e.preventDefault(); select((profile.layout.order[String(selected)] || inst.children)[0], true); }
    else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && inst.parent !== null) {
      e.preventDefault();
      const sibs = profile.layout.order[String(inst.parent)] || profile.instances[inst.parent].children;
      const i = sibs.indexOf(selected); const j = e.key === "ArrowLeft" ? i - 1 : i + 1;
      if (j >= 0 && j < sibs.length) select(sibs[j], true);
    }
  });
  function toggleLinks() { showLinks = !showLinks; linksButton.setAttribute("aria-pressed", String(showLinks)); const g = document.getElementById("slinks"); if (g) g.style.display = showLinks ? "" : "none"; }
  linksButton.addEventListener("click", toggleLinks);
  document.getElementById("fit").addEventListener("click", fit);
  searchInput.addEventListener("input", applySearch);
  for (const b of document.querySelectorAll("nav.tabs button")) b.addEventListener("click", () => showTab(b.dataset.tab));

  function loadProfile(index) {
    profile = DATA.profiles[index];
    selected = null;
    const s = document.getElementById("summary"); clear(s);
    s.appendChild(el("span", null, profile.blocked ? `${profile.kind} · top ${profile.top} · BLOCKED: not elaborated` : `${profile.kind} · top ${profile.top} · ${profile.stats.instances} instances · ${profile.stats.modules} modules · depth ${profile.stats.max_depth}` + (profile.opaque_modules.length ? ` · opaque: ${profile.opaque_modules.join(",")}` : "")));
    render(); fit(); renderModules(); renderPackages(); renderUnreached(); renderProvenance(); renderLegend();
    clear(document.getElementById("tab-details"));
    document.getElementById("tab-details").appendChild(el("p", { class: "note" }, profile.summary + " Select an instance box for details."));
    applySearch();
    if (location.hash && profile.instances.length) {
      let path = null;
      try { path = decodeURIComponent(location.hash.slice(1)); } catch (err) { path = null; }  // malformed percent-encoding: ignore
      const hit = path === null ? undefined : profile.instances.find((i) => i.path === path);
      if (hit) select(hit.id, false);
    }
  }
  DATA.profiles.forEach((p, i) => profileSelect.appendChild(el("option", { value: String(i) }, `${p.name} (${p.kind}, ${p.top})`)));
  profileSelect.addEventListener("change", () => loadProfile(Number(profileSelect.value)));
  window.addEventListener("resize", () => { if (profile) fit(); });
  loadProfile(0);
})();
