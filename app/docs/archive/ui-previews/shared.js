const page = new URLSearchParams(window.location.search).get("page") || "dashboard";

document.querySelectorAll("[data-page]").forEach((node) => {
  node.classList.toggle("active", node.dataset.page === page);
});

document.querySelectorAll("[data-page-link]").forEach((node) => {
  const target = new URL(node.href, window.location.href);
  const targetPage = target.searchParams.get("page") || "dashboard";
  node.classList.toggle("active", targetPage === page);
});
