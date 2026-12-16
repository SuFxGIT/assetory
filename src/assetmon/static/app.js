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
  show: localStorage.getItem("am-show") === "collections" ? "collections" : "titles",
  collFilter: {},      // {library_id: filter text}
  expanded: {},        // {library_id: bool} — collection list expand state
  cleanup: null,       // last /api/cleanup payload
  trash: null,         // last /api/trash payload
  cleanupTab: "review",
  cleanupSel: new Set(),   // keys "lib/folder" ticked for the trash
  trashSel: new Set(),     // keys "batch/lib/folder" ticked in the trash
  cleanupReasons: new Set(["misplaced", "duplicate", "empty", "not-in-plex", "unmatched"]),
  cleanupNote: null,       // {text, undo: [items]} after an action
  cleanupSeeded: false,    // empty folders ticked on first load
  activity: null,          // last /api/activity payload
  activityKind: "",        // filter: "" = everything
  activityNew: 0,          // entries since the Activity page was last opened
  activityLatest: null,
  recent: null,            // newest few entries for the sidebar panel
};
const ACTIVITY_SEEN_KEY = "am-activity-seen";
{
  const qView = new URLSearchParams(location.search).get("view");
  if (qView === "grid" || qView === "table") state.viewMode = qView;
}

const $ = (sel) => document.querySelector(sel);
const grid = $("#grid");

/* ---------------- skeletons ---------------- */

/* Shapes that stand in for content while it loads (shimmer styles live in
   app.css). Each matches the real layout so nothing jumps when data lands. */
function shimmer(img, frame) {
  if (img.complete && img.naturalWidth) return;
  frame.classList.add("img-loading");
  const done = () => frame.classList.remove("img-loading");
  img.addEventListener("load", done, { once: true });
  img.addEventListener("error", done, { once: true });
}

function skLine(width, extra = "") {
  const s = document.createElement("span");
  s.className = `sk sk-line ${extra}`;
  if (width) s.style.width = width;
  return s;
}

function skeletonCards(n = 24) {
  const frag = document.createDocumentFragment();
  for (let i = 0; i < n; i++) {
    const card = document.createElement("div");
    card.className = "card sk-card";
    card.setAttribute("aria-hidden", "true");
    const art = document.createElement("div");
    art.className = "thumb sk";
    const body = document.createElement("div");
    body.className = "card-body";
    body.append(skLine(`${60 + (i * 13) % 35}%`), skLine("35%", "sk-line--meta"));
    card.append(art, body);
    frag.append(card);
  }
  return frag;
}

function skeletonRows(n, cls) {
  const frag = document.createDocumentFragment();
  for (let i = 0; i < n; i++) {
    const row = document.createElement("div");
    row.className = cls;
    row.setAttribute("aria-hidden", "true");
    row.append(skLine(`${40 + (i * 17) % 40}%`), skLine("4rem"));
    frag.append(row);
  }
  return frag;
}

let itemsSkTimer = null;
function showItemsSkeleton() {
  emptyEl.hidden = true;
  if (state.viewMode === "table") {
    const wrap = $("#table-wrap");
    wrap.hidden = false;
    grid.hidden = true;
    wrap.textContent = "";
    wrap.append(skeletonRows(14, "sk-trow"));
  } else {
    grid.hidden = false;
    $("#table-wrap").hidden = true;
    grid.textContent = "";
    grid.append(skeletonCards());
  }
  grid.setAttribute("aria-busy", "true");
}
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
  // Keep the placeholder rows until the library list has actually loaded;
  // the activity badge can ask for a redraw before that.
  if (!state.librariesLoaded) {
    renderSideActivity();
    return;
  }
  nav.textContent = "";
  nav.removeAttribute("aria-busy");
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

  // Housekeeping lives under the libraries.
  const tools = document.createElement("div");
  tools.className = "side-tools";
  const head = document.createElement("div");
  head.className = "side-label";
  head.textContent = "Housekeeping";
  const row = document.createElement("div");
  row.className = "lib-row tool-row" + (state.view?.kind === "cleanup" ? " active" : "");
  const icon = document.createElement("span");
  icon.className = "lib-icon";
  icon.textContent = "⌫";
  const name = document.createElement("span");
  name.className = "lib-name";
  name.textContent = "Cleanup";
  row.append(document.createElement("span"), icon, name);
  row.firstChild.className = "chev";
  if (state.cleanup?.items?.length) {
    const count = document.createElement("span");
    count.className = "count";
    count.textContent = state.cleanup.items.length;
    row.append(count);
  }
  row.addEventListener("click", () => selectView(CLEANUP_VIEW));

  const arow = document.createElement("div");
  // On wide screens the Recent activity panel replaces this row; phones,
  // where the sidebar is a strip of tabs, keep it.
  arow.className = "lib-row tool-row only-phone" + (state.view?.kind === "activity" ? " active" : "");
  const achev = document.createElement("span");
  achev.className = "chev";
  const aicon = document.createElement("span");
  aicon.className = "lib-icon";
  aicon.textContent = "≡";
  const aname = document.createElement("span");
  aname.className = "lib-name";
  aname.textContent = "Activity";
  arow.append(achev, aicon, aname);
  if (state.activityNew && state.view?.kind !== "activity") {
    const badge = document.createElement("span");
    badge.className = "count badge-new";
    badge.textContent = state.activityNew > 99 ? "99+" : state.activityNew;
    badge.title = `${state.activityNew} new since you last looked`;
    arow.append(badge);
  }
  arow.addEventListener("click", () => selectView(ACTIVITY_VIEW));
  tools.append(head, row, arow);
  nav.append(tools);
  renderSideActivity();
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

/* In a library, "Collections" shows the library's collections as posters
   instead of its titles. They come with the sidebar data. */
function currentLibrary() {
  return state.view?.kind === "library"
    ? state.libraries.find((l) => l.id === state.view.id) : null;
}

function showingCollections() {
  return state.show === "collections" && Boolean(currentLibrary());
}

function collectionItems() {
  const lib = currentLibrary();
  return (lib?.collections || []).map((c) => ({
    ratingKey: `coll-${c.id}`,
    title: c.title,
    year: null,
    poster: c.poster,
    thumb: c.thumb,
    search: c.search,
    seasons: null,
    collection: { id: c.id, count: c.child_count },
  }));
}

function sourceItems() {
  return showingCollections() ? collectionItems() : state.items;
}

function visibleItems() {
  const q = state.search.trim().toLowerCase();
  let items = sourceItems();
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
  const cleaning = state.view?.kind === "cleanup";
  const logging = state.view?.kind === "activity";
  $("#app").classList.toggle("is-cleanup", cleaning || logging);
  $("#cleanup-view").hidden = !cleaning;
  $("#activity-view").hidden = !logging;
  if (cleaning || logging) {
    grid.hidden = true;
    $("#table-wrap").hidden = true;
    $("#coll-header").hidden = true;
    $("#show-toggle").hidden = true;
    emptyEl.hidden = true;
    if (cleaning) renderCleanup();
    else renderActivity();
    return;
  }
  const items = visibleItems();
  const all = sourceItems();
  const lib = currentLibrary();
  const toggle = $("#show-toggle");
  toggle.hidden = !lib || !lib.collections.length;
  $("#show-titles-btn").setAttribute("aria-pressed", String(!showingCollections()));
  $("#show-colls-btn").setAttribute("aria-pressed", String(showingCollections()));
  const noun = showingCollections() ? " collections" : "";
  $("#view-count").textContent = state.view
    ? `${state.view.title} · ${items.length}${state.search ? ` / ${all.length}` : ""}${noun}`
    : "";
  $("#view-grid-btn").classList.toggle("active", state.viewMode === "grid");
  $("#view-table-btn").classList.toggle("active", state.viewMode === "table");
  renderCollHeader();

  grid.hidden = state.viewMode !== "grid";
  $("#table-wrap").hidden = state.viewMode !== "table";
  if (state.viewMode === "table") renderTable(items);
  else renderGrid(items);

  if (!items.length) {
    showNotice(all.length ? "No matches." : showingCollections()
      ? "This library has no collections." : "Nothing here yet.");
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
  header.classList.toggle("is-missing", !coll.poster);
  const thumb = el("div", "coll-thumb thumb");
  if (coll.thumb) {
    const img = el("img");
    img.src = coll.thumb;
    img.alt = "";
    thumb.append(img);
    shimmer(img, thumb);
  } else {
    thumb.append(el("span", "ph", "▨"));
  }
  const pdot = el("span", "pdot" + (coll.poster ? " ok" : ""));
  thumb.append(pdot);
  makeSearchable(thumb, thumb, coll.search, coll.poster);

  const info = el("div", "coll-info");
  info.append(el("div", "coll-kicker", "Collection"), el("h2", "coll-title", coll.title));
  const sub = el("div", "coll-sub");
  sub.append(el("span", "", `${coll.child_count} title${coll.child_count === 1 ? "" : "s"}`),
    el("span", "coll-state" + (coll.poster ? " ok" : ""),
      coll.poster ? "Collection poster present" : "Collection poster missing"));
  const actions = el("div", "coll-actions");
  for (const p of PROVIDERS) {
    const btn = el("button", "coll-action" + (coll.poster ? "" : " primary"),
      `${coll.poster ? "Replace" : "Find"} on ${p.name}`);
    btn.type = "button";
    btn.addEventListener("click", () => goSearch(coll.search, p));
    actions.append(btn);
  }
  info.append(sub, actions);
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
      shimmer(img, thumb);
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

    if (it.collection) {
      // The meta line opens the collection; the card itself searches.
      meta.textContent = `${it.collection.count} title${it.collection.count === 1 ? "" : "s"} ›`;
      meta.classList.add("coll-link");
      meta.title = "Show the titles in this collection";
      meta.addEventListener("click", (e) => {
        e.stopPropagation();
        selectView({ kind: "collection", id: it.collection.id, title: it.title });
      });
      card.classList.add("is-collection");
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
      shimmer(img, img);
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
    tdYear.textContent = it.collection ? `${it.collection.count} titles` : (it.year || "");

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
  // Open straight away with placeholder cards; fill in when the data lands.
  const title = $("#season-title");
  title.textContent = "";
  title.append(skLine("12rem"));
  const sk = $("#season-grid");
  sk.textContent = "";
  for (let i = 0; i < 4; i++) {
    const card = el("div", "season-card");
    card.append(el("div", "thumb sk"), skLine("60%", "sk-season-label"));
    sk.append(card);
  }
  $("#season-overlay").hidden = false;
  let detail;
  try {
    detail = await api(`api/items/${encodeURIComponent(ratingKey)}/seasons`);
  } catch {
    closeSeasons();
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
      shimmer(img, thumb);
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

/* ---------------- cleanup ---------------- */

/* Asset folders nothing uses: empty ones, and folders with posters that no
   Plex title or collection matches. Ticked folders move to a trash (shared
   with the "Cleanup Assets" user script) and can be restored from it. */

const REASONS = {
  "misplaced": { label: "Misplaced", hint: "The posters are in a folder Kometa doesn't read. Merging moves them into the one it does." },
  "duplicate": { label: "Duplicate", hint: "Has posters, but it's the same title as the folder Plex uses, spelled differently. Kometa only reads that one." },
  "empty": { label: "Empty", hint: "No files at all" },
  "not-in-plex": { label: "Not in Plex", hint: "Has posters; no Plex title matches it" },
  "unmatched": { label: "Unmatched", hint: "Has posters, no year: may be Kometa collection art" },
};
const ckey = (it) => `${it.lib}/${it.folder}`;
const tkey = (it) => `${it.batch}/${it.lib}/${it.folder}`;

async function loadCleanup() {
  try {
    const [c, t] = await Promise.all([api("api/cleanup"), api("api/trash")]);
    state.cleanup = c;
    state.trash = t;
  } catch {
    state.cleanup = { items: [], counts: {}, trash: { available: false } };
    state.trash = { items: [] };
  }
  const keys = new Set(state.cleanup.items.map(ckey));
  // Empty folders start ticked; anything holding posters is your call.
  if (!state.cleanupSeeded) {
    state.cleanupSeeded = true;
    for (const it of state.cleanup.items) {
      if (it.reason === "empty" || it.reason === "misplaced") state.cleanupSel.add(ckey(it));
    }
  }
  for (const k of [...state.cleanupSel]) if (!keys.has(k)) state.cleanupSel.delete(k);
  const tkeys = new Set(state.trash.items.map(tkey));
  for (const k of [...state.trashSel]) if (!tkeys.has(k)) state.trashSel.delete(k);
  renderSidebar();
  renderItems();
}

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

function confirmBox(title, text, okLabel, danger) {
  return new Promise((resolve) => {
    $("#confirm-title").textContent = title;
    $("#confirm-text").textContent = text;
    const ok = $("#confirm-ok");
    ok.textContent = okLabel;
    ok.classList.toggle("danger", Boolean(danger));
    const overlay = $("#confirm-overlay");
    const done = (v) => {
      overlay.hidden = true;
      ok.onclick = null;
      $("#confirm-cancel").onclick = null;
      resolve(v);
    };
    ok.onclick = () => done(true);
    $("#confirm-cancel").onclick = () => done(false);
    overlay.onclick = (e) => { if (e.target === overlay) done(false); };
    overlay.hidden = false;
    ok.focus();
  });
}

function relTime(iso) {
  const days = Math.round((new Date(iso) - Date.now()) / 86400000);
  return days <= 0 ? "today" : days === 1 ? "in 1 day" : `in ${days} days`;
}

function renderCleanup() {
  const view = $("#cleanup-view");
  view.textContent = "";
  const c = state.cleanup;
  if (!c) {
    view.append(skLine("100%", "sk-bar"));
    view.append(skeletonRows(10, "sk-crow"));
    return;
  }
  const q = state.search.trim().toLowerCase();

  const head = el("div", "cl-head");
  const titles = el("div");
  const h = el("h2", "cl-title", "Cleanup");
  h.id = "cleanup-title";
  titles.append(h, el("p", "cl-sub",
    `Asset folders nothing uses. Moving them puts them in the trash for ` +
    `${c.trash?.retention_days || 30} days, and you can restore them from there.`));
  const tabs = el("div", "cl-tabs");
  tabs.setAttribute("role", "tablist");
  for (const [id, label, n] of [["review", "To review", c.items.length],
                                ["trash", "Trash", state.trash?.items.length || 0]]) {
    const t = el("button", "cl-tab" + (state.cleanupTab === id ? " active" : ""));
    t.type = "button";
    t.setAttribute("role", "tab");
    t.setAttribute("aria-selected", state.cleanupTab === id);
    t.append(document.createTextNode(label), el("span", "count", String(n)));
    t.addEventListener("click", () => { state.cleanupTab = id; renderCleanup(); });
    tabs.append(t);
  }
  head.append(titles, tabs);
  view.append(head);

  if (state.cleanupNote) {
    const note = el("div", "cl-note");
    note.append(el("span", "", state.cleanupNote.text));
    if (state.cleanupNote.undo?.length) {
      const undo = el("button", "cl-link", "Undo");
      undo.type = "button";
      undo.addEventListener("click", () => restoreItems(state.cleanupNote.undo));
      note.append(undo);
    }
    const x = el("button", "cl-link cl-dismiss", "✕");
    x.type = "button";
    x.title = "Dismiss";
    x.addEventListener("click", () => { state.cleanupNote = null; renderCleanup(); });
    note.append(x);
    view.append(note);
  }

  if (!c.trash?.available) {
    view.append(el("div", "cl-warn",
      `The trash folder (${c.trash?.path || "/trash"}) is not mounted or not writable, ` +
      "so nothing can be moved. Map a host folder outside the asset folder to it."));
  }
  if (state.cleanupTab === "trash") renderTrash(view, q);
  else renderReview(view, q);
}

function renderReview(view, q) {
  const c = state.cleanup;
  const shown = c.items.filter((it) => state.cleanupReasons.has(it.reason) &&
    (!q || it.folder.toLowerCase().includes(q) || it.lib.toLowerCase().includes(q)));

  const bar = el("div", "cl-bar");
  const chips = el("div", "cl-chips");
  for (const [reason, info] of Object.entries(REASONS)) {
    const n = c.counts[reason] || 0;
    const chip = el("button", "cl-chip" + (state.cleanupReasons.has(reason) ? " on" : ""));
    chip.type = "button";
    chip.title = info.hint;
    chip.setAttribute("aria-pressed", state.cleanupReasons.has(reason));
    chip.append(el("span", `cl-dot r-${reason}`), document.createTextNode(info.label), el("span", "count", String(n)));
    chip.addEventListener("click", () => {
      if (state.cleanupReasons.has(reason)) state.cleanupReasons.delete(reason);
      else state.cleanupReasons.add(reason);
      renderCleanup();
    });
    chips.append(chip);
  }
  const actions = el("div", "cl-actions");
  const selShown = el("button", "", "Select shown");
  selShown.type = "button";
  selShown.addEventListener("click", () => { shown.forEach((it) => state.cleanupSel.add(ckey(it))); renderCleanup(); });
  const selNone = el("button", "", "Select none");
  selNone.type = "button";
  selNone.addEventListener("click", () => { state.cleanupSel.clear(); renderCleanup(); });
  const n = state.cleanupSel.size;
  const go = el("button", "cl-primary", n ? `Clean up ${n}` : "Clean up");
  go.type = "button";
  go.disabled = !n || !c.trash?.available;
  go.addEventListener("click", trashSelected);
  actions.append(selShown, selNone, go);
  bar.append(chips, actions);
  view.append(bar);

  if (!c.synced) view.append(el("p", "notice", "Sync with Plex first: without it, only empty folders can be found."));
  if (!shown.length) {
    view.append(el("p", "notice", c.items.length ? "Nothing matches the filter." : "Nothing to clean up. Every asset folder is in use."));
    return;
  }
  const byLib = new Map();
  for (const it of shown) {
    if (!byLib.has(it.lib)) byLib.set(it.lib, []);
    byLib.get(it.lib).push(it);
  }
  for (const [lib, items] of byLib) {
    const group = el("div", "cl-group");
    const gh = el("div", "cl-group-head");
    const all = items.every((it) => state.cleanupSel.has(ckey(it)));
    const gbox = el("input");
    gbox.type = "checkbox";
    gbox.checked = all;
    gbox.indeterminate = !all && items.some((it) => state.cleanupSel.has(ckey(it)));
    gbox.setAttribute("aria-label", `Select all in ${lib}`);
    gbox.addEventListener("change", () => {
      items.forEach((it) => gbox.checked ? state.cleanupSel.add(ckey(it)) : state.cleanupSel.delete(ckey(it)));
      renderCleanup();
    });
    gh.append(gbox, el("span", "cl-lib", lib), el("span", "count", String(items.length)));
    group.append(gh);
    for (const it of items) group.append(reviewRow(it));
    view.append(group);
  }
}

function reviewRow(it) {
  const row = el("label", "cl-row");
  const box = el("input");
  box.type = "checkbox";
  box.checked = state.cleanupSel.has(ckey(it));
  box.addEventListener("change", () => {
    box.checked ? state.cleanupSel.add(ckey(it)) : state.cleanupSel.delete(ckey(it));
    renderCleanup();
  });
  const th = el("span", "cl-thumb");
  if (it.thumb) {
    const img = el("img");
    img.loading = "lazy";
    img.src = it.thumb;
    img.alt = "";
    th.append(img);
    shimmer(img, th);
  }
  const text = el("span", "cl-text");
  text.append(el("span", "cl-name", it.folder));
  if (it.detail) text.append(el("span", "cl-detail", it.detail));
  const badge = el("span", `cl-badge r-${it.reason}`,
    it.reason === "misplaced" ? "Merge" : (REASONS[it.reason]?.label || it.reason));
  const size = el("span", "cl-size", it.files ? `${it.files} file${it.files === 1 ? "" : "s"} · ${formatBytes(it.bytes)}` : "—");
  row.append(box, th, text, badge, size);
  return row;
}

function renderTrash(view, q) {
  const t = state.trash || { items: [] };
  const shown = t.items.filter((it) => !q || it.folder.toLowerCase().includes(q) || it.lib.toLowerCase().includes(q));
  const bar = el("div", "cl-bar");
  bar.append(el("p", "cl-sub", `Kept ${t.retention_days || 30} days, then removed for good. ` +
    "Folders moved by the Cleanup Assets user script appear here too."));
  const actions = el("div", "cl-actions");
  const n = state.trashSel.size;
  const restore = el("button", "cl-primary", n ? `Restore ${n}` : "Restore");
  restore.type = "button";
  restore.disabled = !n;
  restore.addEventListener("click", () => restoreItems(shown.filter((it) => state.trashSel.has(tkey(it)))));
  const del = el("button", "cl-danger", n ? `Delete ${n} forever` : "Delete forever");
  del.type = "button";
  del.disabled = !n;
  del.addEventListener("click", deleteForever);
  actions.append(restore, del);
  bar.append(actions);
  view.append(bar);
  if (!shown.length) {
    view.append(el("p", "notice", t.items.length ? "Nothing matches the filter." : "The trash is empty."));
    return;
  }
  const byBatch = new Map();
  for (const it of shown) {
    if (!byBatch.has(it.batch)) byBatch.set(it.batch, []);
    byBatch.get(it.batch).push(it);
  }
  for (const [batch, items] of byBatch) {
    const group = el("div", "cl-group");
    const gh = el("div", "cl-group-head");
    const all = items.every((it) => state.trashSel.has(tkey(it)));
    const gbox = el("input");
    gbox.type = "checkbox";
    gbox.checked = all;
    gbox.addEventListener("change", () => {
      items.forEach((it) => gbox.checked ? state.trashSel.add(tkey(it)) : state.trashSel.delete(tkey(it)));
      renderCleanup();
    });
    const when = new Date(items[0].deleted_at).toLocaleString(undefined,
      { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
    gh.append(gbox, el("span", "cl-lib", `Moved ${when}`), el("span", "count", String(items.length)),
      el("span", "cl-detail cl-expiry", `removed for good ${relTime(items[0].expires_at)}`));
    group.append(gh);
    for (const it of items) {
      const row = el("label", "cl-row");
      const box = el("input");
      box.type = "checkbox";
      box.checked = state.trashSel.has(tkey(it));
      box.addEventListener("change", () => {
        box.checked ? state.trashSel.add(tkey(it)) : state.trashSel.delete(tkey(it));
        renderCleanup();
      });
      const text = el("span", "cl-text");
      text.append(el("span", "cl-name", it.folder), el("span", "cl-detail", it.lib));
      row.append(box, el("span", "cl-thumb"), text, el("span"),
        el("span", "cl-size", it.files ? `${it.files} file${it.files === 1 ? "" : "s"} · ${formatBytes(it.bytes)}` : "empty"));
      group.append(row);
    }
    view.append(group);
  }
}

async function postJson(path, body) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

/* Misplaced rows merge (posters move into the folder Plex uses); every
   other ticked row moves to the trash. */
async function trashSelected() {
  const items = state.cleanup.items.filter((it) => state.cleanupSel.has(ckey(it)));
  if (!items.length) return;
  const merges = items.filter((it) => it.reason === "misplaced");
  const trash = items.filter((it) => it.reason !== "misplaced");
  const withPosters = trash.filter((it) => it.files).length;
  const parts = [];
  if (merges.length) {
    parts.push(`${plural(merges.length, "folder")} get their posters moved in from the ` +
      "sibling folder, which is then removed.");
  }
  if (trash.length) {
    parts.push(`${plural(trash.length, "folder")} move to the trash` +
      (withPosters ? ` (${withPosters} with posters)` : "") +
      `, kept ${state.cleanup.trash?.retention_days || 30} days and restorable.`);
  }
  const title = merges.length && trash.length ? `Clean up ${plural(items.length, "folder")}?`
    : merges.length ? `Merge ${plural(merges.length, "folder")}?`
    : `Move ${plural(trash.length, "folder")} to the trash?`;
  if (!await confirmBox(title, parts.join(" "), "Clean up")) return;
  const notes = [];
  let undo = [];
  try {
    if (merges.length) {
      const r = await postJson("api/cleanup/merge", { items: merges });
      notes.push(`Merged ${plural(r.merged.length, "folder")}` +
        (r.failed.length ? ` (${r.failed.length} failed: ${r.failed[0].error})` : ""));
    }
    if (trash.length) {
      const r = await postJson("api/cleanup/trash", { items: trash });
      undo = r.moved;
      notes.push(`moved ${plural(r.moved.length, "folder")} to the trash` +
        (r.failed.length ? ` (${r.failed.length} failed: ${r.failed[0].error})` : ""));
    }
    state.cleanupSel.clear();
    const text = notes.join(", ");
    state.cleanupNote = { text: text.charAt(0).toUpperCase() + text.slice(1) + ".", undo };
  } catch {
    state.cleanupNote = { text: "Cleanup failed." };
  }
  await loadCleanup();
}

async function restoreItems(items) {
  if (!items.length) return;
  try {
    const r = await postJson("api/trash/restore", { items });
    for (const it of r.restored) state.trashSel.delete(tkey({ batch: items.find((i) => i.lib === it.lib && i.folder === it.folder)?.batch, ...it }));
    state.cleanupNote = {
      text: `Restored ${r.restored.length} folder${r.restored.length === 1 ? "" : "s"}` +
        (r.failed.length ? ` · ${r.failed.length} not restored: ${r.failed[0].error}` : "."),
    };
  } catch {
    state.cleanupNote = { text: "Restoring failed." };
  }
  await loadCleanup();
}

async function deleteForever() {
  const items = state.trash.items.filter((it) => state.trashSel.has(tkey(it)));
  if (!items.length) return;
  const ok = await confirmBox(
    `Delete ${items.length} folder${items.length === 1 ? "" : "s"} forever?`,
    "They are removed from the trash and cannot be restored.", "Delete forever", true);
  if (!ok) return;
  try {
    const r = await postJson("api/trash/delete", { items });
    state.trashSel.clear();
    state.cleanupNote = { text: `Deleted ${r.removed} folder${r.removed === 1 ? "" : "s"} for good.` };
  } catch {
    state.cleanupNote = { text: "Deleting failed." };
  }
  await loadCleanup();
}

/* ---------------- activity ---------------- */

/* What Assetory did and to which folders: posters saved, folders created,
   cleanup, syncs, thumbnail cleanup. */
const ACTIVITY_KINDS = {
  poster: "Posters",
  folders: "Folders",
  cleanup: "Cleanup",
  sync: "Sync",
  thumbnails: "Thumbnails",
};

async function refreshActivityBadge(latest) {
  if (latest === undefined) {
    try { latest = (await api("api/activity?limit=1")).latest; } catch { return; }
  }
  if (latest === state.activityLatest && state.activityNew !== null) return;
  state.activityLatest = latest;
  if (state.view?.kind === "activity") {
    if (latest) localStorage.setItem(ACTIVITY_SEEN_KEY, latest);
    state.activityNew = 0;
    renderSidebar();
    return;
  }
  const seen = localStorage.getItem(ACTIVITY_SEEN_KEY) || "";
  if (!latest || latest <= seen) {
    state.activityNew = 0;
  } else {
    try {
      const r = await api(`api/activity?limit=200&since=${encodeURIComponent(seen)}`);
      state.activityNew = r.entries.length;
    } catch { return; }
  }
  renderSidebar();
}

async function loadActivity() {
  try {
    state.activity = await api("api/activity?limit=500");
  } catch {
    state.activity = { entries: [] };
  }
  if (state.activity.latest) localStorage.setItem(ACTIVITY_SEEN_KEY, state.activity.latest);
  state.activityLatest = state.activity.latest;
  state.activityNew = 0;
  renderSidebar();
  renderItems();
}

function renderActivity() {
  const view = $("#activity-view");
  view.textContent = "";
  const a = state.activity;
  const head = el("div", "cl-head");
  const titles = el("div");
  const h = el("h2", "cl-title", "Activity");
  h.id = "activity-title";
  titles.append(h, el("p", "cl-sub",
    "Everything Assetory changed in the asset folder or ran on its own, newest first."));
  head.append(titles);
  view.append(head);
  if (!a) {
    view.append(skLine("100%", "sk-bar"));
    view.append(skeletonRows(10, "sk-crow"));
    return;
  }
  const q = state.search.trim().toLowerCase();
  const bar = el("div", "cl-bar");
  const chips = el("div", "cl-chips");
  for (const [kind, label] of [["", "All"], ...Object.entries(ACTIVITY_KINDS)]) {
    const n = kind ? a.entries.filter((e) => e.kind === kind).length : a.entries.length;
    const chip = el("button", "cl-chip" + (state.activityKind === kind ? " on" : ""));
    chip.type = "button";
    chip.setAttribute("aria-pressed", state.activityKind === kind);
    chip.append(document.createTextNode(label), el("span", "count", String(n)));
    chip.addEventListener("click", () => { state.activityKind = kind; renderActivity(); });
    chips.append(chip);
  }
  bar.append(chips);
  view.append(bar);

  const entries = a.entries.filter((e) =>
    (!state.activityKind || e.kind === state.activityKind) &&
    (!q || e.summary.toLowerCase().includes(q) || e.items.some((i) => i.toLowerCase().includes(q))));
  if (!entries.length) {
    view.append(el("p", "notice", a.entries.length ? "Nothing matches the filter." : "Nothing has happened yet."));
    return;
  }
  let day = null, group = null;
  for (const e of entries) {
    const when = new Date(e.ts);
    const d = when.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
    if (d !== day) {
      day = d;
      group = el("div", "cl-group");
      group.append(el("div", "cl-group-head act-day", d));
      view.append(group);
    }
    group.append(activityRow(e, when));
  }
}

function activityRow(e, when) {
  const row = el("div", "act-row" + (e.level === "error" ? " is-error" : ""));
  row.append(el("span", "act-time", when.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })),
    el("span", `act-kind k-${e.kind}`, ACTIVITY_KINDS[e.kind] || e.kind));
  const body = el("div", "act-body");
  const line = el("div", "act-summary", e.summary);
  if (e.trigger) line.append(el("span", "act-trigger", e.trigger));
  body.append(line);
  if (e.count === 1) {
    body.append(el("div", "act-item", e.items[0]));
  } else if (e.count > 1) {
    const det = el("details", "act-items");
    det.append(el("summary", "", `Show all ${e.count.toLocaleString()}`));
    const list = el("ul");
    for (const i of e.items) list.append(el("li", "", i));
    if (e.count > e.items.length) list.append(el("li", "act-more", `… and ${e.count - e.items.length} more`));
    det.append(list);
    body.append(det);
  }
  row.append(body);
  return row;
}

/* ---------------- recent activity (sidebar) ---------------- */

/* The last few actions, always visible under the libraries, so background
   work (folders created after a sync, a cleanup) shows up without opening
   the Activity page. */
const RECENT_COUNT = 5;

function timeAgo(iso) {
  const s = Math.max(0, (Date.now() - new Date(iso)) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  const d = Math.floor(s / 86400);
  return d === 1 ? "yesterday" : `${d} days ago`;
}

async function loadRecent() {
  try {
    state.recent = (await api(`api/activity?limit=${RECENT_COUNT}`)).entries;
  } catch {
    state.recent = state.recent || [];
  }
  renderSideActivity();
}

function renderSideActivity() {
  const box = $("#side-activity");
  if (!box) return;
  box.textContent = "";
  const head = el("div", "sa-head");
  head.append(el("span", "side-label", "Recent activity"));
  if (state.activityNew && state.view?.kind !== "activity") {
    const badge = el("span", "count badge-new",
      state.activityNew > 99 ? "99+" : String(state.activityNew));
    badge.title = `${state.activityNew} new since you last opened Activity`;
    head.append(badge);
  }
  const all = el("button", "sa-all", "View all");
  all.type = "button";
  all.addEventListener("click", () => selectView(ACTIVITY_VIEW));
  head.append(all);
  box.append(head);

  const list = el("div", "sa-list");
  if (!state.recent) {
    for (let i = 0; i < 4; i++) {
      const sk = el("div", "sa-item sa-sk");
      const text = el("span", "sa-text");
      text.append(skLine(`${55 + i * 9}%`), skLine("40%"));
      sk.append(el("span", "sa-dot sk"), text);
      list.append(sk);
    }
  } else if (!state.recent.length) {
    list.append(el("div", "sa-empty", "Nothing yet"));
  } else {
    for (const e of state.recent) {
      const item = el("button", `sa-item k-${e.kind}` + (e.level === "error" ? " is-error" : ""));
      item.type = "button";
      item.title = [e.summary, ...e.items.slice(0, 6)].join("\n") +
        (e.count > 6 ? `\n… and ${e.count - 6} more` : "");
      const text = el("span", "sa-text");
      text.append(el("span", "sa-sum", e.summary));
      const meta = [timeAgo(e.ts)];
      if (e.count === 1) meta.push(e.items[0]);
      else if (e.count > 1) meta.push(`${e.items[0]} +${e.count - 1}`);
      text.append(el("span", "sa-meta", meta.join(" · ")));
      item.append(el("span", "sa-dot"), text);
      item.addEventListener("click", () => selectView(ACTIVITY_VIEW));
      list.append(item);
    }
  }
  box.append(list);
}

/* ---------------- view / data loading ---------------- */

async function selectView(view) {
  state.view = view;
  const hash = `#/${view.kind}/${encodeURIComponent(view.id)}`;
  if (location.hash !== hash) history.replaceState(null, "", hash);
  // Assetory's "Assets" link has no hash; reopen the last view instead.
  localStorage.setItem("am-last-view", hash);
  followSearchSection(view);
  renderSidebar();
  await loadItems();
}

/* The masthead search follows what is on screen: browsing Movies, a search
   looks for movies; a collection, for collections. A search still remembers
   its own choice (Assetory's app.js) for pages without a library. */
function followSearchSection(view) {
  let section = null;
  if (view.kind === "collection") section = "collections";
  else if (view.kind === "library") {
    const lib = state.libraries.find((l) => l.id === view.id);
    if (lib) section = lib.type === "movie" ? "movies" : "shows";
  }
  const select = document.querySelector('.masthead__search select[name="section"]');
  if (section && select && [...select.options].some((o) => o.value === section)) select.value = section;
}

const CLEANUP_VIEW = { kind: "cleanup", id: "all", title: "Cleanup" };
const ACTIVITY_VIEW = { kind: "activity", id: "all", title: "Activity" };

function viewFromHash() {
  const hash = location.hash || localStorage.getItem("am-last-view") || "";
  if (hash === "#/cleanup/all") return CLEANUP_VIEW;
  if (hash === "#/activity/all") return ACTIVITY_VIEW;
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
  if (state.view.kind === "cleanup") {
    await loadCleanup();
    return;
  }
  if (state.view.kind === "activity") {
    await loadActivity();
    return;
  }
  const path = state.view.kind === "library"
    ? `api/libraries/${encodeURIComponent(state.view.id)}/items`
    : `api/collections/${encodeURIComponent(state.view.id)}/items`;
  // Skeleton only if the fetch is slow enough to notice.
  clearTimeout(itemsSkTimer);
  itemsSkTimer = setTimeout(showItemsSkeleton, 120);
  try {
    state.items = await api(path);
  } catch {
    state.items = [];
  }
  clearTimeout(itemsSkTimer);
  grid.removeAttribute("aria-busy");
  renderItems();
}

async function loadSidebar() {
  try {
    state.libraries = await api("api/libraries");
  } catch {
    state.libraries = [];
  }
  state.librariesLoaded = true;
  // Drop a view that is no longer listed (e.g. its asset folder was deselected).
  if (state.view) {
    const stillThere = (state.view.kind === "cleanup" || state.view.kind === "activity") ? true
      : state.view.kind === "library"
      ? state.libraries.some((l) => l.id === state.view.id)
      : state.libraries.some((l) => l.collections.some((c) => c.id === state.view.id));
    if (!stillThere) {
      state.view = null;
      state.items = [];
      history.replaceState(null, "", location.pathname);
      renderItems();
    }
  }
  // Cleanup does not depend on any library being listed.
  const housekeeping = !state.view && viewFromHash();
  if (housekeeping && (housekeeping.kind === "cleanup" || housekeeping.kind === "activity")) {
    selectView(housekeeping);
  } else if (!state.libraries.length) {
    grid.textContent = "";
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

  if (st.activity_latest !== state.activityLatest) {
    refreshActivityBadge(st.activity_latest);
    loadRecent();
    if (state.view?.kind === "activity") loadActivity();
  }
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
  // Show the dialog at once; fields shimmer until the values arrive.
  const form = $("#settings-form");
  form.classList.add("is-loading");
  for (const id of ["#cache-summary", "#folders-missing-summary"]) {
    const box = $(id);
    box.querySelector(".status__main").replaceChildren(skLine("9rem"));
    box.querySelector(".status__sub").replaceChildren(skLine("6rem"));
  }
  $("#settings-msg").textContent = "";
  $("#modal-overlay").hidden = false;
  let values, sources;
  try {
    ({ values, sources } = await api("api/settings"));
  } catch {
    form.classList.remove("is-loading");
    $("#settings-msg").textContent = "Could not load settings.";
    return;
  }
  form.classList.remove("is-loading");
  for (const [key, value] of Object.entries(values)) {
    const el = form.elements[key];
    if (!el) continue;
    if (el.type === "checkbox") el.checked = Boolean(value);
    else el.value = value;
  }
  refreshCacheSummary();
  refreshMissingFolders();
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

/* Settings status rows: a main line and a smaller detail line. */
function setStatus(id, main, sub, ok, link) {
  const box = $(id);
  box.querySelector(".status__main").textContent = main || "";
  const subEl = box.querySelector(".status__sub");
  subEl.textContent = sub || "";
  if (link) {
    const a = el("a", "status__link", link.text);
    a.href = "#/activity/all";
    a.addEventListener("click", (e) => { e.preventDefault(); link.onClick(); });
    subEl.append(sub ? document.createTextNode(" · ") : "", a);
  }
  box.classList.toggle("is-ok", Boolean(ok));
}

function openActivityFromSettings() {
  closeSettings();
  selectView(ACTIVITY_VIEW);
}

const shortDate = (iso) => new Date(iso).toLocaleString(undefined,
  { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

async function refreshCacheSummary(note) {
  try {
    const c = await api("api/cache");
    setStatus("#cache-summary",
      `${c.files.toLocaleString()} thumbnails · ${formatBytes(c.bytes)}`,
      note || (c.last_cleanup ? `Last cleaned ${shortDate(c.last_cleanup)}` : "Not cleaned yet"));
  } catch {
    setStatus("#cache-summary", "", "");
  }
}

async function refreshMissingFolders(note, link) {
  const btn = $("#folders-create-btn");
  try {
    const m = await api("api/folders/missing");
    if (m.count) {
      const parts = [];
      if (m.by_kind?.title) parts.push(`${m.by_kind.title} title${m.by_kind.title === 1 ? "" : "s"}`);
      if (m.by_kind?.collection) parts.push(`${m.by_kind.collection} collection${m.by_kind.collection === 1 ? "" : "s"}`);
      setStatus("#folders-missing-summary",
        `${parts.join(" and ") || m.count} without a folder`,
        note || `e.g. ${m.sample[0]}`, false, link);
      btn.disabled = false;
      btn.title = "Create an empty folder for each of them now";
    } else {
      // Nothing to create: say so, so the greyed-out button makes sense.
      setStatus("#folders-missing-summary", "Every title and collection has a folder",
        note || "Create now becomes available when one is missing.", true, link);
      btn.disabled = true;
      btn.title = "Nothing to create: every Plex title and collection has an asset folder";
    }
  } catch {
    setStatus("#folders-missing-summary", "", "");
  }
}

async function createFoldersNow() {
  const btn = $("#folders-create-btn");
  btn.disabled = true;
  try {
    const r = await api("api/folders/create", { method: "POST" });
    // Name what was made, not just how many.
    const shown = r.folders.slice(0, 2).join(", ");
    const more = r.folders.length > 2 ? ` and ${r.folders.length - 2} more` : "";
    await refreshMissingFolders(
      r.created ? `Created ${shown}${more}` : "Nothing needed creating",
      r.created ? { text: "View in Activity", onClick: openActivityFromSettings } : null);
  } catch {
    setStatus("#folders-missing-summary", "Creating folders failed.", "");
    btn.disabled = false;
  }
}

async function cleanCacheNow() {
  const btn = $("#cache-clean-btn");
  btn.disabled = true;
  try {
    const r = await api("api/cache/cleanup", { method: "POST" });
    await refreshCacheSummary(r.removed
      ? `Removed ${r.removed.toLocaleString()} (${formatBytes(r.freed)}) just now`
      : "Nothing to remove just now");
    if (r.removed) {
      setStatus("#cache-summary", $("#cache-summary .status__main").textContent,
        $("#cache-summary .status__sub").textContent, false,
        { text: "View in Activity", onClick: openActivityFromSettings });
    }
  } catch {
    setStatus("#cache-summary", "Cleanup failed.", "");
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
    // Open with placeholder rows while the folder list loads.
    const list = $("#folders-list");
    list.hidden = false;
    list.textContent = "";
    list.append(skeletonRows(8, "folder-row sk-frow"));
    $("#folders-empty").hidden = true;
    $("#folders-overlay").hidden = false;
    try { fd = await api("api/asset-folders"); } catch { closeFolders(); return; }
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
    empty.textContent = `Assets directory ${fd.assets_dir} was not found or is not readable. Check the asset folder mount in the container settings.`;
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
function setShow(mode) {
  state.show = mode;
  localStorage.setItem("am-show", mode);
  renderItems();
}
$("#show-titles-btn").addEventListener("click", () => setShow("titles"));
$("#show-colls-btn").addEventListener("click", () => setShow("collections"));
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
$("#folders-create-btn").addEventListener("click", createFoldersNow);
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
  if (e.key === "Escape") {
    if (!$("#confirm-overlay").hidden) { $("#confirm-cancel").click(); return; }
    closeSettings(); closeSeasons(); closeFolders();
  }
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
  setInterval(renderSideActivity, 30000);   // keeps "2 min ago" current
  await loadSidebar();
  // The sidebar shows how many folders await cleanup; fetch it quietly.
  if (state.view?.kind !== "cleanup") {
    api("api/cleanup").then((c) => { state.cleanup = c; renderSidebar(); }).catch(() => {});
  }
  await maybePromptFolders();
  setInterval(pollStatus, 5000);
})();
