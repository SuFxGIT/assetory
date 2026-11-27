/* assetory — the small amount of state that genuinely belongs in the
   browser. Everything else is server-rendered and lives in the URL. */
(function () {
  "use strict";

  var STORE_KEY = "assetory.destination";
  var SECTION_KEY = "assetory.section";
  var SECTIONS = ["movies", "shows", "collections"];

  /* localStorage throws outright in some privacy modes, so every access is
     guarded and the page must render correctly with nothing stored. */
  function readStore(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }
  function writeStore(key, value) {
    try { window.localStorage.setItem(key, value); } catch (e) { /* not fatal */ }
  }

  function restoreDestination() {
    var select = document.getElementById("subfolder");
    if (!select) return;
    var saved = readStore(STORE_KEY);
    if (saved && !select.value) {
      var match = Array.prototype.some.call(select.options, function (o) {
        return o.value === saved;
      });
      if (match) select.value = saved;
    }
    if (select.dataset.bound) return;
    select.dataset.bound = "1";
    select.addEventListener("change", function () { writeStore(STORE_KEY, select.value); });
  }

  /* Show a target's library in the dropdown. Not remembered: the target is
     temporary, and the server takes its library from the request anyway. */
  function setDestination(name) {
    var select = document.getElementById("subfolder");
    if (!select || !name) return;
    var match = Array.prototype.some.call(select.options, function (o) {
      return o.value === name;
    });
    if (match) select.value = name;
  }

  /* While a target is active, a search typed into the masthead (usually the
     same title spelled the way ThePosterDB spells it) keeps it. */
  function syncTargetInputs(params) {
    var form = document.querySelector(".masthead__search");
    if (!form) return;
    ["into", "lib", "year"].forEach(function (name) {
      var input = form.querySelector('input[type="hidden"][name="' + name + '"]');
      var value = params.get("into") ? params.get(name) : null;
      if (value) {
        if (!input) {
          input = document.createElement("input");
          input.type = "hidden";
          input.name = name;
          form.appendChild(input);
        }
        input.value = value;
      } else if (input) {
        input.remove();
      }
    });
  }

  /* The masthead sits outside #main, so htmx never re-renders it. Its
     category <select> kept whatever the page was first served with — the
     configured default, "shows" — and two things put that back without
     you touching it: the Back button (htmx restores a snapshot of the page
     markup, where the "selected" attribute still names the first-served
     option) and any full load of "/" (the logo link). So the masthead is
     synced from the URL after every swap and history restore, and the
     category you last searched is remembered for pages with none in the
     URL. Same for the search box and, when a missing-poster target is
     active, the destination folder. */
  function syncMasthead() {
    var params = new URLSearchParams(window.location.search);
    var select = document.querySelector('.masthead__search select[name="section"]');
    if (select) {
      var section = (params.get("section") || "").toLowerCase();
      if (SECTIONS.indexOf(section) !== -1) {
        writeStore(SECTION_KEY, section);
      } else {
        section = readStore(SECTION_KEY);
      }
      if (SECTIONS.indexOf(section) !== -1) select.value = section;
      if (!select.dataset.bound) {
        select.dataset.bound = "1";
        select.addEventListener("change", function () { writeStore(SECTION_KEY, select.value); });
      }
    }
    var term = document.getElementById("term");
    if (term && document.activeElement !== term) term.value = params.get("term") || "";
    if (params.get("into")) setDestination(params.get("lib"));
    syncTargetInputs(params);
  }

  /* A freshly created folder becomes the selection, so the next click lands
     where you just said you wanted it. */
  function adoptCreatedFolder(root) {
    var flag = root.querySelector ? root.querySelector("template[data-created]") : null;
    if (!flag) return;
    var name = flag.getAttribute("data-created");
    var select = document.getElementById("subfolder");
    if (select && name) {
      select.value = name;
      writeStore(STORE_KEY, name);
    }
    var dialog = document.getElementById("new-folder");
    if (dialog && dialog.open) dialog.close();
  }

  document.addEventListener("click", function (ev) {
    var opener = ev.target.closest("[data-open-dialog]");
    if (opener) {
      var dialog = document.getElementById(opener.getAttribute("data-open-dialog"));
      if (dialog) {
        dialog.showModal();
        var field = dialog.querySelector("input");
        if (field) { field.value = ""; field.focus(); }
      }
      return;
    }
    if (ev.target.closest("[data-clear-target]")) {
      var url = new URL(window.location.href);
      url.searchParams.delete("into");
      url.searchParams.delete("lib");
      window.location.assign(url.toString());
      return;
    }
    var closer = ev.target.closest("[data-close-dialog]");
    if (closer) {
      var owner = closer.closest("dialog");
      if (owner) owner.close();
    }
  });

  /* Toasts clear themselves; errors linger long enough to be read. */
  function scheduleDismiss(node) {
    if (!node || node.dataset.timed) return;
    node.dataset.timed = "1";
    var isError = node.classList.contains("slip-toast--error");
    window.setTimeout(function () {
      node.style.transition = "opacity 180ms ease";
      node.style.opacity = "0";
      window.setTimeout(function () { node.remove(); }, 200);
    }, isError ? 9000 : 4500);
  }

  document.addEventListener("htmx:afterSwap", function (ev) {
    restoreDestination();
    adoptCreatedFolder(ev.target);
    document.querySelectorAll("#toaster [data-toast]").forEach(scheduleDismiss);
    if (ev.detail && ev.detail.target && ev.detail.target.id === "main") {
      window.scrollTo({ top: 0, behavior: "instant" });
    }
  });

  /* A failed request still returns a rendered toast, so let it through
     rather than letting htmx swallow the response. */
  document.addEventListener("htmx:beforeSwap", function (ev) {
    if (ev.detail.xhr && ev.detail.xhr.status >= 400) ev.detail.shouldSwap = true;
  });

  /* Skeletons on the search pages. A screen swapped into #main gets a
     skeleton shaped like it (results list, poster grid or set) if the
     request takes longer than a moment. The old content is only hidden,
     and the skeleton is gone before htmx snapshots the page for history,
     so Back/Forward never restores a skeleton. */
  var skTimer = null;
  function skeletonFor(path) {
    var screen = document.createElement("div");
    screen.className = "sk-screen";
    screen.setAttribute("aria-busy", "true");
    screen.setAttribute("aria-label", "Loading");
    var html = '<span class="sk sk-line sk-line--short"></span>';
    if (/\/search/.test(path)) {
      html += '<div class="sk-ledger">';
      for (var i = 0; i < 9; i++) {
        html += '<div class="sk-ledger__row"><span class="sk sk-line" style="width:' +
          (35 + (i * 17) % 40) + '%"></span><span class="sk sk-line" style="width:2.5rem"></span></div>';
      }
      html += "</div>";
    } else {
      html += '<span class="sk sk-line sk-line--title"></span>';
      if (/\/title\//.test(path)) html += '<div class="sk sk-block sk-filters"></div>';
      html += '<ul class="plates">';
      for (var j = 0; j < 12; j++) {
        html += '<li class="sk-plate"><div class="sk sk-block sk-plate__art"></div><div class="sk-plate__bar"></div></li>';
      }
      html += "</ul>";
    }
    screen.innerHTML = html;
    return screen;
  }
  function clearSkeleton() {
    window.clearTimeout(skTimer);
    skTimer = null;
    var main = document.getElementById("main");
    if (!main) return;
    main.classList.remove("sk-active");
    main.querySelectorAll(":scope > .sk-screen").forEach(function (n) { n.remove(); });
  }
  document.addEventListener("htmx:beforeRequest", function (ev) {
    var target = ev.detail && ev.detail.target;
    var cfg = ev.detail && ev.detail.requestConfig;
    if (!target || target.id !== "main" || !cfg || cfg.verb !== "get") return;
    clearSkeleton();
    var path = cfg.path || "";
    skTimer = window.setTimeout(function () {
      target.appendChild(skeletonFor(path));
      target.classList.add("sk-active");
    }, 150);
  });
  document.addEventListener("htmx:beforeHistorySave", clearSkeleton);
  document.addEventListener("htmx:afterRequest", clearSkeleton);
  document.addEventListener("htmx:sendError", clearSkeleton);

  /* Posters shimmer until their image has loaded (or failed). */
  function markImage(img) {
    if (img.dataset.skBound) return;
    img.dataset.skBound = "1";
    if (img.complete && img.naturalWidth) return;
    var frame = img.closest(".plate__art") || img;
    frame.classList.add("img-loading");
    var done = function () { frame.classList.remove("img-loading"); };
    img.addEventListener("load", done, { once: true });
    img.addEventListener("error", done, { once: true });
  }
  function markImages(root) {
    (root.querySelectorAll ? root : document).querySelectorAll("img.plate__img").forEach(markImage);
  }
  document.addEventListener("htmx:afterSwap", function (ev) { markImages(ev.target); });
  document.addEventListener("DOMContentLoaded", function () { markImages(document); });

  /* Page-level busy state. Counted rather than a boolean, so two overlapping
     requests do not clear the bar when the first of them finishes. */
  var inFlight = 0;
  function setBusy(delta) {
    inFlight = Math.max(0, inFlight + delta);
    document.body.classList.toggle("is-busy", inFlight > 0);
  }
  document.addEventListener("htmx:beforeRequest", function () { setBusy(1); });
  document.addEventListener("htmx:afterRequest", function () { setBusy(-1); });
  document.addEventListener("htmx:sendError", function () { setBusy(-1); });
  document.addEventListener("htmx:timeout", function () { setBusy(-1); });

  /* URL changes land after the swap, so sync once htmx has pushed it. */
  document.addEventListener("htmx:pushedIntoHistory", syncMasthead);
  document.addEventListener("htmx:historyRestore", syncMasthead);
  window.addEventListener("popstate", function () { window.setTimeout(syncMasthead, 0); });

  document.addEventListener("DOMContentLoaded", function () {
    restoreDestination();
    syncMasthead();
    document.querySelectorAll("#toaster [data-toast]").forEach(scheduleDismiss);
  });
})();
