const current = new URLSearchParams(window.location.search).get("page") || "dashboard";

document.querySelectorAll("[data-page]").forEach((node) => {
  node.hidden = node.dataset.page !== current;
});

document.querySelectorAll("[data-link]").forEach((node) => {
  const href = new URL(node.href, window.location.href);
  node.setAttribute("aria-current", (href.searchParams.get("page") || "dashboard") === current ? "page" : "false");
});

const pageLabels = {
  dashboard: ["Dashboard", "Unified Preview / Daily Surface"],
  research: ["Research", "Dossiers / Evidence"],
  signals: ["Signals", "Review / Promotion"],
  targets: ["人物与 Lab", "Target Radar / Today + 30 Days"],
  target: ["目标档案", "Target Radar / Profile"],
  runs: ["Runs", "Runtime / Receipts"],
  sources: ["Sources", "Registry / Coverage"],
  settings: ["Settings", "Runtime / Appearance"],
};

const selectedLabel = pageLabels[current] || pageLabels.dashboard;
const title = document.querySelector("[data-page-title]");
const kicker = document.querySelector("[data-page-kicker]");
if (title) title.textContent = selectedLabel[0];
if (kicker) kicker.textContent = selectedLabel[1];
