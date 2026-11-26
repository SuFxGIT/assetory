"use strict";

const state = {
  libraries: [],
  view: null,          // {kind: "library"|"collection", id, title}
  items: [],
  dataVersion: null,
  status: null,        // last /api/status payload
  search: "",
  sort: localStorage.getItem("am-sort") || "title-asc",
  viewMode: localStorage.getItem("am-view") || "grid",
  collFilter: {},      // {library_id: filter text}
  expanded: {},        // {library_id: bool} — collection list expand state
};
{
  const qView = new URLSearchParams(location.search).get("view");
  if (qView === "grid" || qView === "table") state.viewMode = qView;
}

const $ = (sel) => document.querySelector(sel);
const grid = $("#grid");
const emptyEl = $("#empty");

/* ---------------- API ---------------- */

/* Asset Monitor runs as assetory's home page; its API lives under
   /assets/ whichever page loaded this script. */
const BASE = "/assets/";

async function api(path, opts) {
  const r = await fetch(BASE + path, opts);
  if (!r.ok) throw new Error(`${path} -> ${r.status}`);
  return r.json();
}

/* ---------------- poster sources ---------------- */

/* Every poster can be searched for on each poster source, whether it is
   missing (fill it) or present (replace it). The sources come from the
   server (src/providers); a second source simply adds a second button. The
   search opens in the right category, and carries the title's asset folder
   so a save lands exactly there. */
const PROVIDERS = (window.ASSETORY && window.ASSETORY.providers) ||
  [{ id: "tpdb", name: "ThePosterDB", searchPath: "/tpdb/search" }];

function searchUrl(provider, s) {
  const q = new URLSearchParams();
  for (const k of ["term", "section", "year", "into", "lib"]) {
    if (s && s[k]) q.set(k, s[k]);
  }
  return provider.searchPath + "?" + q.toString();
}

function goSearch(s, provider = PROVIDERS[0]) {
  if (s && s.term) location.href = searchUrl(provider, s);
}

/* Hover actions over a poster: "Search ThePosterDB" (one per source). */
function searchActions(s) {
  const box = document.createElement("div");
  box.className = "src-actions";
  for (const p of PROVIDERS) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "src-btn";
    btn.textContent = `Search ${p.name}`;
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      goSearch(s, p);
    });
    box.append(btn);
  }
  return box;
}

/* Make a whole tile search the default source on click, with the hover
   actions inside `thumb`. */
function makeSearchable(el, thumb, s, present) {
  if (!s || !s.term) return;
  el.classList.add("searchable");
  el.title = present
    ? `Replace the poster for “${s.term}”`
    : `Find a poster for “${s.term}”`;
  el.addEventListener("click", () => goSearch(s));
  thumb.append(searchActions(s));
}

/* A show's season bar opens its season posters instead. */
function seasonLink(line, ratingKey) {
  if (!line) return;
  line.classList.add("season-link");
  line.title = "View season posters";
  line.addEventListener("click", (e) => {
    e.stopPropagation();
    openSeasons(ratingKey);
  });
}

/* ---------------- sidebar ---------------- */

function renderSidebar() {
  const nav = $("#libs");
  nav.textContent = "";
  for (const lib of state.libraries) {
    const row = document.createElement("div");
    row.className = "lib-row";
    const isActive = state.view?.kind === "library" && state.view.id === lib.id;
    // Expansion is controlled only by the chevron; default open only when the
    // active view is one of this library's collections (so it isn't hidden).
    const collActive = state.view?.kind === "collection" &&
      lib.collections.some((c) => c.id === state.view.id);
    const isOpen = state.expanded[lib.id] ?? collActive;
    if (isActive) row.classList.add("active");
    if (isOpen) row.classList.add("open");

    const chev = document.createElement("span");
    chev.className = "chev";
    chev.textContent = lib.collections.length ? "▶" : "";
    const icon = document.createElement("span");
    icon.className = "lib-icon";
    icon.textContent = lib.type === "show" ? "▤" : "▦";
    const name = document.createElement("span");
    name.className = "lib-name";
    name.textContent = lib.title;
    const count = document.createElement("span");
    count.className = "count";
    count.textContent = lib.item_count;
    row.append(chev, icon, name);
    if (!lib.assets_dir_found) {
      const warn = document.createElement("span");
      warn.className = "lib-warn";
      warn.textContent = "⚠";
      warn.title = `No "${lib.title}" folder found in the assets directory`;
      row.append(warn);
    }
    row.append(count);

    const collList = document.createElement("div");
    collList.className = "coll-list" + (isOpen ? " open" : "");
    const filterText = state.collFilter[lib.id] || "";
    if (lib.collections.length > 0) {
      const fwrap = document.createElement("div");
      fwrap.className = "coll-search-wrap";
      const finput = document.createElement("input");
      finput.className = "coll-search";
      finput.type = "search";
      finput.placeholder = "Filter collections…";
      finput.autocomplete = "off";
      finput.spellcheck = false;
      finput.value = filterText;
      finput.addEventListener("click", (e) => e.stopPropagation());
      finput.addEventListener("input", () => {
        state.collFilter[lib.id] = finput.value;
        applyCollFilter(collList, finput.value);
      });
      fwrap.append(finput);
      collList.append(fwrap);
    }
    for (const coll of lib.collections) {
      const cr = document.createElement("div");
      cr.className = "coll-row";
      if (state.view?.kind === "collection" && state.view.id === coll.id) {
        cr.classList.add("active");
      }
      const dot = document.createElement("span");
      dot.className = "dot" + (coll.poster ? " ok" : "");
      dot.title = coll.poster ? "Collection poster present" : "Collection poster missing";
      const cn = document.createElement("span");
      cn.className = "coll-name";
      cn.textContent = coll.title;
      const cc = document.createElement("span");
      cc.className = "count";
      cc.textContent = coll.child_count;
      cr.append(dot, cn, cc);
      cr.addEventListener("click", () =>
        selectView({ kind: "collection", id: coll.id, title: coll.title }));
      cr.dataset.title = coll.title.toLowerCase();
      collList.append(cr);
    }
    applyCollFilter(collList, filterText);

    chev.addEventListener("click", (e) => {
      e.stopPropagation();
      state.expanded[lib.id] = !isOpen;
      renderSidebar();
    });
    row.addEventListener("click", () =>
      selectView({ kind: "library", id: lib.id, title: lib.title }));

    nav.append(row, collList);
  }
}

function applyCollFilter(collList, text) {
  const q = text.trim().toLowerCase();
  for (const row of collList.querySelectorAll(".coll-row")) {
    row.hidden = q !== "" && !row.dataset.title.includes(q);
  }
}

/* ---------------- grid ---------------- */

function completion(item) {
  if (item.seasons) {
    const t = item.seasons.total || 0;
    const showPoster = item.poster ? 1 : 0;
    return t ? (item.seasons.present + showPoster) / (t + 1) : showPoster;
  }
  return item.poster ? 1 : 0;
}

const SORTS = {
  "title-asc": (a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base", numeric: true }),
  "title-desc": (a, b) => SORTS["title-asc"](b, a),
  "year-desc": (a, b) => (b.year || 0) - (a.year || 0) || SORTS["title-asc"](a, b),
  "year-asc": (a, b) => (a.year || 9999) - (b.year || 9999) || SORTS["title-asc"](a, b),
  "completion-asc": (a, b) => completion(a) - completion(b) || SORTS["title-asc"](a, b),
  "completion-desc": (a, b) => completion(b) - completion(a) || SORTS["title-asc"](a, b),
};

function visibleItems() {
  const q = state.search.trim().toLowerCase();
  let items = state.items;
  if (q) items = items.filter((it) => it.title.toLowerCase().includes(q));
  return [...items].sort(SORTS[state.sort] || SORTS["title-asc"]);
}

function barClass(present, total) {
  if (!total) return "low";
  const r = present / total;
  if (r >= 0.8) return "";
  if (r >= 0.4) return "mid";
  return "low";
}

function renderItems() {
  const items = visibleItems();
  $("#view-count").textContent = state.view
    ? `${state.view.title} · ${items.length}${state.search ? ` / ${state.items.length}` : ""}`
    : "";
  $("#view-grid-btn").classList.toggle("active", state.viewMode === "grid");
  $("#view-table-btn").classList.toggle("active", state.viewMode === "table");
  renderCollHeader();

  grid.hidden = state.viewMode !== "grid";
  $("#table-wrap").hidden = state.viewMode !== "table";
  if (state.viewMode === "table") renderTable(items);
  else renderGrid(items);

  if (!items.length) {
    showNotice(state.items.length ? "No matches." : "Nothing here yet.");
  } else {
    emptyEl.hidden = true;
  }
}

function renderCollHeader() {
  const header = $("#coll-header");
  if (state.view?.kind !== "collection") {
    header.hidden = true;
    return;
  }
  let coll = null;
  for (const lib of state.libraries) {
    coll = lib.collections.find((c) => c.id === state.view.id) || coll;
  }
  if (!coll) {
    header.hidden = true;
    return;
  }
  header.textContent = "";
  const thumb = document.createElement("div");
  thumb.className = "coll-thumb";
  if (coll.thumb) {
    const img = document.createElement("img");
    img.src = coll.thumb;
    img.alt = "";
    thumb.append(img);
  } else {
    thumb.textContent = "▨";
  }
  makeSearchable(thumb, thumb, coll.search, coll.poster);
  const info = document.createElement("div");
  info.className = "coll-info";
  const title = document.createElement("div");
  title.className = "coll-title";
  const dot = document.createElement("span");
  dot.className = "dot" + (coll.poster ? " ok" : "");
  dot.title = coll.poster ? "Collection poster present" : "Collection poster missing";
  title.append(document.createTextNode(coll.title), dot);
  const sub = document.createElement("div");
  sub.className = "coll-sub";
  sub.textContent = `Collection · ${coll.child_count} items`;
  info.append(title, sub);
  header.append(thumb, info);
  header.hidden = false;
}

function renderGrid(items) {
  grid.textContent = "";
  const frag = document.createDocumentFragment();
  for (const it of items) {
    const card = document.createElement("div");
    card.className = "card";

    const thumb = document.createElement("div");
    thumb.className = "thumb";
    if (it.thumb) {
      const img = document.createElement("img");
      img.loading = "lazy";
      img.src = it.thumb;
      img.alt = "";
      thumb.append(img);
    } else {
      const ph = document.createElement("span");
      ph.className = "ph";
      ph.textContent = "▨";
      thumb.append(ph);
    }
    const pdot = document.createElement("span");
    pdot.className = "pdot" + (it.poster ? " ok" : "");
    pdot.title = it.poster ? "Poster present" : "Poster missing";
    thumb.append(pdot);

    const body = document.createElement("div");
    body.className = "card-body";
    const title = document.createElement("div");
    title.className = "card-title";
    title.textContent = it.title;
    title.title = it.title;
    const meta = document.createElement("div");
    meta.className = "card-meta";
    meta.textContent = it.year || "";
    body.append(title, meta);

    if (it.seasons) {
      const line = document.createElement("div");
      line.className = "season-line";
      const bar = document.createElement("div");
      bar.className = `bar ${barClass(it.seasons.present, it.seasons.total)}`;
      const fill = document.createElement("i");
      fill.style.width = it.seasons.total
        ? `${(100 * it.seasons.present) / it.seasons.total}%`
        : "0%";
      bar.append(fill);
      const count = document.createElement("span");
      count.className = "season-count";
      count.textContent = `${it.seasons.present} / ${it.seasons.total}`;
      line.append(bar, count);
      body.append(line);
    }

    card.append(thumb, body);
    if (!it.poster) card.classList.add("is-missing");
    makeSearchable(card, thumb, it.search, it.poster);
    seasonLink(body.querySelector(".season-line"), it.ratingKey);
    frag.append(card);
  }
  grid.append(frag);
}

function renderTable(items) {
  const wrap = $("#table-wrap");
  wrap.textContent = "";
  const hasShows = items.some((it) => it.seasons);
  const table = document.createElement("table");
  table.id = "items-table";
  const thead = document.createElement("thead");
  const hr = document.createElement("tr");
  for (const h of ["", "Title", "Year", "Poster", ...(hasShows ? ["Seasons"] : []), ""]) {
    const th = document.createElement("th");
    th.textContent = h;
    hr.append(th);
  }
  thead.append(hr);
  const tbody = document.createElement("tbody");
  for (const it of items) {
    const tr = document.createElement("tr");
    tr.className = "row";

    const tdThumb = document.createElement("td");
    if (it.thumb) {
      const img = document.createElement("img");
      img.className = "t-thumb";
      img.loading = "lazy";
      img.src = it.thumb;
      img.alt = "";
      tdThumb.append(img);
    } else {
      const ph = document.createElement("div");
      ph.className = "t-thumb-ph";
      ph.textContent = "▨";
      tdThumb.append(ph);
    }

    const tdTitle = document.createElement("td");
    tdTitle.className = "t-title";
    tdTitle.textContent = it.title;
    tdTitle.title = it.title;

    const tdYear = document.createElement("td");
    tdYear.className = "t-year";
    tdYear.textContent = it.year || "";

    const tdPoster = document.createElement("td");
    const dot = document.createElement("span");
    dot.className = "dot" + (it.poster ? " ok" : "");
    dot.title = it.poster ? "Poster present" : "Poster missing";
    tdPoster.append(dot);

    tr.append(tdThumb, tdTitle, tdYear, tdPoster);

    if (hasShows) {
      const tdSeasons = document.createElement("td");
      if (it.seasons) {
        const line = document.createElement("div");
        line.className = "t-seasons";
        const bar = document.createElement("div");
        bar.className = `bar ${barClass(it.seasons.present, it.seasons.total)}`;
        const fill = document.createElement("i");
        fill.style.width = it.seasons.total
          ? `${(100 * it.seasons.present) / it.seasons.total}%`
          : "0%";
        bar.append(fill);
        const count = document.createElement("span");
        count.className = "season-count";
        count.textContent = `${it.seasons.present} / ${it.seasons.total}`;
        line.append(bar, count);
        tdSeasons.append(line);
      }
      tr.append(tdSeasons);
    }

    // Last column: one search button per source.
    const tdSearch = document.createElement("td");
    tdSearch.className = "t-search";
    tdSearch.append(searchActions(it.search));
    tr.append(tdSearch);
    tr.classList.add("clickable");
    if (!it.poster) tr.classList.add("is-missing");
    makeSearchable(tr, document.createElement("div"), it.search, it.poster);
    seasonLink(tr.querySelector(".t-seasons"), it.ratingKey);
    tbody.append(tr);
  }
  table.append(thead, tbody);
  wrap.append(table);
}

/* ---------------- season posters modal ---------------- */

async function openSeasons(ratingKey) {
  let detail;
  try {
    detail = await api(`api/items/${encodeURIComponent(ratingKey)}/seasons`);
  } catch {
    return;
  }
  $("#season-title").textContent =
    detail.title + (detail.year ? ` (${detail.year})` : "");
  const sgrid = $("#season-grid");
  sgrid.textContent = "";

  const cards = [
    { label: "Poster", present: detail.poster, thumb: detail.thumb, main: true },
    ...detail.seasons,
  ];
  for (const c of cards) {
    const card = document.createElement("div");
    card.className = "season-card" + (c.main ? " main" : "");
    const thumb = document.createElement("div");
    thumb.className = "thumb";
    if (c.thumb) {
      const img = document.createElement("img");
      img.loading = "lazy";
      img.src = c.thumb;
      img.alt = "";
      thumb.append(img);
    } else {
      const ph = document.createElement("span");
      ph.className = "ph";
      ph.textContent = "▨";
      thumb.append(ph);
    }
    const label = document.createElement("div");
    label.className = "season-label";
    const dot = document.createElement("span");
    dot.className = "dot" + (c.present ? " ok" : "");
    label.append(dot, document.createTextNode(c.label));
    card.append(thumb, label);
    // Any season (or the show poster) searches the show: its posters page
    // filters by season, and its sets carry every season poster.
    if (!c.present) card.classList.add("is-missing");
    makeSearchable(card, thumb, detail.search, c.present);
    sgrid.append(card);
  }
  $("#season-overlay").hidden = false;
}

function closeSeasons() {
  $("#season-overlay").hidden = true;
}

function showNotice(html) {
  emptyEl.innerHTML = html;
  emptyEl.hidden = false;
}

/* ---------------- view / data loading ---------------- */

async function selectView(view) {
  state.view = view;
  const hash = `#/${view.kind}/${encodeURIComponent(view.id)}`;
  if (location.hash !== hash) history.replaceState(null, "", hash);
  // Assetory's "Assets" link has no hash; reopen the last view instead.
  localStorage.setItem("am-last-view", hash);
  renderSidebar();
  await loadItems();
}

function viewFromHash() {
  const hash = location.hash || localStorage.getItem("am-last-view") || "";
  const m = hash.match(/^#\/(library|collection)\/([^/]+)$/);
  if (!m) return null;
  const id = decodeURIComponent(m[2]);
  if (m[1] === "library") {
    const lib = state.libraries.find((l) => l.id === id);
    return lib && { kind: "library", id, title: lib.title };
  }
  for (const lib of state.libraries) {
    const coll = lib.collections.find((c) => c.id === id);
    if (coll) return { kind: "collection", id, title: coll.title };
  }
  return null;
}

async function loadItems() {
  if (!state.view) return;
  const path = state.view.kind === "library"
    ? `api/libraries/${encodeURIComponent(state.view.id)}/items`
    : `api/collections/${encodeURIComponent(state.view.id)}/items`;
  try {
    state.items = await api(path);
  } catch {
    state.items = [];
  }
  renderItems();
}

async function loadSidebar() {
  try {
    state.libraries = await api("api/libraries");
  } catch {
    state.libraries = [];
  }
  // Drop a view that is no longer listed (e.g. its asset folder was deselected).
  if (state.view) {
    const stillThere = state.view.kind === "library"
      ? state.libraries.some((l) => l.id === state.view.id)
      : state.libraries.some((l) => l.collections.some((c) => c.id === state.view.id));
    if (!stillThere) {
      state.view = null;
      state.items = [];
      history.replaceState(null, "", location.pathname);
      renderItems();
    }
  }
  if (!state.libraries.length) {
    if (state.status?.library_count > 0) {
      showNotice('No Plex libraries match the selected asset folders. <a id="open-folders-link">Choose folders…</a>');
      $("#open-folders-link")?.addEventListener("click", () => openFolders());
    } else {
      showNotice('No libraries yet. Configure Plex in <a id="open-settings-link">Settings</a>, then Sync.');
      $("#open-settings-link")?.addEventListener("click", openSettings);
    }
  } else if (!state.view) {
    selectView(viewFromHash() || {
      kind: "library",
      id: state.libraries[0].id,
      title: state.libraries[0].title,
    });
  }
  renderSidebar();
}

/* ---------------- status polling ---------------- */

let firstStatus = true;

async function pollStatus() {
  let st;
  try {
    st = await api("api/status");
  } catch {
    return;
  }
  state.status = st;
  $("#sync-btn").classList.toggle("busy", st.syncing);
  if (st.version) $("#app-version").textContent = `v${st.version}`;
  $("#watch-mode").textContent =
    st.watcher === "inotify" ? "● watching" :
    st.watcher === "polling" ? "◌ polling" : "○ no watch";
  $("#watch-mode").title =
    st.watcher === "inotify" ? "Watching the assets folder for changes" :
    st.watcher === "polling" ? "Checking the assets folder for changes every 60 seconds" :
    "Asset folder watching is not active";
  $("#last-sync").textContent = st.last_sync
    ? "sync " + new Date(st.last_sync).toLocaleString(undefined,
        { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })
    : "never synced";
  $("#last-sync").title = st.last_sync_error
    ? `Last sync failed: ${st.last_sync_error}` : "Last Plex sync";
  $("#last-sync").style.color = st.last_sync_error ? "var(--red)" : "";

  if (st.data_version !== state.dataVersion) {
    state.dataVersion = st.data_version;
    if (!firstStatus) {
      await loadSidebar();
      await loadItems();
    }
  }
  firstStatus = false;
}

/* ---------------- settings ---------------- */

async function openSettings() {
  const { values, sources } = await api("api/settings");
  const form = $("#settings-form");
  for (const [key, value] of Object.entries(values)) {
    const el = form.elements[key];
    if (!el) continue;
    if (el.type === "checkbox") el.checked = Boolean(value);
    else el.value = value;
  }
  refreshCacheSummary();
  for (const el of document.querySelectorAll(".origin")) {
    const src = sources[el.dataset.originFor];
    el.textContent = src === "env" ? "from environment" : src === "user" ? "saved" : "";
  }
  const folders = values.asset_folders;
  $("#folders-summary").textContent = folders === null
    ? "not chosen — all folders shown"
    : `${folders.length} selected` +
      (sources.asset_folders === "env" ? " (from environment)" : "");
  $("#settings-msg").textContent = "";
  $("#modal-overlay").hidden = false;
}

function closeSettings() {
  $("#modal-overlay").hidden = true;
}

function formatBytes(n) {
  if (n >= 1_048_576) return `${(n / 1_048_576).toFixed(1)} MB`;
  if (n >= 1024) return `${Math.round(n / 1024)} KB`;
  return `${n} B`;
}

async function refreshCacheSummary(note) {
  const el = $("#cache-summary");
  try {
    const c = await api("api/cache");
    let text = `Thumbnail cache: ${c.files} files, ${formatBytes(c.bytes)}`;
    if (note) text += ` · ${note}`;
    else if (c.last_cleanup) {
      text += " · last cleaned " + new Date(c.last_cleanup).toLocaleString(undefined,
        { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    }
    el.textContent = text;
  } catch {
    el.textContent = "";
  }
}

async function cleanCacheNow() {
  const btn = $("#cache-clean-btn");
  btn.disabled = true;
  try {
    const r = await api("api/cache/cleanup", { method: "POST" });
    await refreshCacheSummary(r.removed
      ? `removed ${r.removed} (${formatBytes(r.freed)})` : "nothing to remove");
  } catch {
    $("#cache-summary").textContent = "Cleanup failed.";
  } finally {
    btn.disabled = false;
  }
}

async function saveSettings(e) {
  e.preventDefault();
  const form = $("#settings-form");
  const body = {};
  for (const el of form.querySelectorAll("input, select")) {
    if (!el.name) continue;
    body[el.name] = el.type === "checkbox" ? el.checked : el.value;
  }
  const msg = $("#settings-msg");
  try {
    const res = await api("api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (res.sync_recommended) {
      msg.textContent = "Saved — syncing…";
      fetch(BASE + "api/sync", { method: "POST" });
    } else {
      msg.textContent = "Saved.";
    }
    setTimeout(closeSettings, 700);
  } catch {
    msg.textContent = "Save failed.";
  }
}

/* ---------------- folder picker ---------------- */

let folderPromptShown = false;
let folderRows = [];   // [{name, input, row}]

function folderRow(name, checked, count, missing) {
  const row = document.createElement("label");
  row.className = "folder-row" + (missing ? " missing" : "");
  row.dataset.name = name.toLowerCase();
  const input = document.createElement("input");
  input.type = "checkbox";
  input.value = name;
  input.checked = checked;
  const label = document.createElement("span");
  label.className = "folder-name";
  label.textContent = name;
  label.title = name;
  row.append(input, label);
  if (missing) {
    const warn = document.createElement("span");
    warn.className = "lib-warn";
    warn.textContent = "⚠ not found";
    warn.title = "Selected, but this folder does not exist in the assets directory";
    row.append(warn);
  } else {
    const c = document.createElement("span");
    c.className = "count";
    c.textContent = count;
    c.title = `${count} subfolder${count === 1 ? "" : "s"}`;
    row.append(c);
  }
  return { name, input, row };
}

async function openFolders(prefetched) {
  let fd = prefetched;
  if (!fd) {
    try { fd = await api("api/asset-folders"); } catch { return; }
  }
  $("#folders-dir").textContent = fd.assets_dir;
  $("#folders-filter").value = "";
  $("#folders-msg").textContent = "";
  $("#folders-cancel").textContent = fd.configured ? "Cancel" : "Not now";

  const list = $("#folders-list");
  list.textContent = "";
  folderRows = [];
  for (const f of fd.folders) {
    folderRows.push(folderRow(f.name, fd.configured ? f.selected : true, f.folders, false));
  }
  for (const name of fd.missing) {
    folderRows.push(folderRow(name, true, 0, true));
  }
  for (const r of folderRows) list.append(r.row);

  const empty = $("#folders-empty");
  const tools = $(".folders-tools");
  if (!fd.exists) {
    empty.textContent = `Assets directory ${fd.assets_dir} was not found or is not readable. Check the directory in Settings.`;
  } else if (!folderRows.length) {
    empty.textContent = `No subfolders found in ${fd.assets_dir}.`;
  } else {
    empty.textContent = "";
  }
  const hasRows = folderRows.length > 0;
  empty.hidden = hasRows;
  list.hidden = !hasRows;
  tools.hidden = !hasRows;
  $("#folders-filter").hidden = !hasRows;
  updateFolderCount();
  $("#folders-overlay").hidden = false;
  if (hasRows) $("#folders-filter").focus();
}

function updateFolderCount() {
  const n = folderRows.filter((r) => r.input.checked).length;
  $("#folders-count").textContent = folderRows.length
    ? `${n} of ${folderRows.length} selected` : "";
  $("#folders-save").disabled = n === 0;
}

function applyFolderFilter(text) {
  const q = text.trim().toLowerCase();
  for (const r of folderRows) {
    r.row.hidden = q !== "" && !r.row.dataset.name.includes(q);
  }
}

function setVisibleFolders(checked) {
  for (const r of folderRows) {
    if (!r.row.hidden) r.input.checked = checked;
  }
  updateFolderCount();
}

function closeFolders() {
  $("#folders-overlay").hidden = true;
}

async function saveFolders() {
  const names = folderRows.filter((r) => r.input.checked).map((r) => r.name);
  if (!names.length) return;
  const msg = $("#folders-msg");
  try {
    await api("api/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ asset_folders: names }),
    });
  } catch {
    msg.textContent = "Save failed.";
    return;
  }
  msg.textContent = "Saved.";
  $("#folders-banner").hidden = true;
  setTimeout(closeFolders, 500);
  await loadSidebar();
  await loadItems();
}

async function maybePromptFolders() {
  let fd;
  try { fd = await api("api/asset-folders"); } catch { return; }
  $("#folders-banner").hidden = fd.configured;
  if (!fd.configured && !folderPromptShown) {
    folderPromptShown = true;
    await openFolders(fd);
  }
}

/* ---------------- wiring ---------------- */

$("#search").addEventListener("input", (e) => {
  state.search = e.target.value;
  renderItems();
});
$("#sort").value = state.sort;
$("#sort").addEventListener("change", (e) => {
  state.sort = e.target.value;
  localStorage.setItem("am-sort", state.sort);
  renderItems();
});
function setViewMode(mode) {
  state.viewMode = mode;
  localStorage.setItem("am-view", mode);
  renderItems();
}
$("#view-grid-btn").addEventListener("click", () => setViewMode("grid"));
$("#view-table-btn").addEventListener("click", () => setViewMode("table"));
$("#season-close").addEventListener("click", closeSeasons);
$("#season-overlay").addEventListener("click", (e) => {
  if (e.target.id === "season-overlay") closeSeasons();
});
$("#sync-btn").addEventListener("click", async () => {
  $("#sync-btn").classList.add("busy");
  try { await fetch(BASE + "api/sync", { method: "POST" }); } catch {}
});
$("#settings-btn").addEventListener("click", openSettings);
$("#settings-cancel").addEventListener("click", closeSettings);
$("#modal-overlay").addEventListener("click", (e) => {
  if (e.target.id === "modal-overlay") closeSettings();
});
$("#settings-form").addEventListener("submit", saveSettings);
$("#cache-clean-btn").addEventListener("click", cleanCacheNow);
$("#choose-folders-btn").addEventListener("click", () => { closeSettings(); openFolders(); });
$("#folders-banner-link").addEventListener("click", () => openFolders());
$("#folders-cancel").addEventListener("click", closeFolders);
$("#folders-save").addEventListener("click", saveFolders);
$("#folders-overlay").addEventListener("click", (e) => {
  if (e.target.id === "folders-overlay") closeFolders();
});
$("#folders-list").addEventListener("change", updateFolderCount);
$("#folders-filter").addEventListener("input", (e) => applyFolderFilter(e.target.value));
$("#folders-all").addEventListener("click", () => setVisibleFolders(true));
$("#folders-none").addEventListener("click", () => setVisibleFolders(false));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { closeSettings(); closeSeasons(); closeFolders(); }
  const typing = document.activeElement &&
    (document.activeElement.matches("input, textarea, select") ||
     document.activeElement.isContentEditable);
  if (e.key === "/" && !typing &&
      $("#modal-overlay").hidden && $("#season-overlay").hidden &&
      $("#folders-overlay").hidden) {
    e.preventDefault();
    $("#search").focus();
  }
});

(async function init() {
  await pollStatus();
  await loadSidebar();
  await maybePromptFolders();
  setInterval(pollStatus, 5000);
})();
