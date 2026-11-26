/* Assetory dropdown — one look for every <select> in the app.

   Native select popups are drawn by the OS (a white system list on
   Windows), ignore the theme and cannot show groups, counts or a check
   mark. This enhances each <select> into a button plus a listbox while
   keeping the real <select> in the page, hidden: forms submit it, htmx
   sees its change events, and code that sets select.value still works,
   because the label follows the value.

   Markup hooks on the <select>:
     <optgroup label>            section headings in the menu
     <option data-meta="241">    right-aligned detail (counts, sizes)
     data-dd-placeholder="..."   label while the value is "" (that option
                                 is left out of the menu)
     data-dd-group-label         button shows "Group · Option"
     data-native                 leave this select alone

   Keyboard: Enter/Space/↓ opens; ↑ ↓ Home End move; Enter picks; Esc
   closes; typing a letter jumps to the next option starting with it. */
(function () {
  "use strict";

  var openMenu = null;            // { select, wrap, menu, items, active }
  var uid = 0;
  var valueDesc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");

  function textOf(opt) { return (opt.textContent || "").trim(); }

  function buttonLabel(select) {
    var opt = select.options[select.selectedIndex];
    if (!opt || (opt.value === "" && select.dataset.ddPlaceholder)) {
      return { text: select.dataset.ddPlaceholder || (opt ? textOf(opt) : ""), placeholder: true };
    }
    var text = textOf(opt);
    if (select.hasAttribute("data-dd-group-label") && opt.parentElement.tagName === "OPTGROUP") {
      text = opt.parentElement.label + " · " + text;
    }
    return { text: text, placeholder: false };
  }

  function refresh(select) {
    var btn = select._ddButton;
    if (!btn) return;
    var label = buttonLabel(select);
    btn.querySelector(".dd__label").textContent = label.text;
    btn.classList.toggle("dd__btn--placeholder", label.placeholder);
    btn.disabled = select.disabled;
  }

  function enhance(select) {
    if (select._ddButton || select.hasAttribute("data-native") || select.multiple) return;

    // A page restored from htmx history comes back with the old markup but
    // none of its listeners: unwrap it and build again.
    var stale = select.parentElement && select.parentElement.classList.contains("dd")
      ? select.parentElement : null;
    if (stale) {
      stale.parentNode.insertBefore(select, stale);
      stale.remove();
      select.classList.remove("dd__native");
      select.removeAttribute("aria-hidden");
      select.removeAttribute("tabindex");
    }

    var wrap = document.createElement("div");
    wrap.className = "dd";
    // The wrapper takes the select's layout hooks so surrounding CSS
    // (input groups, the destination box, filter fields) keeps applying.
    if (select.id) wrap.dataset.for = select.id;
    select.classList.forEach(function (c) { wrap.classList.add("dd--" + c); });

    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "dd__btn";
    btn.setAttribute("aria-haspopup", "listbox");
    btn.setAttribute("aria-expanded", "false");
    var aria = select.getAttribute("aria-label") ||
      (select.labels && select.labels[0] ? textOf(select.labels[0]) : "");
    if (aria) btn.setAttribute("aria-label", aria);
    btn.innerHTML = '<span class="dd__label"></span>' +
      '<svg class="dd__chev" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">' +
      '<path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.6" ' +
      'stroke-linecap="round" stroke-linejoin="round"/></svg>';

    select.parentNode.insertBefore(wrap, select);
    wrap.appendChild(btn);
    wrap.appendChild(select);
    select.classList.add("dd__native");
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");
    select._ddButton = btn;

    // Follow programmatic changes: select.value = "x" fires no event.
    Object.defineProperty(select, "value", {
      configurable: true,
      get: function () { return valueDesc.get.call(this); },
      set: function (v) { valueDesc.set.call(this, v); refresh(this); },
    });
    select.addEventListener("change", function () { refresh(select); });
    // A <label for> pointing at the hidden select should open the button.
    if (select.id) {
      document.querySelectorAll('label[for="' + select.id + '"]').forEach(function (l) {
        l.addEventListener("click", function (e) { e.preventDefault(); btn.focus(); });
      });
    }

    btn.addEventListener("click", function () {
      if (openMenu && openMenu.select === select) close(true);
      else open(select);
    });
    btn.addEventListener("keydown", function (e) {
      if (openMenu && openMenu.select === select) return;  // the menu handles keys
      if (["ArrowDown", "ArrowUp", "Enter", " "].indexOf(e.key) !== -1) {
        e.preventDefault();
        open(select);
      }
    });
    refresh(select);
  }

  function buildMenu(select) {
    var menu = document.createElement("div");
    menu.className = "dd__menu";
    menu.id = "dd-menu-" + (++uid);
    menu.setAttribute("role", "listbox");
    var items = [];
    var lastGroup = null;
    Array.prototype.forEach.call(select.options, function (opt, i) {
      if (opt.value === "" && select.dataset.ddPlaceholder) return;
      if (opt.hidden) return;
      var group = opt.parentElement.tagName === "OPTGROUP" ? opt.parentElement : null;
      if (group !== lastGroup) {
        if (group) {
          var head = document.createElement("div");
          head.className = "dd__group";
          head.textContent = group.label;
          menu.appendChild(head);
        }
        lastGroup = group;
      }
      var item = document.createElement("div");
      item.className = "dd__opt";
      item.setAttribute("role", "option");
      item.id = menu.id + "-" + i;
      item.dataset.index = String(i);
      var selected = i === select.selectedIndex;
      item.setAttribute("aria-selected", selected ? "true" : "false");
      if (opt.disabled) item.setAttribute("aria-disabled", "true");
      item.innerHTML = '<svg class="dd__check" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">' +
        '<path d="M3.5 8.5l3 3 6-7" fill="none" stroke="currentColor" stroke-width="1.8" ' +
        'stroke-linecap="round" stroke-linejoin="round"/></svg>' +
        '<span class="dd__text"></span><span class="dd__meta"></span>';
      item.querySelector(".dd__text").textContent = textOf(opt);
      item.querySelector(".dd__meta").textContent = opt.dataset.meta || "";
      menu.appendChild(item);
      items.push(item);
    });
    return { menu: menu, items: items };
  }

  function place(btn, menu) {
    var r = btn.getBoundingClientRect();
    var vw = window.innerWidth, vh = window.innerHeight;
    menu.style.minWidth = Math.max(r.width, 160) + "px";
    menu.style.maxWidth = Math.min(Math.max(r.width, 320), vw - 16) + "px";
    var below = vh - r.bottom - 8, above = r.top - 8;
    var up = below < 220 && above > below;
    menu.style.maxHeight = Math.max(120, Math.min(up ? above : below, 380)) + "px";
    var left = Math.min(r.left, vw - menu.offsetWidth - 8);
    menu.style.left = Math.max(8, left) + "px";
    if (up) {
      menu.style.top = "";
      menu.style.bottom = (vh - r.top + 4) + "px";
    } else {
      menu.style.bottom = "";
      menu.style.top = (r.bottom + 4) + "px";
    }
  }

  function setActive(state, idx, scroll) {
    if (!state.items.length) return;
    idx = Math.max(0, Math.min(state.items.length - 1, idx));
    if (state.items[state.active]) state.items[state.active].classList.remove("is-active");
    state.active = idx;
    var item = state.items[idx];
    item.classList.add("is-active");
    state.select._ddButton.setAttribute("aria-activedescendant", item.id);
    if (scroll) item.scrollIntoView({ block: "nearest" });
  }

  function pick(state, item) {
    if (!item || item.getAttribute("aria-disabled") === "true") return;
    var select = state.select;
    var idx = Number(item.dataset.index);
    var changed = select.selectedIndex !== idx;
    select.selectedIndex = idx;
    refresh(select);
    close(true);
    if (changed) {
      select.dispatchEvent(new Event("input", { bubbles: true }));
      select.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }

  function open(select) {
    close(false);
    var btn = select._ddButton;
    var built = buildMenu(select);
    var state = { select: select, menu: built.menu, items: built.items, active: -1 };
    document.body.appendChild(built.menu);
    btn.setAttribute("aria-expanded", "true");
    btn.setAttribute("aria-controls", built.menu.id);
    btn.parentNode.classList.add("dd--open");
    place(btn, built.menu);
    var current = built.items.findIndex(function (it) {
      return it.getAttribute("aria-selected") === "true";
    });
    setActive(state, current < 0 ? 0 : current, true);

    built.menu.addEventListener("mousedown", function (e) { e.preventDefault(); });
    built.menu.addEventListener("click", function (e) {
      pick(state, e.target.closest(".dd__opt"));
    });
    built.menu.addEventListener("mousemove", function (e) {
      var item = e.target.closest(".dd__opt");
      if (item) setActive(state, state.items.indexOf(item), false);
    });
    openMenu = state;
    btn.focus();
  }

  function close(focusButton) {
    if (!openMenu) return;
    var state = openMenu;
    openMenu = null;
    state.menu.remove();
    var btn = state.select._ddButton;
    btn.setAttribute("aria-expanded", "false");
    btn.removeAttribute("aria-activedescendant");
    btn.parentNode.classList.remove("dd--open");
    if (focusButton) btn.focus();
  }

  document.addEventListener("keydown", function (e) {
    if (!openMenu) return;
    var st = openMenu;
    // Handled keys stop here, so the focused button does not reopen the menu.
    if (["ArrowDown", "ArrowUp", "Home", "End", "Enter", " ", "Escape"].indexOf(e.key) !== -1) {
      e.stopPropagation();
    }
    switch (e.key) {
      case "ArrowDown": e.preventDefault(); setActive(st, st.active + 1, true); break;
      case "ArrowUp": e.preventDefault(); setActive(st, st.active - 1, true); break;
      case "Home": e.preventDefault(); setActive(st, 0, true); break;
      case "End": e.preventDefault(); setActive(st, st.items.length - 1, true); break;
      case "Enter": case " ": e.preventDefault(); pick(st, st.items[st.active]); break;
      case "Escape": e.preventDefault(); e.stopPropagation(); close(true); break;
      case "Tab": close(false); break;
      default:
        if (e.key.length === 1 && /\S/.test(e.key)) {
          var k = e.key.toLowerCase();
          var n = st.items.length;
          for (var step = 1; step <= n; step++) {
            var i = (st.active + step) % n;
            if (textOf(st.items[i]).toLowerCase().charAt(0) === k) { setActive(st, i, true); break; }
          }
        }
    }
  }, true);

  document.addEventListener("mousedown", function (e) {
    if (openMenu && !openMenu.menu.contains(e.target) &&
        !openMenu.select._ddButton.contains(e.target)) close(false);
  });
  window.addEventListener("resize", function () { close(false); });
  document.addEventListener("scroll", function (e) {
    if (openMenu && !openMenu.menu.contains(e.target)) close(false);
  }, true);

  function enhanceAll(root) {
    (root && root.querySelectorAll ? root : document)
      .querySelectorAll("select").forEach(enhance);
  }

  window.AssetoryDropdown = { enhance: enhance, enhanceAll: enhanceAll, refresh: refresh };
  document.addEventListener("DOMContentLoaded", function () { enhanceAll(document); });
  document.addEventListener("htmx:afterSwap", function (e) { enhanceAll(e.target); });
  document.addEventListener("htmx:historyRestore", function () { enhanceAll(document); });
})();
