(function () {
  const data = window.GETINFO_SERVER_DATA;
  if (!data) {
    return;
  }

  if (data.detailItems) {
    window.GETINFO_DETAIL_ITEMS = data.detailItems;
  }

  const detailIds = Object.keys(window.GETINFO_DETAIL_ITEMS || {});
  if (detailIds.length && !new URLSearchParams(window.location.search).get("item")) {
    document.querySelectorAll("[data-detail-root]").forEach((node, index) => {
      const preferred = detailIds[Math.min(index, detailIds.length - 1)];
      if (!window.GETINFO_DETAIL_ITEMS[node.dataset.defaultItem || ""]) {
        node.dataset.defaultItem = preferred;
      }
    });
  }

  applyMeta(data.meta || {});
  applyCounts(data.counts || {});
  applyHero(data.hero || {});
  applySignals(data.signals || {});
  applyRuns(data.runs || {});
  applySources(data.sources || {});
  applyTargetRadar(data.targetRadar || {}, data.targetDetail || null);
  applyDossiers(data.dossiers || {});
  applyRuntimeDoctor(data.runtimeDoctor || {});
  applyOpsFeed(data.opsFeed || {});

  function applyMeta(meta) {
    setText("[data-current-edition]", meta.editionDate);
    setText("[data-current-brief]", meta.briefId);
    setText("[data-meta-timezone]", meta.timezone);
    setText("[data-meta-date]", meta.editionDate);
    setText("[data-meta-brief]", meta.briefId);
    setText("[data-meta-privacy]", meta.privacy);
    setText("[data-brief-heading]", meta.reportTitle);
  }

  function applyCounts(counts) {
    Object.entries(counts).forEach(([key, value]) => {
      const node = document.querySelector(`[data-kpi="${key}"]`);
      if (node) {
        node.textContent = value;
      }
    });
  }

  function applyHero(hero) {
    setText("[data-hero-title]", hero.title);
    setText("[data-hero-lead]", hero.lead);

    const topSignals = document.querySelector("[data-top-signals]");
    if (topSignals && Array.isArray(hero.topSignals) && hero.topSignals.length) {
      topSignals.innerHTML = hero.topSignals
        .map(
          (item) => `
            <article>
              <div class="tagline">${escapeHtml(item.route || "Signal")}</div>
              <h3><a href="?page=dashboard&item=${encodeURIComponent(item.id)}" data-item-link="${escapeHtml(item.id)}">${escapeHtml(item.title)}</a></h3>
              <div>${escapeHtml(item.blurb || "")}</div>
            </article>
          `,
        )
        .join("");
    }

    const actionQueue = document.querySelector("[data-action-queue]");
    if (actionQueue && Array.isArray(hero.actionQueue) && hero.actionQueue.length) {
      actionQueue.innerHTML = hero.actionQueue
        .map(
          (item) => `
            <div class="queue-row">
              <div>
                <strong>${escapeHtml(item.title)}</strong>
                <div class="kicker">${escapeHtml(item.note || "")}</div>
              </div>
              <div class="priority-pill">${escapeHtml(item.priority || "")}</div>
            </div>
          `,
        )
        .join("");
    }
  }

  function applySignals(signals) {
    const list = document.querySelector("[data-signals-master-list]");
    if (!list || !Array.isArray(signals.items) || !signals.items.length) {
      return;
    }

    list.innerHTML = signals.items
      .map(
        (item) => `
          <div class="master-row">
            <div>
              <strong><a href="?page=signals&item=${encodeURIComponent(item.id)}" data-item-link="${escapeHtml(item.id)}">${escapeHtml(item.title)}</a></strong>
              <div class="table-note">${escapeHtml(item.note || "")}</div>
            </div>
            <div class="score-quiet mono">${escapeHtml(String(item.score ?? ""))}</div>
          </div>
        `,
      )
      .join("");
  }

  function applyRuns(runs) {
    const list = document.querySelector("[data-runs-list]");
    if (list && Array.isArray(runs.items) && runs.items.length) {
      list.innerHTML = runs.items
        .map(
          (item) => `
            <div class="master-row">
              <div>
                <strong>${escapeHtml(item.label)}</strong>
                <div class="table-note mono">${escapeHtml(item.runId)}</div>
              </div>
              <div class="score-quiet">${escapeHtml(item.status)}</div>
            </div>
          `,
        )
        .join("");
    }

    const body = document.querySelector("[data-run-detail-body]");
    const trace = document.querySelector("[data-run-trace]");
    if (!runs.active || !body || !trace) {
      return;
    }

    body.innerHTML = [
      row("Status", runs.active.status),
      row("Contract", runs.active.contract),
      row("Capsule", runs.active.capsulePath, true),
      row("Artifact", runs.active.artifactDir, true),
      row("Started", runs.active.startedAt),
      row("Finished", runs.active.finishedAt),
    ].join("");
    trace.textContent = runs.active.trace || "No trace lines available.";
  }

  function applySources(sources) {
    const sourceBody = document.querySelector("[data-sources-body]");
    if (sourceBody && Array.isArray(sources.items) && sources.items.length) {
      sourceBody.innerHTML = sources.items
        .map(
          (item) => `
            <tr>
              <td>${escapeHtml(item.name)}</td>
              <td>${escapeHtml(item.type)}</td>
              <td>${escapeHtml(item.status)}</td>
              <td>${escapeHtml(item.lane || "")}</td>
            </tr>
          `,
        )
        .join("");
    }

    const peopleBody = document.querySelector("[data-people-body]");
    if (peopleBody && Array.isArray(sources.people) && sources.people.length) {
      peopleBody.innerHTML = sources.people
        .map(
          (item) => `
            <tr>
              <td>${escapeHtml(item.name)}</td>
              <td>${escapeHtml(item.channel || "")}</td>
              <td>${escapeHtml(item.priority || "")}</td>
              <td>${escapeHtml(item.focus || "")}</td>
            </tr>
          `,
        )
        .join("");
    }
  }

  function applyTargetRadar(radar, detail) {
    const summary = radar.summary || {};
    Object.entries(summary).forEach(([key, value]) => {
      document.querySelectorAll(`[data-target-kpi="${key}"]`).forEach((node) => {
        node.textContent = String(value ?? 0);
      });
    });

    const list = document.querySelector("[data-target-list]");
    const search = document.querySelector("[data-target-search]");
    const filterButtons = Array.from(document.querySelectorAll("[data-target-filter]"));
    const items = Array.isArray(radar.items) ? radar.items : [];
    let activeFilter = "all";

    function renderTargets() {
      if (!list) return;
      const query = String(search?.value || "").trim().toLowerCase();
      const visible = items.filter((item) => {
        if (activeFilter !== "all" && item.type !== activeFilter) return false;
        const haystack = [item.displayName, item.whyTracked, ...(item.researchTopics || [])]
          .join(" ")
          .toLowerCase();
        return !query || haystack.includes(query);
      });
      list.innerHTML = visible.length
        ? visible.map(targetIndexRow).join("")
        : '<div class="subtle target-no-results">没有匹配的目标。</div>';
    }

    filterButtons.forEach((button) => {
      button.addEventListener("click", () => {
        activeFilter = button.dataset.targetFilter || "all";
        filterButtons.forEach((candidate) => {
          candidate.setAttribute("aria-pressed", candidate === button ? "true" : "false");
        });
        renderTargets();
      });
    });
    search?.addEventListener("input", renderTargets);
    renderTargets();

    const detailRoot = document.querySelector("[data-target-detail]");
    if (!detailRoot || !detail || detail.status === "not_found") return;
    const sources = Array.isArray(detail.sources) ? detail.sources : [];
    const relationships = Array.isArray(detail.relationships) ? detail.relationships : [];
    const profile = detail.profileSections || {};
    detailRoot.innerHTML = `
      <header class="target-profile-header">
        <div>
          <div class="page-kicker">${escapeHtml(detail.type || "target")} · ${escapeHtml(detail.priority || "")}</div>
          <h2>${escapeHtml(detail.displayName || detail.id)}</h2>
          <p>${escapeHtml(detail.whyTracked || "")}</p>
          ${detail.personalizedFollowingSeed ? '<span class="target-personalized">你的公开 Following</span>' : ""}
        </div>
        <div class="target-profile-state">
          <strong>${escapeHtml(detail.todayActivityCount ?? 0)}</strong>
          <span>今日动态</span>
          <small>${escapeHtml(detail.freshnessStatus || "unknown")}</small>
        </div>
      </header>
      ${targetSection("今日新动态", detail.todayActivity, "今天没有发现可靠的新动态。")}
      ${targetSection("官方与本人来源", detail.officialActivity, "最近 30 天没有可验证的官方动态。")}
      ${targetSection("外部评论与相关提及", detail.mentionActivity, "最近 30 天没有完成绑定的外部提及。")}
      <section class="target-section">
        <div class="target-section-heading"><span>全部信息源</span><small>${sources.length} sources</small></div>
        ${sourceTable(sources)}
      </section>
      <section class="target-section target-profile-columns">
        <div>
          <div class="target-section-heading"><span>研究制品</span><small>papers / projects / code / talks</small></div>
          ${profileList("论文", profile.papers)}
          ${profileList("项目", profile.projects)}
          ${profileList("代码", profile.codeRepositories)}
          ${profileList("演讲", profile.talks)}
          ${profileList("招聘", profile.hiringSignals)}
        </div>
        <div>
          <div class="target-section-heading"><span>人物与机构关系</span><small>${relationships.length} edges</small></div>
          ${relationshipList(relationships)}
        </div>
      </section>
      <section class="target-section">
        <div class="target-section-heading"><span>缺口与诊断</span><small>coverage / capture</small></div>
        <div class="target-diagnostics">
          <div><strong>${escapeHtml((detail.diagnostics?.missingChannels || []).length)}</strong><span>缺失渠道</span></div>
          <div><strong>${escapeHtml(detail.diagnostics?.sourceFailureCount || 0)}</strong><span>来源失败</span></div>
          <div><strong>${escapeHtml(Math.round(Number(detail.sourceCoverage || 0) * 100))}%</strong><span>来源覆盖</span></div>
        </div>
        <div class="table-note">${escapeHtml((detail.diagnostics?.missingChannels || []).join(" · ") || "没有登记中的渠道缺口")}</div>
      </section>
    `;
  }

  function targetIndexRow(item) {
    const coverage = Math.round(Number(item.sourceCoverage || 0) * 100);
    return `
      <a class="target-index-row" href="?page=target&id=${encodeURIComponent(item.id)}">
        <div class="target-kind">${escapeHtml(item.type === "lab" ? "LAB" : "PERSON")}</div>
        <div class="target-index-main">
          <strong>${escapeHtml(item.displayName || item.id)}</strong>
          <span>${escapeHtml(item.whyTracked || "")}</span>
          ${item.personalizedFollowingSeed ? '<small class="target-personalized">你的公开 Following</small>' : ""}
        </div>
        <div class="target-index-metric"><strong>${escapeHtml(item.todayActivityCount || 0)}</strong><span>today</span></div>
        <div class="target-index-metric"><strong>${escapeHtml(coverage)}%</strong><span>sources</span></div>
        <div class="target-index-health" data-health="${escapeHtml(item.freshnessStatus || "unknown")}">${escapeHtml(item.freshnessStatus || "unknown")}</div>
      </a>
    `;
  }

  function targetSection(title, items, emptyText) {
    const rows = Array.isArray(items) ? items : [];
    return `
      <section class="target-section">
        <div class="target-section-heading"><span>${escapeHtml(title)}</span><small>${rows.length}</small></div>
        <div class="target-activity-list">
          ${rows.length ? rows.map(targetActivityRow).join("") : `<div class="subtle">${escapeHtml(emptyText)}</div>`}
        </div>
      </section>
    `;
  }

  function targetActivityRow(item) {
    const timestamp = item.publishedAt || item.observedAt || "";
    const basis = item.timestampBasis === "fetched_at" ? "抓取时间" : "发布时间";
    const title = escapeHtml(item.title || "Untitled update");
    return `
      <article class="target-activity-row">
        <div><span>${escapeHtml(item.sourceName || item.sourceId || "source")}</span><small>${escapeHtml(item.role || "")}</small></div>
        <div><a href="${escapeHtml(item.url || "#")}" target="_blank" rel="noreferrer">${title}</a><small>${escapeHtml(item.bindingEvidence || "")}</small></div>
        <time>${escapeHtml(basis)}<br>${escapeHtml(timestamp)}</time>
      </article>
    `;
  }

  function sourceTable(sources) {
    if (!sources.length) return '<div class="subtle">尚未绑定正式来源。</div>';
    return `
      <div class="target-source-table">
        ${sources.map((source) => `
          <div class="target-source-row">
            <div><a href="${escapeHtml(source.canonicalUrl || "#")}" target="_blank" rel="noreferrer">${escapeHtml(source.displayName || source.id)}</a><small>${escapeHtml(source.sourceType || "")}</small></div>
            <span>${escapeHtml(source.lifecycleStatus || "")}</span>
            <span>${escapeHtml(source.healthStatus || "")}</span>
            <time>${escapeHtml(source.lastCapturedAt || "尚未成功采集")}</time>
          </div>
        `).join("")}
      </div>
    `;
  }

  function profileList(label, values) {
    const items = Array.isArray(values) ? values : [];
    const rendered = items.slice(0, 8).map((item) => {
      if (!item || typeof item !== "object") {
        return `<span>${escapeHtml(String(item))}</span>`;
      }
      const title = escapeHtml(item.title || item.name || item.url || "Untitled product");
      const url = escapeHtml(item.url || "");
      const metadata = [item.sourceType, item.publishedAt].filter(Boolean).join(" · ");
      return `
        <span class="target-profile-product">
          ${url ? `<a href="${url}" target="_blank" rel="noreferrer">${title}</a>` : `<span>${title}</span>`}
          ${metadata ? `<small>${escapeHtml(metadata)}</small>` : ""}
        </span>
      `;
    }).join("");
    return `<div class="target-profile-list"><strong>${escapeHtml(label)}</strong>${rendered || '<span class="subtle">本轮未发现经过来源绑定的条目</span>'}</div>`;
  }

  function relationshipList(items) {
    if (!items.length) return '<div class="subtle">尚未形成经过证据绑定的关系。</div>';
    return `<div class="target-relationship-list">${items.slice(0, 20).map((item) => `<div><strong>${escapeHtml(item.fromName)}</strong><span>${escapeHtml(item.edgeType)}</span><strong>${escapeHtml(item.toName)}</strong><small>${escapeHtml(Math.round(Number(item.confidence || 0) * 100))}%</small></div>`).join("")}</div>`;
  }

  function applyDossiers(dossiers) {
    const summary = dossiers.summary || {};
    Object.entries(summary).forEach(([key, value]) => {
      document.querySelectorAll(`[data-dossier-kpi="${key}"]`).forEach((node) => {
        node.textContent = String(value ?? 0);
      });
    });

    const list = document.querySelector("[data-dossier-list]");
    const items = Array.isArray(dossiers.items) ? dossiers.items : [];
    if (list) {
      list.innerHTML = items.length
        ? items
            .map(
              (item) => `
                <div class="master-row">
                  <div>
                    <strong>${escapeHtml(item.title || item.id)}</strong>
                    <div class="table-note">${escapeHtml(item.maturity || "unknown")} · ${escapeHtml(item.status || "unknown")} · v${escapeHtml(item.version || 0)}</div>
                  </div>
                  <div class="score-quiet mono">${escapeHtml(item.priority || "")}</div>
                </div>
              `,
            )
            .join("")
        : '<div class="subtle">No research dossier is available yet.</div>';
    }

    const detail = document.querySelector("[data-dossier-detail]");
    const dossier = dossiers.latestDossier;
    if (!detail || !dossier) {
      return;
    }
    const latest = dossiers.latestDetail || {};
    detail.innerHTML = `
      <header class="dossier-header">
        <div class="panel-kicker">Latest Dossier / ${escapeHtml(dossier.topicId || "unassigned")}</div>
        <h2>${escapeHtml(dossier.title || dossier.id)}</h2>
        <p class="dossier-thesis">${escapeHtml(dossier.thesis || "No thesis recorded.")}</p>
        <div class="dossier-meta">
          <span class="dossier-state">${escapeHtml(dossier.status || "unknown")}</span>
          <span>${escapeHtml(dossier.maturity || "unknown")}</span>
          <span>${escapeHtml(dossier.priority || "")}</span>
          <span>${escapeHtml(dossier.privacyScope || "")}</span>
          <span class="mono">snapshot v${escapeHtml(dossier.snapshotVersion || 0)} · ${escapeHtml(shortHash(dossier.snapshotHash))}</span>
        </div>
      </header>
      <div class="dossier-metrics">
        ${dossierMetric("Evidence", dossier.evidenceCount)}
        ${dossierMetric("Open questions", dossier.openQuestionCount)}
        ${dossierMetric("Active hypotheses", dossier.activeHypothesisCount)}
        ${dossierMetric("Open actions", dossier.openActionCount)}
      </div>
      ${dossierSection("Open Questions", "What the institute still needs to resolve", latest.questions, "question")}
      ${dossierSection("Hypotheses", "Claims under active testing and their falsification criteria", latest.hypotheses, "hypothesis")}
      ${dossierSection("Forecast Ledger", "Time-bound expectations kept separate from facts", latest.forecasts, "forecast")}
      ${dossierSection("Action Ledger", "Research, search, implementation, and experiment work", latest.actions, "action")}
    `;
  }

  function dossierMetric(label, value) {
    return `<div><span class="panel-kicker">${escapeHtml(label)}</span><strong>${escapeHtml(value ?? 0)}</strong></div>`;
  }

  function dossierSection(title, subtitle, items, kind) {
    const rows = Array.isArray(items) ? items : [];
    const body = rows.length
      ? rows.map((item) => dossierEntry(item, kind)).join("")
      : '<div class="subtle">No current entries.</div>';
    return `
      <section class="dossier-section">
        <div class="panel-kicker">${escapeHtml(subtitle)}</div>
        <h3>${escapeHtml(title)}</h3>
        <div class="dossier-stream">${body}</div>
      </section>
    `;
  }

  function dossierEntry(item, kind) {
    if (kind === "question") {
      return dossierEntryMarkup("Question", item.text, item.answerSummary, item.status, item.priority);
    }
    if (kind === "hypothesis") {
      const note = [item.statement, item.falsificationCriteria ? `Falsify: ${item.falsificationCriteria}` : ""]
        .filter(Boolean)
        .join(" ");
      return dossierEntryMarkup(
        "Hypothesis",
        item.title,
        note,
        item.status,
        `${Math.round(Number(item.confidence || 0) * 100)}%`,
      );
    }
    if (kind === "forecast") {
      return dossierEntryMarkup(
        item.horizon || "Forecast",
        item.title,
        item.text,
        item.status,
        `${Math.round(Number(item.confidence || 0) * 100)}%`,
      );
    }
    return dossierEntryMarkup(
      item.actionType || "Action",
      item.objective,
      [item.assignedAgentId, item.targetType && item.targetId ? `${item.targetType}:${item.targetId}` : ""]
        .filter(Boolean)
        .join(" · "),
      item.status,
      item.priority,
    );
  }

  function dossierEntryMarkup(kind, title, note, status, right) {
    return `
      <div class="dossier-entry">
        <div class="dossier-entry-kind">${escapeHtml(kind || "")}</div>
        <div>
          <div class="dossier-entry-title">${escapeHtml(title || "")}</div>
          ${note ? `<div class="dossier-entry-note">${escapeHtml(note)}</div>` : ""}
        </div>
        <div class="dossier-entry-state">
          <span class="dossier-state">${escapeHtml(status || "")}</span>
          ${right ? `<div class="mono">${escapeHtml(right)}</div>` : ""}
        </div>
      </div>
    `;
  }

  function shortHash(value) {
    const text = String(value || "");
    return text ? text.slice(0, 12) : "no snapshot";
  }

  function applyRuntimeDoctor(runtimeDoctor) {
    const deployment = runtimeDoctor.deployment || {};
    const health = runtimeDoctor.health || {};
    const deploymentStatus = String(deployment.status || "unknown");
    const healthStatus = String(health.status || "unknown");
    setStatus("[data-runtime-doctor-deployment-status]", deploymentStatus);
    setStatus("[data-runtime-doctor-health-status]", healthStatus);
    setText("[data-runtime-doctor-summary]", `${deploymentStatus} / ${healthStatus}`);
    setText(
      "[data-runtime-doctor-deployment-note]",
      `${deployment.checkCount || 0} checks · ${(deployment.failedChecks || []).length} failed`,
    );
    setText(
      "[data-runtime-doctor-health-note]",
      `${health.checkCount || 0} checks · ${(health.failedChecks || []).length} failed`,
    );

    const failureList = document.querySelector("[data-runtime-doctor-failures]");
    if (!failureList) {
      return;
    }
    const failures = [
      ...(deployment.failedChecks || []).map((item) => ({ scope: "Deployment", ...item })),
      ...(health.failedChecks || []).map((item) => ({ scope: "Health", ...item })),
    ];
    if (!failures.length) {
      failureList.innerHTML = '<div class="subtle">All doctor checks are passing.</div>';
      return;
    }
    failureList.innerHTML = failures
      .slice(0, 6)
      .map(
        (item) => `
          <div class="doctor-failure-row">
            <div class="mono">${escapeHtml(item.scope || "")}</div>
            <div>
              <strong>${escapeHtml(item.id || "")}</strong>
              <div class="table-note">${escapeHtml(item.reason || item.path || "")}</div>
            </div>
          </div>
        `,
      )
      .join("");
  }

  function applyOpsFeed(opsFeed) {
    const list = document.querySelector("[data-ops-feed]");
    if (!list) {
      return;
    }
    const items = Array.isArray(opsFeed.items) ? opsFeed.items : [];
    if (!items.length) {
      list.innerHTML = '<div class="subtle">No ops events yet.</div>';
      return;
    }
    list.innerHTML = items
      .slice(0, 8)
      .map(
        (item) => `
          <div class="ops-feed-row">
            <div>
              <strong>${escapeHtml(item.title || item.kind || "Ops event")}</strong>
              <div class="table-note">${escapeHtml(item.kind || "")} · ${escapeHtml(item.status || "")} · ${escapeHtml(item.notificationStatus || "no notification")}</div>
              <div class="table-note">${escapeHtml(item.note || "")}</div>
              <div class="table-note mono">${escapeHtml(item.path || "")}</div>
            </div>
            <div class="score-quiet mono">${escapeHtml(item.timestamp || "")}</div>
          </div>
        `,
      )
      .join("");
  }

  function setStatus(selector, value) {
    document.querySelectorAll(selector).forEach((node) => {
      node.textContent = value;
      node.dataset.status = value.toLowerCase();
    });
  }

  function row(label, value, mono) {
    return `<tr><td>${escapeHtml(label)}</td><td${mono ? ' class="mono"' : ""}>${escapeHtml(value || "—")}</td></tr>`;
  }

  function setText(selector, value) {
    if (!value) {
      return;
    }
    document.querySelectorAll(selector).forEach((node) => {
      node.textContent = value;
    });
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }
})();
