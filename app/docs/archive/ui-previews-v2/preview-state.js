(function () {
  const styles = ["g", "c", "l"];
  const modes = ["light", "dark"];
  const pages = [
    "dashboard",
    "research",
    "signals",
    "targets",
    "target",
    "runs",
    "sources",
    "settings",
  ];

  const pageTitles = {
    dashboard: { title: "Dashboard", kicker: "Unified Preview / Daily Surface" },
    research: { title: "Research", kicker: "Dossiers / Hypotheses / Experiments" },
    signals: { title: "Signals", kicker: "Candidate Queue / Detail Review" },
    targets: { title: "人物与 Lab", kicker: "Target Radar / Today + 30 Days" },
    target: { title: "目标档案", kicker: "Target Radar / Profile" },
    runs: { title: "Runs", kicker: "Execution / Trace / Health" },
    sources: { title: "Sources", kicker: "Registry / Graph / Coverage" },
    settings: { title: "Settings", kicker: "Theme / Consistency / Archive" },
  };

  const styleLabels = {
    g: "G / Grid",
    c: "C / Console",
    l: "L / Ledger",
  };

  const modeLabels = {
    light: "Light",
    dark: "Dark",
  };

  const params = new URLSearchParams(window.location.search);
  const state = {
    style: pick("style", styles, localStorage.getItem("getinfo.preview.style") || "g"),
    mode: pick("mode", modes, localStorage.getItem("getinfo.preview.mode") || "light"),
    page: pick("page", pages, "dashboard"),
  };

  syncUrl();
  applyState();

  document.querySelectorAll("[data-style-option]").forEach((button) => {
    button.addEventListener("click", () => {
      state.style = pickValue(button.dataset.styleOption, styles, state.style);
      localStorage.setItem("getinfo.preview.style", state.style);
      syncUrl();
      applyState();
    });
  });

  document.querySelectorAll("[data-mode-option]").forEach((button) => {
    button.addEventListener("click", () => {
      state.mode = pickValue(button.dataset.modeOption, modes, state.mode);
      localStorage.setItem("getinfo.preview.mode", state.mode);
      syncUrl();
      applyState();
    });
  });

  document.querySelectorAll("[data-link]").forEach((link) => {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      const nextPage = pickValue(link.dataset.link, pages, state.page);
      state.page = nextPage;
      syncUrl();
      applyState();
    });
  });

  window.addEventListener("popstate", () => {
    const fresh = new URLSearchParams(window.location.search);
    state.style = pickValue(fresh.get("style"), styles, state.style);
    state.mode = pickValue(fresh.get("mode"), modes, state.mode);
    state.page = pickValue(fresh.get("page"), pages, state.page);
    applyState();
  });

  function applyState() {
    document.documentElement.dataset.style = state.style;
    document.documentElement.dataset.mode = state.mode;

    document.querySelectorAll("[data-page]").forEach((section) => {
      section.hidden = section.dataset.page !== state.page;
    });

    document.querySelectorAll("[data-link]").forEach((link) => {
      const nextPage = link.dataset.link || "dashboard";
      const url = new URL(window.location.href);
      url.searchParams.set("page", nextPage);
      url.searchParams.set("style", state.style);
      url.searchParams.set("mode", state.mode);
      link.href = `${url.pathname}?${url.searchParams.toString()}`;
      link.setAttribute("aria-current", nextPage === state.page ? "page" : "false");
    });

    document.querySelectorAll("[data-style-option]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.styleOption === state.style));
    });

    document.querySelectorAll("[data-mode-option]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.modeOption === state.mode));
    });

    const meta = pageTitles[state.page];
    document.querySelectorAll("[data-page-title]").forEach((node) => {
      node.textContent = meta.title;
    });
    document.querySelectorAll("[data-page-kicker]").forEach((node) => {
      node.textContent = meta.kicker;
    });
    document.querySelectorAll("[data-current-style]").forEach((node) => {
      node.textContent = styleLabels[state.style];
    });
    document.querySelectorAll("[data-current-mode]").forEach((node) => {
      node.textContent = modeLabels[state.mode];
    });

    document.title = `GetInformation ${styleLabels[state.style]} / ${meta.title}`;

    if (typeof window.GETINFO_refreshDetails === "function") {
      window.GETINFO_refreshDetails();
    }
  }

  function syncUrl() {
    const url = new URL(window.location.href);
    url.searchParams.set("page", state.page);
    url.searchParams.set("style", state.style);
    url.searchParams.set("mode", state.mode);
    history.replaceState({}, "", `${url.pathname}?${url.searchParams.toString()}`);
  }

  function pick(key, allowed, fallback) {
    return pickValue(params.get(key), allowed, fallback);
  }

  function pickValue(value, allowed, fallback) {
    return allowed.includes(value || "") ? value : fallback;
  }
})();
