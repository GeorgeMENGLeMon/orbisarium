const current = new URLSearchParams(window.location.search).get("page") || "dashboard";

document.querySelectorAll("[data-page]").forEach((node) => {
  node.hidden = node.dataset.page !== current;
});

document.querySelectorAll("[data-link]").forEach((node) => {
  const href = new URL(node.href, window.location.href);
  node.setAttribute("aria-current", (href.searchParams.get("page") || "dashboard") === current ? "page" : "false");
});
