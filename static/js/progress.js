/* Progress panel: one bar per job the server is working on (Plex sync, set
   saves, rescans, cleanups), on every page. Polls /progress quickly while
   something runs or a request is in flight, slowly otherwise, so a scheduled
   sync shows up too. */
(() => {
  "use strict";
  const FAST = 700;
  const SLOW = 5000;
  let timer = null;
  let inFlight = 0;
  let dock = null;

  function ensureDock() {
    if (dock) return dock;
    dock = document.createElement("div");
    dock.className = "jobs";
    dock.setAttribute("aria-label", "Work in progress");
    document.body.append(dock);
    return dock;
  }

  function jobRow(job) {
    const row = document.createElement("div");
    row.className = "job";
    const top = document.createElement("div");
    top.className = "job__top";
    const label = document.createElement("span");
    label.className = "job__label";
    label.textContent = job.label;
    const num = document.createElement("span");
    num.className = "job__num";
    const known = job.total > 0;
    const pct = known ? Math.min(100, Math.round((100 * job.done) / job.total)) : null;
    num.textContent = known ? `${job.done.toLocaleString()} / ${job.total.toLocaleString()}` : "";
    top.append(label, num);
    const bar = document.createElement("div");
    bar.className = "job__bar" + (known ? "" : " is-indeterminate");
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-label", job.label);
    if (known) {
      bar.setAttribute("aria-valuemin", "0");
      bar.setAttribute("aria-valuemax", "100");
      bar.setAttribute("aria-valuenow", String(pct));
    }
    const fill = document.createElement("i");
    if (known) fill.style.width = `${pct}%`;
    bar.append(fill);
    row.append(top, bar);
    if (job.step) {
      const step = document.createElement("span");
      step.className = "job__step";
      step.textContent = job.step;
      step.title = job.step;
      row.append(step);
    }
    return row;
  }

  function render(jobs) {
    const d = ensureDock();
    d.replaceChildren(...jobs.map(jobRow));
    d.hidden = jobs.length === 0;
    // Keep toasts clear of the panel.
    document.documentElement.style.setProperty(
      "--jobs-h", jobs.length ? `${d.offsetHeight + 8}px` : "0px");
  }

  async function poll() {
    clearTimeout(timer);
    let jobs = [];
    try {
      const r = await fetch("/progress", { cache: "no-store" });
      if (r.ok) jobs = (await r.json()).jobs || [];
    } catch { /* offline: try again later */ }
    render(jobs);
    timer = setTimeout(poll, jobs.length || inFlight ? FAST : SLOW);
  }

  // Anything htmx sends (poster and set saves, folder creation) polls fast.
  document.addEventListener("htmx:beforeRequest", () => { inFlight++; poll(); });
  document.addEventListener("htmx:afterRequest", () => {
    inFlight = Math.max(0, inFlight - 1);
    poll();
  });
  // Plain fetches from the Libraries page (Sync, Clean now, folder choices).
  window.assetoryProgressPoll = poll;

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", poll);
  else poll();
})();
