(function () {
  const data = window.GETINFO_DETAIL_ITEMS || {};

  function init() {
    const params = new URLSearchParams(window.location.search);
    const page = params.get("page") || "dashboard";

    document.querySelectorAll("[data-item-link]").forEach((link) => {
      const item = link.dataset.itemLink;
      const url = new URL(window.location.href);
      url.searchParams.set("page", page);
      url.searchParams.set("item", item);
      link.href = `${url.pathname}?${url.searchParams.toString()}`;
      if ((params.get("item") || "") === item) {
        link.setAttribute("data-active-item", "true");
      } else {
        link.removeAttribute("data-active-item");
      }
    });

    document.querySelectorAll("[data-detail-root]").forEach((root) => {
      const activeItem = params.get("item") || root.dataset.defaultItem;
      const item = data[activeItem];
      if (!item) {
        root.innerHTML = "";
        return;
      }
      root.innerHTML = renderDetail(item);
    });
  }

  function meterRow(label, value) {
    return `
      <div class="detail-meter-row">
        <div class="detail-meter-label">${label}</div>
        <div class="detail-meter-track"><span style="width:${value}%"></span></div>
        <div class="detail-meter-value">${value}</div>
      </div>
    `;
  }

  function renderDetail(item) {
    return `
      <section class="detail-shell">
        <div class="detail-head">
          <div>
            <div class="detail-kicker">${item.route} · ${item.type}</div>
            <h2>${item.title}</h2>
          </div>
          <div class="detail-score" data-score="${item.score}">${item.score}</div>
        </div>

        <div class="detail-strength">
          ${meterRow("Trust", item.strength.trust)}
          ${meterRow("Novelty", item.strength.novelty)}
          ${meterRow("Graph", item.strength.graph)}
          ${meterRow("Action", item.strength.actionability)}
        </div>

        <div class="detail-section">
          <h3>摘要</h3>
          <p>${item.summary}</p>
        </div>

        <div class="detail-section">
          <h3>链接</h3>
          <ul class="detail-links">
            ${item.links.map((link) => `<li><a href="${link.url}">${link.label}</a></li>`).join("")}
          </ul>
        </div>

        <div class="detail-section">
          <h3>原文预览</h3>
          <p>${item.sourcePreview}</p>
        </div>

        <div class="detail-columns">
          <div class="detail-section">
            <h3>分类与记录</h3>
            <dl class="detail-kv">
              <div><dt>Source</dt><dd><a href="${item.sourceUrl}">${item.sourceLabel}</a></dd></div>
              <div><dt>Confidence</dt><dd>${item.confidence}</dd></div>
              <div><dt>Status</dt><dd>${item.status}</dd></div>
              ${item.taxonomy.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}
            </dl>
          </div>

          <div class="detail-section">
            <h3>Wiki / People / Graph</h3>
            <ul class="detail-links">
              ${item.wikiLinks.map((link) => `<li><a href="${link.href}">${link.label}</a></li>`).join("")}
            </ul>
            <dl class="detail-kv detail-kv-compact">
              ${item.relations.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}
            </dl>
          </div>
        </div>
      </section>
    `;
  }
  window.GETINFO_refreshDetails = init;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
