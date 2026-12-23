"use strict";
const $app = document.getElementById("app");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const token = () => localStorage.getItem("octop_token") || "";
async function api(path, opts = {}) {
  const r = await fetch(path, {...opts, headers: {"Content-Type": "application/json",
    ...(token() ? {Authorization: "Bearer " + token()} : {}), ...(opts.headers || {})}});
  if (r.status === 401) { localStorage.removeItem("octop_token"); location.hash = "#/login"; throw new Error("unauthorized"); }
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.status);
  return r.json();
}
// Markdown subset: escape first, then format. Raw HTML never passes through.
function md(text) {
  return String(text || "").split("\n").map(line => {
    let t = esc(line);
    t = t.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    t = t.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/`([^`]+)`/g, "<code>$1</code>");
    if (/^\s*[-*]\s+/.test(line)) return "<li>" + t.replace(/^\s*[-*]\s+/, "") + "</li>";
    if (!line.trim()) return "";
    return "<p>" + t + "</p>";
  }).join("");
}
const PRIO = {must: "必读", read: "推荐", skim: "速览"};

function shell(active, inner) {
  return `<div class="shell"><nav class="side"><h1>🐙 Octop 空间与看板</h1>
    <h2>导航</h2>
    <a href="#/" class="${active==="home"?"on":""}">空间列表</a>
    <a href="#/dashboards" class="${active==="dash"?"on":""}">看板列表</a>
    <a href="#/settings" class="${active==="settings"?"on":""}">权限与分享</a>
    <h2>账户</h2><a href="#" id="logout">退出登录</a></nav>
    <main class="main">${inner}</main></div>`;
}
function bindShell() {
  const l = document.getElementById("logout");
  if (l) l.onclick = e => { e.preventDefault(); localStorage.removeItem("octop_token"); location.hash = "#/login"; };
}

async function viewLogin() {
  $app.innerHTML = `<div class="login"><h1>🐙 Octop 空间与看板</h1>
    <input id="name" type="text" placeholder="用户名" value="admin">
    <input id="pw" type="password" placeholder="密码">
    <div class="err" id="err"></div><button id="go">登录</button>
    <p class="meta">仅局域网 / Tailscale 访问 · 数据保存在家庭 NAS</p></div>`;
  document.getElementById("go").onclick = async () => {
    try {
      const r = await fetch("/api/auth/login", {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({name: document.getElementById("name").value,
                              password: document.getElementById("pw").value})});
      if (!r.ok) throw new Error("用户名或密码错误");
      localStorage.setItem("octop_token", (await r.json()).token);
      location.hash = "#/";
    } catch (e) { document.getElementById("err").textContent = e.message; }
  };
}

async function viewHome() {
  const {spaces} = await api("/api/spaces");
  const cards = spaces.map(s => `<div class="card"><h3>${esc(s.icon)} <a href="#/space/${esc(s.slug)}">${esc(s.title)}</a></h3>
    <p class="meta">${esc(s.description)}</p>
    <span class="badge">${esc(s.kind)}</span><span class="badge">${esc(s.visibility)}</span>
    ${(s.tags||[]).map(t => `<span class="badge">${esc(t)}</span>`).join("")}
    <p class="meta">版本 v${s.current_version} · 更新于 ${esc((s.updated_at||"").slice(0,16).replace("T"," "))}</p></div>`).join("");
  $app.innerHTML = shell("home", `<h2>空间</h2><div class="grid">${cards || "<p>暂无空间</p>"}</div>`);
  bindShell();
}

function renderBlock(b) {
  const d = b.data || {};
  switch (b.type) {
    case "heading": {
      const lvl = Math.min(Math.max(d.level || 2, 1), 3);
      const anchor = d.anchor || (d.text || "").replace(/\s+/g, "-");
      return `<h${lvl} id="${esc(anchor)}">${esc(d.text)}</h${lvl}>`;
    }
    case "paragraph": return md(d.md);
    case "entry": return `<article class="entry" data-cat="${esc(d.category)}" data-prio="${esc(d.priority)}">
      <h3><a href="${esc(d.source_url)}" target="_blank" rel="noopener noreferrer">${esc(d.title)}</a></h3>
      <p class="meta">${esc(d.date)} · ${esc(d.category)} · <span class="badge ${esc(d.priority)}">${PRIO[d.priority]||""}</span>
      · ${esc(d.source_name||"")} ${(d.tags||[]).map(t=>`<span class="badge">${esc(t)}</span>`).join("")}</p>
      ${md(d.summary_md)}${d.why_md ? "<p><strong>为何有用：</strong></p>" + md(d.why_md) : ""}
      ${d.action_md ? "<p><strong>可执行动作：</strong></p>" + md(d.action_md) : ""}</article>`;
    case "table": return `<table>${d.caption ? `<caption>${esc(d.caption)}</caption>` : ""}
      <thead><tr>${(d.columns||[]).map(c=>`<th>${esc(c)}</th>`).join("")}</tr></thead>
      <tbody>${(d.rows||[]).map(r=>"<tr>"+r.map(c=>`<td>${esc(c)}</td>`).join("")+"</tr>").join("")}</tbody></table>`;
    case "stat_row": return `<div class="stat-row">${(d.items||[]).map(i =>
      `<div class="stat"><div class="stat-v">${esc(i.value)}</div><div class="stat-l">${esc(i.label)}</div></div>`).join("")}</div>`;
    case "callout": return `<div class="callout ${esc(d.tone||"info")}">${md(d.md)}</div>`;
    case "card": return `<div class="card person" data-badges="${esc((d.badges||[]).join(","))}" data-title="${esc(d.title)}">
      <h3>${esc(d.title)}</h3><p class="meta">${esc(d.subtitle||"")}</p>
      ${(d.badges||[]).map(x=>`<span class="badge">${esc(x)}</span>`).join("")}
      <div class="detail" hidden>${md(d.detail_md)}</div></div>`;
    case "quote": return `<blockquote>${esc(d.text)}<footer class="meta">${esc(d.attribution||"")}</footer></blockquote>`;
    case "divider": return "<hr>";
    case "raw_html": {
      // Sandboxed iframe, no allow-same-origin: agent HTML cannot touch the host page.
      const srcdoc = esc(d.html || "");
      return `<iframe sandbox="allow-scripts" srcdoc="${srcdoc}" style="width:100%;border:1px solid var(--border);border-radius:8px;min-height:120px"></iframe>`;
    }
    default: return ""; // unknown block types are dropped (whitelist rendering)
  }
}

async function viewSpace(slug) {
  const sp = await api("/api/spaces/" + slug);
  const entries = sp.blocks.filter(b => b.type === "entry");
  const cats = [...new Set(entries.map(b => b.data.category))];
  const toc = sp.blocks.filter(b => b.type === "heading").map(b =>
    `<a class="l${b.data.level||2}" href="#/space/${slug}" data-anchor="${esc(b.data.anchor || (b.data.text||"").replace(/\s+/g,"-"))}">${esc(b.data.text)}</a>`).join("");
  const isCollection = sp.kind === "collection";
  $app.innerHTML = shell("home", `
    <h2>${esc(sp.icon)} ${esc(sp.title)}</h2>
    <p class="meta">${esc(sp.description)} · 版本 v${sp.current_version} · 可见范围 ${esc(sp.visibility)}
    · <a href="#" id="export">导出 HTML</a></p>
    ${toc ? `<div class="toc"><strong>目录</strong>${toc}</div>` : ""}
    <div class="filters">
      <input type="search" id="q" placeholder="搜索条目…">
      <button data-f="all" class="on">全部</button>
      ${cats.map(c => `<button data-f="cat:${esc(c)}">${esc(c)}</button>`).join("")}
      <button data-f="prio:must">只看必读</button>
    </div>
    <div id="blocks" class="${isCollection ? "grid" : ""}">${sp.blocks.map(renderBlock).join("")}</div>`);
  bindShell();
  document.getElementById("export").onclick = async e => {
    e.preventDefault();
    const r = await fetch(`/api/spaces/${slug}/export?format=html`, {method: "POST",
      headers: {Authorization: "Bearer " + token()}});
    const blob = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = slug + ".html"; a.click();
  };
  document.querySelectorAll(".toc a").forEach(a => a.onclick = e => {
    e.preventDefault();
    const el = document.getElementById(a.dataset.anchor);
    if (el) el.scrollIntoView({behavior: "smooth"});
  });
  const applyFilter = () => {
    const on = document.querySelector(".filters button.on").dataset.f;
    const q = document.getElementById("q").value.trim().toLowerCase();
    document.querySelectorAll("#blocks > *").forEach(el => {
      let show = true;
      if (on.startsWith("cat:")) show = el.dataset.cat === on.slice(4) || !el.dataset.cat;
      if (on === "prio:must") show = el.dataset.prio === "must" || !el.dataset.prio;
      if (q && !el.textContent.toLowerCase().includes(q)) show = false;
      el.style.display = show ? "" : "none";
    });
  };
  document.querySelectorAll(".filters button").forEach(b => b.onclick = () => {
    document.querySelectorAll(".filters button").forEach(x => x.classList.remove("on"));
    b.classList.add("on"); applyFilter();
  });
  document.getElementById("q").oninput = applyFilter;
  document.querySelectorAll(".card.person").forEach(card => card.onclick = () => {
    const bg = document.createElement("div"); bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal">${card.innerHTML.replace("hidden", "")}
      <p><button class="btn" id="close">关闭</button></p></div>`;
    document.body.appendChild(bg);
    bg.querySelector("#close").onclick = () => bg.remove();
    bg.onclick = e => { if (e.target === bg) bg.remove(); };
  });
}

function staleInfo(w) {
  const ageMin = (Date.now() - new Date(w.as_of).getTime()) / 60000;
  return ageMin > (w.stale_after_minutes || 1440);
}
function renderWidget(w) {
  const d = w.data || {}; const stale = staleInfo(w);
  let body = "";
  if (w.type === "stat_card") body = `<div class="stat-v">${esc(d.value)}</div><div class="stat-l">${esc(d.label||"")}</div>`;
  else if (w.type === "item_list") body = (d.items||[]).map(i =>
    `<div class="item"><div class="t">${i.link && i.link.startsWith("space:")
      ? `<a href="#/space/${esc(i.link.slice(6).split("#")[0])}">${esc(i.title)}</a>` : esc(i.title)}</div>
     <div class="d">${esc(i.detail||"")} ${i.due ? "· 截止 " + esc(i.due) : ""} ${i.status ? "· " + esc(i.status) : ""}</div></div>`).join("");
  else if (w.type === "status_board") body = (d.groups||[]).map(g =>
    `<div class="group-name">${esc(g.name)}（${(g.items||[]).length}）</div>` +
    (g.items||[]).map(i => `<div class="item"><div class="t">${esc(i.title)}</div><div class="d">${esc(i.detail||"")}</div></div>`).join("")).join("");
  else if (w.type === "notice") body = `<div class="callout">${esc(d.text||"")}</div>`;
  else if (w.type === "health") body = (d.checks||[]).map(c =>
    `<div class="item"><div class="t">${c.ok ? "✅" : "⚠️"} ${esc(c.name)}</div><div class="d">${esc(c.detail||"")}</div></div>`).join("");
  else body = `<pre>${esc(JSON.stringify(d, null, 2))}</pre>`;
  return `<section class="widget ${stale ? "stale" : ""}"><h3>${esc(w.title)}</h3>
    <div class="asof">数据截至 ${esc((w.as_of||"").slice(0,16).replace("T"," "))} · 来源 ${esc(w.source)}
    ${stale ? '<span class="stale-tag">· 已滞后，可能已变化</span>' : ""}</div>${body}</section>`;
}

async function viewDashboards() {
  const {dashboards} = await api("/api/dashboards");
  $app.innerHTML = shell("dash", `<h2>看板</h2><div class="grid">${dashboards.map(d =>
    `<div class="card"><h3><a href="#/dash/${esc(d.slug)}">${esc(d.title)}</a></h3>
     <p class="meta">${esc(d.visibility)} · 更新于 ${esc((d.updated_at||"").slice(0,16).replace("T"," "))}</p></div>`).join("")}</div>`);
  bindShell();
}
async function viewDash(slug) {
  const d = await api("/api/dashboards/" + slug);
  $app.innerHTML = shell("dash", `<h2>${esc(d.title)}</h2>
    <p class="meta">快照生成于 ${esc((d.snapshot_at||"").slice(0,16).replace("T"," "))} · 由 ${esc(d.snapshot_by||"")} 写入 · 状态快照，非实时</p>
    <div class="dash-grid">${d.widgets.map(renderWidget).join("")}</div>`);
  bindShell();
}

async function viewSettings() {
  const [{spaces}, {users}] = await Promise.all([api("/api/spaces"), api("/api/users")]);
  $app.innerHTML = shell("settings", `<h2>权限与分享</h2>
    <div class="card"><h3>成员</h3>${users.map(u =>
      `<div class="item"><div class="t">${esc(u.name)}</div><div class="d">角色 ${esc(u.role)}</div></div>`).join("")}</div>
    <p></p><div class="card"><h3>空间可见范围</h3>
    ${spaces.map(s => `<div class="item"><div class="t">${esc(s.title)}</div>
      <div class="d">${esc(s.slug)} · 当前 ${esc(s.visibility)} · 创建者 ${esc(s.created_by)}</div>
      <div class="filters">${["private","members","family"].map(v =>
        `<button data-slug="${esc(s.slug)}" data-vis="${v}" class="${s.visibility===v?"on":""}">${v}</button>`).join("")}
      <button data-share="${esc(s.slug)}">生成分享链接</button></div></div>`).join("")}
    <p class="meta" id="share-out"></p></div>`);
  bindShell();
  document.querySelectorAll("[data-vis]").forEach(b => b.onclick = async () => {
    await api("/api/spaces/" + b.dataset.slug, {method: "PATCH", body: JSON.stringify({visibility: b.dataset.vis})});
    viewSettings();
  });
  document.querySelectorAll("[data-share]").forEach(b => b.onclick = async () => {
    const r = await api(`/api/spaces/${b.dataset.share}/share`, {method: "POST", body: JSON.stringify({expires_days: 30})});
    document.getElementById("share-out").textContent = "分享链接（30 天有效，仅 VPN 内可达）：" + location.origin + r.url;
  });
}

async function route() {
  const hash = location.hash || "#/";
  try {
    if (hash.startsWith("#/login")) return viewLogin();
    if (!token()) { location.hash = "#/login"; return viewLogin(); }
    if (hash === "#/" || hash === "#") return viewHome();
    if (hash.startsWith("#/space/")) return viewSpace(hash.slice(8));
    if (hash === "#/dashboards") return viewDashboards();
    if (hash.startsWith("#/dash/")) return viewDash(hash.slice(7));
    if (hash === "#/settings") return viewSettings();
    return viewHome();
  } catch (e) {
    if (e.message !== "unauthorized") $app.innerHTML = `<div class="main"><p class="err">${esc(e.message)}</p></div>`;
  }
}
window.addEventListener("hashchange", route);
route();
