(function () {
  const WORKSPACE_SECTION_PAGE_SIZE = 20;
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
                <button class="master-row dossier-master-row" type="button" data-dossier-id="${escapeHtml(item.id || "")}">
                  <div>
                    <strong>${escapeHtml(item.title || item.id)}</strong>
                    <div class="table-note">${escapeHtml(item.maturity || "unknown")} · ${escapeHtml(item.status || "unknown")} · v${escapeHtml(item.version || 0)}</div>
                  </div>
                  <div class="score-quiet mono">${escapeHtml(item.priority || "")}</div>
                </button>
              `,
            )
            .join("")
        : '<div class="subtle">No research dossier is available yet.</div>';
      list.querySelectorAll("[data-dossier-id]").forEach((node) => {
        node.addEventListener("click", () => {
          loadDossierWorkspace(node.dataset.dossierId, node);
        });
      });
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

  async function loadDossierWorkspace(dossierId, selectedNode) {
    const detail = document.querySelector("[data-dossier-detail]");
    if (!detail || !dossierId) {
      return;
    }
    document.querySelectorAll("[data-dossier-id]").forEach((node) => {
      node.classList.toggle("is-active", node === selectedNode);
    });
    detail.innerHTML = `
      <div class="dossier-empty">
        <div class="panel-kicker">Loading Research Workspace</div>
        <h2>${escapeHtml(dossierId)}</h2>
        <p>Resolving frozen evidence, Paper Atlas, experiments, reviews, and outputs.</p>
      </div>
    `;
    try {
      const response = await fetch(`/api/dossiers/${encodeURIComponent(dossierId)}`, {
        headers: { Accept: "application/json" },
      });
      const workspace = await response.json();
      if (!response.ok) {
        throw new Error(workspace?._meta?.issues?.[0] || `HTTP ${response.status}`);
      }
      renderDossierWorkspace(workspace);
    } catch (error) {
      detail.innerHTML = `
        <div class="dossier-empty">
          <div class="panel-kicker">Workspace Unavailable</div>
          <h2>${escapeHtml(dossierId)}</h2>
          <p>${escapeHtml(error?.message || String(error))}</p>
        </div>
      `;
    }
  }

  function renderDossierWorkspace(workspace) {
    const detail = document.querySelector("[data-dossier-detail]");
    if (!detail) {
      return;
    }
    const summary = workspace.summary || {};
    const evidence = workspace.evidence?.items || [];
    const graphNodes = workspace.graph?.nodes || [];
    const graphEdges = workspace.graph?.edges || [];
    const atlas = workspace.paper_atlas?.data || null;
    const atlasArtifact = atlas?.artifact || {};
    const experiments = workspace.experiments?.items || [];
    const reviews = workspace.review_history?.items || [];
    const outputs = workspace.outputs?.items || [];
    const questions = (workspace.questions?.items || []).map((item) => ({
      kind: `Question · depth ${item.depth ?? 0}`,
      title: item.question_text,
      note: item.answer_summary || "Open evidence gap.",
      status: item.status,
      right: String(item.priority || "").toUpperCase(),
    }));
    const hypotheses = (workspace.hypotheses?.items || []).map((item) => ({
      kind: "Hypothesis",
      title: item.title,
      note: [item.statement, item.falsification_criteria ? `Falsify: ${item.falsification_criteria}` : ""]
        .filter(Boolean)
        .join(" "),
      status: item.status,
      right: `${Math.round(Number(item.confidence || 0) * 100)}%`,
    }));
    const forecasts = (workspace.forecasts?.items || []).map((item) => ({
      kind: item.horizon || "Forecast",
      title: item.title,
      note: item.forecast_text,
      status: item.status,
      right: `${Math.round(Number(item.confidence || 0) * 100)}%`,
    }));
    const actions = (workspace.actions?.items || []).map((item) => ({
      kind: item.action_type || "Action",
      title: item.objective,
      note: (item.success_criteria || []).join(" · "),
      status: item.status,
      right: String(item.priority || "").toUpperCase(),
    }));
    const evidenceRows = evidence.map((item) => ({
      kind: item.claim_type || "Evidence",
      title: item.source_document_id || item.ref_id || item.evidence_id,
      note: [item.evidence_id, item.document_chunk_id, item.relation_type].filter(Boolean).join(" · "),
      status: item.privacy_scope,
      right: `${Math.round(Number(item.confidence || 0) * 100)}%`,
    }));
    const experimentRows = experiments.map((item) => ({
      kind: item.experiment_type || "Experiment",
      title: item.title,
      note: [
        item.evaluation?.finding,
        item.decision?.rationale,
      ].filter(Boolean).join(" "),
      status: item.decision?.decision_type || item.evaluation?.status || item.status,
      right: item.status,
    }));
    const graphRows = graphEdges.map((item) => ({
      kind: item.edge_type || "Relation",
      title: `${entityLabel(graphNodes, item.from_entity_id)} → ${entityLabel(graphNodes, item.to_entity_id)}`,
      note: item.evidence_url || item.evidence_event_id || "",
      status: "evidence-bound",
      right: `${Math.round(Number(item.confidence || 0) * 100)}%`,
    }));
    const reviewRows = reviews.map((item) => ({
      kind: String(item.kind || "Review").replaceAll("_", " "),
      title: item.event_type || item.operation_key || item.review?.id || item.id || "Review record",
      note: item.review?.status || item.result_json?.critic_status || item.payload?.status || "",
      status: item.status || item.review?.status || "recorded",
      right: item.updated_at || item.created_at || "",
    }));
    const outputRows = outputs.map((item) => ({
      kind: item.product_id || "Output",
      title: item.title,
      note: (item.studyos_exports || []).map((entry) => entry.target_path).filter(Boolean).join(" · "),
      status: item.status,
      links: [
        artifactLink(item.markdown, "Markdown"),
        artifactLink(item.html, "HTML"),
      ].filter(Boolean),
    }));
    const atlasRows = atlas
      ? [{
          kind: "Paper Atlas",
          title: atlasArtifact.nodes?.find((node) => node.id === atlas.focal_paper_id)?.label || atlas.focal_paper_id,
          note: `${atlasArtifact.nodes?.length || 0} nodes · ${atlasArtifact.edges?.length || 0} relations · ${atlasArtifact.clusters?.length || 0} clusters`,
          status: `version ${atlas.version}`,
          right: shortHash(atlas.content_hash),
        }]
      : [];
    const sectionRows = {
      evidence: evidenceRows,
      questions,
      hypotheses,
      paperAtlas: atlasRows,
      graph: graphRows,
      experiments: experimentRows,
      forecasts,
      reviews: reviewRows,
      outputs: outputRows,
      actions,
    };

    detail.innerHTML = `
      <header class="dossier-header">
        <div class="panel-kicker">Research Workspace / ${escapeHtml(summary.primary_topic_id || "unassigned")}</div>
        <h2>${escapeHtml(summary.title || summary.id)}</h2>
        <p class="dossier-thesis">${escapeHtml(summary.thesis || "No thesis recorded.")}</p>
        <div class="dossier-meta">
          <span class="dossier-state">${escapeHtml(summary.status || "unknown")}</span>
          <span>${escapeHtml(summary.maturity || "unknown")}</span>
          <span>${escapeHtml(String(summary.priority || "").toUpperCase())}</span>
          <span>${escapeHtml(summary.privacy_scope || "")}</span>
          <span class="mono">workspace ${escapeHtml(workspace?._meta?.status || "unknown")}</span>
        </div>
      </header>
      <div class="dossier-metrics">
        ${dossierMetric("Evidence", evidence.length)}
        ${dossierMetric("Graph", `${graphNodes.length}/${graphEdges.length}`)}
        ${dossierMetric("Atlas", atlas ? `${atlasArtifact.nodes?.length || 0}/${atlasArtifact.edges?.length || 0}` : "—")}
        ${dossierMetric("Experiments", experiments.length)}
        ${dossierMetric("Reviews", reviews.length)}
        ${dossierMetric("Outputs", outputs.length)}
      </div>
      ${workspaceSection("Evidence Ledger", "Frozen source documents and claim-local bindings", sectionRows.evidence, "evidence")}
      ${workspaceSection("Question Tree", "What remains unresolved and what evidence answers it", sectionRows.questions, "questions")}
      ${workspaceSection("Hypothesis Portfolio", "Falsifiable ideas under active research", sectionRows.hypotheses, "hypotheses")}
      ${workspaceSection("Paper Atlas", "Lineage, neighboring work, methods, and research gaps", sectionRows.paperAtlas, "paperAtlas")}
      ${workspaceSection("People / Lab Graph", "Evidence-linked people, organizations, and research relations", sectionRows.graph, "graph")}
      ${workspaceSection("Experiment Ledger", "Plans, measurements, evaluations, and keep/revert decisions", sectionRows.experiments, "experiments")}
      ${workspaceSection("Forecast Ledger", "Time-bound expectations kept separate from facts", sectionRows.forecasts, "forecasts")}
      ${workspaceSection("Formal Review Ledger", "Critic, rereview, atlas, and foresight decisions", sectionRows.reviews, "reviews")}
      ${workspaceSection("Readable Outputs", "Markdown, HTML, and StudyOS draft destinations", sectionRows.outputs, "outputs")}
      ${workspaceSection("Action Ledger", "Research, search, implementation, and experiment work", sectionRows.actions, "actions")}
    `;
    bindWorkspaceExpanders(detail, sectionRows);
  }

  function entityLabel(nodes, entityId) {
    return nodes.find((item) => item.id === entityId)?.display_name || entityId || "unknown";
  }

  function artifactLink(artifact, label) {
    if (!artifact?.id) {
      return null;
    }
    return {
      label,
      href: `/api/artifacts/${encodeURIComponent(artifact.id)}`,
    };
  }

  function workspaceSection(title, subtitle, rows, sectionKey) {
    const items = Array.isArray(rows) ? rows : [];
    const visibleCount = Math.min(items.length, WORKSPACE_SECTION_PAGE_SIZE);
    return `
      <section class="dossier-section">
        <div class="panel-kicker">${escapeHtml(subtitle)}</div>
        <div class="dossier-section-heading">
          <h3>${escapeHtml(title)}</h3>
          <span class="mono">${escapeHtml(items.length)}</span>
        </div>
        <div
          class="dossier-stream"
          data-workspace-stream="${escapeHtml(sectionKey)}"
          data-visible-count="${visibleCount}"
        >${workspaceStreamBody(items, sectionKey, visibleCount)}</div>
      </section>
    `;
  }

  function workspaceStreamBody(items, sectionKey, visibleCount) {
    if (!items.length) {
      return '<div class="subtle">No current entries.</div>';
    }
    const visible = items
      .slice(0, visibleCount)
      .map((item) => workspaceEntry(item))
      .join("");
    const remaining = Math.max(0, items.length - visibleCount);
    if (!remaining) {
      return visible;
    }
    const nextCount = Math.min(WORKSPACE_SECTION_PAGE_SIZE, remaining);
    return `
      ${visible}
      <button
        class="workspace-expand-button"
        type="button"
        data-workspace-expand="${escapeHtml(sectionKey)}"
      >
        <span>Show ${nextCount} more</span>
        <span class="mono">${remaining} remaining</span>
      </button>
    `;
  }

  function bindWorkspaceExpanders(root, sections) {
    root.querySelectorAll("[data-workspace-expand]").forEach((button) => {
      button.addEventListener("click", () => {
        const sectionKey = button.dataset.workspaceExpand;
        const rows = sections[sectionKey] || [];
        const stream = root.querySelector(`[data-workspace-stream="${sectionKey}"]`);
        if (!stream) {
          return;
        }
        const current = Number(stream.dataset.visibleCount || 0);
        const next = Math.min(rows.length, current + WORKSPACE_SECTION_PAGE_SIZE);
        stream.dataset.visibleCount = String(next);
        stream.innerHTML = workspaceStreamBody(rows, sectionKey, next);
        bindWorkspaceExpanders(stream, sections);
      });
    });
  }

  function workspaceEntry(item) {
    const links = (item.links || [])
      .map((link) => `<a class="dossier-output-link" href="${escapeHtml(link.href)}" target="_blank" rel="noreferrer">${escapeHtml(link.label)}</a>`)
      .join("");
    return `
      <div class="dossier-entry">
        <div class="dossier-entry-kind">${escapeHtml(item.kind || "")}</div>
        <div>
          <div class="dossier-entry-title">${escapeHtml(item.title || "")}</div>
          ${item.note ? `<div class="dossier-entry-note">${escapeHtml(item.note)}</div>` : ""}
          ${links ? `<div class="dossier-entry-links">${links}</div>` : ""}
        </div>
        <div class="dossier-entry-state">
          <span class="dossier-state">${escapeHtml(item.status || "")}</span>
          ${item.right ? `<div class="mono">${escapeHtml(item.right)}</div>` : ""}
        </div>
      </div>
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
