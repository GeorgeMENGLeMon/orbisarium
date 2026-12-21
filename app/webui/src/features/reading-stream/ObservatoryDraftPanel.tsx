import { useState } from "react";
import { AlertTriangle, ArrowUpRight, Check, Info, Plus, Sparkles, X } from "lucide-react";
import { RequestError } from "../../api/workbench";
import { publicSourceUrl } from "../reader/sourceMarkupPolicy";
import type {
  LibraryCaptureStatus,
  LibraryChannelKind,
  LibraryProfile,
  LibraryVerificationStatus,
} from "./client";
import {
  commitObservatoryDraft,
  createObservatoryDraft,
  type ObservatoryDraft,
  type ObservatoryDraftChannel,
} from "./observatoryClient";

const captureLabels: Record<LibraryCaptureStatus, string> = {
  unverified: "抓取未验证",
  rss_verified: "RSS/Atom 已测通",
  rate_limited: "限流 / 拒绝抓取",
  manual_only: "仅人工核阅",
};
const verificationLabels: Record<LibraryVerificationStatus, string> = {
  verified_identity: "身份已核对",
  unverified: "身份未核验",
  snapshot_only: "仅历史截面",
};
const sourceRoleOptions: { value: string; label: string }[] = [
  { value: "homepage_identity", label: "个人主页 / 身份页" },
  { value: "personal_blog", label: "个人博客" },
  { value: "institution_author_page", label: "机构作者页" },
  { value: "official_blog", label: "官方研究博客" },
  { value: "atom_feed", label: "Atom 订阅源" },
  { value: "rss_feed", label: "RSS 订阅源" },
  { value: "seminar_directory", label: "学术讲座目录" },
  { value: "content_extractor", label: "正文与元数据提取器" },
  { value: "academic_index", label: "学术索引 (Scholar / OpenReview)" },
  { value: "code_repository", label: "开源代码仓库" },
  { value: "social_primary", label: "社交动态主入口" },
  { value: "other", label: "公开链接" },
];

type DraftStep = { id: string; title: string; url: string; why: string };

export default function ObservatoryDraftPanel({
  onCommitted,
  onOpenExisting,
  onCancel,
}: {
  onCommitted: (profile: LibraryProfile) => void;
  onOpenExisting: (profileId: string) => void;
  onCancel: () => void;
}) {
  const [rawInput, setRawInput] = useState("");
  const [inputKind, setInputKind] = useState<"auto" | "person" | "organization">("auto");
  const [inputNotes, setInputNotes] = useState("");
  const [draft, setDraft] = useState<ObservatoryDraft | null>(null);
  const [loadingDraft, setLoadingDraft] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [error, setError] = useState("");

  // Editable reviewed fields
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"person" | "organization">("person");
  const [disambiguation, setDisambiguation] = useState("");
  const [why, setWhy] = useState("");
  const [topicsText, setTopicsText] = useState("");
  const [researchThread, setResearchThread] = useState("");
  const [openQuestionsText, setOpenQuestionsText] = useState("");
  const [channels, setChannels] = useState<ObservatoryDraftChannel[]>([]);
  const [readingSteps, setReadingSteps] = useState<DraftStep[]>([]);
  const [humanReviewed, setHumanReviewed] = useState(false);

  // Add extra candidate channel inside review form
  const [extraUrl, setExtraUrl] = useState("");
  const [extraKind, setExtraKind] = useState<LibraryChannelKind>("website");
  const [extraRole, setExtraRole] = useState("homepage_identity");
  const [extraCapture, setExtraCapture] = useState<LibraryCaptureStatus>("unverified");
  const [extraVerification, setExtraVerification] = useState<LibraryVerificationStatus>("unverified");

  async function generateDraft(event: React.FormEvent) {
    event.preventDefault();
    const cleaned = rawInput.trim();
    if (!cleaned) {
      setError("请输入人名、机构名或公开 URL。");
      return;
    }
    setError("");
    setLoadingDraft(true);
    try {
      const next = await createObservatoryDraft({
        input: cleaned,
        kind: inputKind,
        notes: inputNotes.trim(),
      });
      setDraft(next);
      setName(next.suggestedName);
      setKind(next.suggestedKind);
      setDisambiguation(next.disambiguationHint);
      setWhy(next.whyDraft);
      setTopicsText("");
      setResearchThread(next.researchThreadDraft);
      setOpenQuestionsText(next.openQuestionsDraft.join("\n"));
      setChannels(next.candidateChannels);
      setReadingSteps(
        next.readingOrderDraft.map(s => ({
          id: s.id,
          title: s.title,
          url: s.url ?? "",
          why: s.why,
        })),
      );
      setHumanReviewed(false);
    } catch (err) {
      setError(err instanceof RequestError ? err.message : "生成待审建档草案失败，请重试。");
    } finally {
      setLoadingDraft(false);
    }
  }

  function appendReviewedChannel() {
    const cleaned = extraUrl.trim();
    if (!publicSourceUrl(cleaned, null)) {
      setError("请输入合法的 HTTP/HTTPS 渠道 URL（不含账号密码）。");
      return;
    }
    setError("");
    const roleLabel = sourceRoleOptions.find(o => o.value === extraRole)?.label ?? extraRole;
    setChannels(prev => [
      ...prev,
      {
        id: `manual_draft_ch_${prev.length + 1}`,
        kind: extraKind,
        url: cleaned,
        sourceRole: extraRole,
        sourceRoleLabel: roleLabel,
        captureStatus: extraCapture,
        verificationStatus: extraVerification,
        note: "人工审核阶段补充的公开渠道（不自动开启后台轮询）。",
        selected: true,
      },
    ]);
    setExtraUrl("");
  }

  async function commitDraft(event: React.FormEvent) {
    event.preventDefault();
    if (!humanReviewed) {
      setError("请先勾选人工审阅确认，再写入旁路 overlay。");
      return;
    }
    if (!name.trim()) {
      setError("档案名称不能为空。");
      return;
    }
    setError("");
    setCommitting(true);
    try {
      const saved = await commitObservatoryDraft({
        draftId: draft?.draftId ?? null,
        name: name.trim(),
        kind,
        disambiguation: disambiguation.trim() || null,
        why: why.trim() || null,
        topics: topicsText.split(/[,，]/).map(s => s.trim()).filter(Boolean),
        researchThread: researchThread.trim() || null,
        openQuestions: openQuestionsText.split("\n").map(s => s.trim()).filter(Boolean),
        readingOrder: readingSteps
          .filter(s => s.title.trim())
          .map(s => ({
            id: s.id,
            title: s.title.trim(),
            url: s.url.trim() || null,
            why: s.why.trim(),
          })),
        channels: channels.map(ch => ({
          kind: ch.kind,
          url: ch.url,
          sourceRole: ch.sourceRole,
          captureStatus: ch.captureStatus,
          verificationStatus: ch.verificationStatus,
          note: ch.note,
          selected: ch.selected,
        })),
        humanReviewed: true,
      });
      onCommitted(saved);
    } catch (err) {
      setError(err instanceof RequestError ? err.message : "写入旁路 overlay 失败，请检查字段后重试。");
    } finally {
      setCommitting(false);
    }
  }

  return (
    <div className="rs-obs-draft" data-testid="observatory-draft-panel">
      <div className="rs-obs-draft-banner">
        <strong>Observatory 建档草案（Draft → 人工审阅 → 写入 Overlay）</strong>
        <p className="rs-dossier-note">
          离线确定性生成待审草案，不调用外部付费模型、不触碰只读原库，也不静默订阅任何未审渠道。
        </p>
      </div>

      <form className="rs-library-form rs-obs-draft-seed" onSubmit={e => void generateDraft(e)}>
        <label>
          人名、机构名或公开 URL
          <input
            name="draftInput"
            value={rawInput}
            onChange={e => setRawInput(e.target.value)}
            placeholder="例如：Shunyu Yao 或 https://hanlab.mit.edu/songhan"
            required
            disabled={loadingDraft || committing}
          />
        </label>
        <div className="rs-obs-inline-fields">
          <label>
            对象类型
            <select
              name="draftKind"
              value={inputKind}
              onChange={e => setInputKind(e.target.value as "auto" | "person" | "organization")}
              disabled={loadingDraft || committing}
            >
              <option value="auto">自动识别</option>
              <option value="person">Person（人物）</option>
              <option value="organization">Organization（机构 / 团队 / 研讨班）</option>
            </select>
          </label>
          <label>
            初始观察线索（可选）
            <input
              name="draftNotes"
              value={inputNotes}
              onChange={e => setInputNotes(e.target.value)}
              placeholder="为何值得追踪？核心研究问题是什么？"
              disabled={loadingDraft || committing}
            />
          </label>
        </div>
        <div className="rs-library-actions">
          <button type="submit" className="rs-library-action" disabled={loadingDraft || committing}>
            <Sparkles size={15} aria-hidden="true" />
            {loadingDraft ? "正在生成草案…" : draft ? "重新生成草案" : "生成待审建档草案"}
          </button>
          <button type="button" className="rs-library-action" onClick={onCancel} disabled={loadingDraft || committing}>
            <X size={15} aria-hidden="true" />
            取消
          </button>
        </div>
      </form>

      {error && <p className="rs-library-error" role="alert">{error}</p>}

      {draft && (
        <form className="rs-obs-review-form" data-testid="observatory-draft-review" onSubmit={e => void commitDraft(e)}>
          <div className="rs-obs-draft-status-row">
            <span className="rs-status-chip" data-tone="unverified">状态：待人工审阅 (pending_review)</span>
            <span className="rs-library-meta">离线确定性模板 · modelUsed=false · 尚未写入数据库</span>
          </div>

          {draft.identityChecks.length > 0 && (
            <section className="rs-obs-checks" aria-label="身份核验与消歧提示">
              <h4>身份核验与消歧提示</h4>
              <ul>
                {draft.identityChecks.map((chk, idx) => (
                  <li key={`${chk.code}-${idx}`} data-severity={chk.severity}>
                    {chk.severity === "warning" ? <AlertTriangle size={14} aria-hidden="true" /> : <Info size={14} aria-hidden="true" />}
                    <span>{chk.message}</span>
                  </li>
                ))}
              </ul>
              {draft.existingMatches.length > 0 && (
                <div className="rs-obs-existing-matches">
                  <span>直接查看已有档案：</span>
                  {draft.existingMatches.map(match => (
                    <button
                      key={match.profileId}
                      type="button"
                      className="rs-library-link"
                      onClick={() => onOpenExisting(match.profileId)}
                    >
                      {match.name}
                      <ArrowUpRight size={13} aria-hidden="true" />
                    </button>
                  ))}
                </div>
              )}
            </section>
          )}

          <div className="rs-obs-review-grid">
            <label>
              档案名称
              <input value={name} onChange={e => setName(e.target.value)} required disabled={committing} />
            </label>
            <label>
              档案类型
              <select value={kind} onChange={e => setKind(e.target.value as "person" | "organization")} disabled={committing}>
                <option value="person">Person（人物）</option>
                <option value="organization">Organization（机构）</option>
              </select>
            </label>
          </div>

          <label>
            身份边界与消歧说明（如同名区分、Scholar ID 或历史任职边界）
            <input
              value={disambiguation}
              onChange={e => setDisambiguation(e.target.value)}
              placeholder="例如：与同名学者区分，当前主页核查于 2026-12-15"
              disabled={committing}
            />
          </label>

          <label>
            跟踪理由 / 核心摘要
            <input value={why} onChange={e => setWhy(e.target.value)} disabled={committing} />
          </label>

          <div className="rs-obs-review-grid">
            <label>
              主题标签（逗号分隔）
              <input value={topicsText} onChange={e => setTopicsText(e.target.value)} placeholder="quantization, evaluation, systems" disabled={committing} />
            </label>
            <label>
              研究主线草稿
              <input value={researchThread} onChange={e => setResearchThread(e.target.value)} disabled={committing} />
            </label>
          </div>

          <section className="rs-obs-review-block" aria-label="候选渠道审阅">
            <h4>候选渠道与三态核验（默认未勾选，绝不静默订阅）</h4>
            {channels.length > 0 ? (
              <ul className="rs-obs-channel-review-list">
                {channels.map((ch, idx) => (
                  <li key={ch.id} className="rs-obs-channel-review-row">
                    <label className="rs-obs-channel-toggle">
                      <input
                        type="checkbox"
                        checked={ch.selected}
                        onChange={e =>
                          setChannels(prev =>
                            prev.map((item, i) => (i === idx ? { ...item, selected: e.target.checked } : item)),
                          )
                        }
                      />
                      <span>纳入档案</span>
                    </label>
                    <div className="rs-obs-channel-review-meta">
                      <strong>{ch.url}</strong>
                      <div className="rs-channel-axes">
                        <span className="rs-status-chip">{ch.sourceRoleLabel}</span>
                        <span className="rs-status-chip" data-tone={ch.captureStatus}>
                          {captureLabels[ch.captureStatus]}
                        </span>
                        <span className="rs-status-chip" data-tone={ch.verificationStatus}>
                          {verificationLabels[ch.verificationStatus]}
                        </span>
                      </div>
                      {ch.note && <p className="rs-dossier-note">{ch.note}</p>}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="rs-library-empty">当前尚无候选渠道，可在下方补充已核对的公开 URL。</p>
            )}

            <div className="rs-obs-add-channel-bar">
              <input
                type="url"
                value={extraUrl}
                onChange={e => setExtraUrl(e.target.value)}
                placeholder="补充公开渠道 URL（https://...）"
                aria-label="补充公开渠道 URL"
                disabled={committing}
              />
              <select value={extraKind} onChange={e => setExtraKind(e.target.value as LibraryChannelKind)} aria-label="补充渠道类型" disabled={committing}>
                <option value="website">Website</option>
                <option value="blog">Blog</option>
                <option value="rss">RSS / Atom</option>
                <option value="github">GitHub</option>
                <option value="scholar">Scholar</option>
                <option value="x">X</option>
                <option value="other">Other</option>
              </select>
              <select value={extraRole} onChange={e => setExtraRole(e.target.value)} aria-label="来源角色" disabled={committing}>
                {sourceRoleOptions.map(opt => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
              <select value={extraCapture} onChange={e => setExtraCapture(e.target.value as LibraryCaptureStatus)} aria-label="抓取状态" disabled={committing}>
                <option value="unverified">抓取未验证</option>
                <option value="manual_only">仅人工核阅</option>
                <option value="rate_limited">限流 / 拒绝抓取</option>
              </select>
              <select value={extraVerification} onChange={e => setExtraVerification(e.target.value as LibraryVerificationStatus)} aria-label="核验状态" disabled={committing}>
                <option value="unverified">身份未核验</option>
                <option value="verified_identity">身份已核对</option>
                <option value="snapshot_only">仅历史截面</option>
              </select>
              <button type="button" className="rs-library-action" onClick={appendReviewedChannel} disabled={committing}>
                <Plus size={14} aria-hidden="true" />添加候选渠道
              </button>
            </div>
          </section>

          <section className="rs-obs-review-block" aria-label="推荐阅读路径草稿">
            <h4>推荐阅读路径草稿</h4>
            {readingSteps.map((step, idx) => (
              <div key={step.id} className="rs-obs-step-editor">
                <input
                  value={step.title}
                  onChange={e =>
                    setReadingSteps(prev => prev.map((s, i) => (i === idx ? { ...s, title: e.target.value } : s)))
                  }
                  placeholder={`步骤 ${idx + 1} 标题`}
                  aria-label={`阅读步骤 ${idx + 1} 标题`}
                  disabled={committing}
                />
                <input
                  value={step.url}
                  onChange={e =>
                    setReadingSteps(prev => prev.map((s, i) => (i === idx ? { ...s, url: e.target.value } : s)))
                  }
                  placeholder="可选原文 URL (https://...)"
                  aria-label={`阅读步骤 ${idx + 1} 链接`}
                  disabled={committing}
                />
                <input
                  value={step.why}
                  onChange={e =>
                    setReadingSteps(prev => prev.map((s, i) => (i === idx ? { ...s, why: e.target.value } : s)))
                  }
                  placeholder="为什么先读这篇？"
                  aria-label={`阅读步骤 ${idx + 1} 说明`}
                  disabled={committing}
                />
              </div>
            ))}
            <button
              type="button"
              className="rs-library-action"
              disabled={committing}
              onClick={() =>
                setReadingSteps(prev => [
                  ...prev,
                  { id: `draft_step_${prev.length + 1}`, title: "", url: "", why: "" },
                ])
              }
            >
              <Plus size={14} aria-hidden="true" />新增阅读步骤
            </button>
          </section>

          <label>
            开放问题（每行一条）
            <textarea
              rows={3}
              value={openQuestionsText}
              onChange={e => setOpenQuestionsText(e.target.value)}
              disabled={committing}
            />
          </label>

          <label className="rs-obs-human-confirm">
            <input
              type="checkbox"
              checked={humanReviewed}
              onChange={e => setHumanReviewed(e.target.checked)}
              disabled={committing}
            />
            <span>我已人工审阅身份消歧边界与已勾选渠道，确认写入旁路 overlay（不启用后台自动订阅）</span>
          </label>

          <div className="rs-library-actions">
            <button
              type="submit"
              className="rs-library-action rs-obs-commit-btn"
              disabled={!humanReviewed || committing}
              data-testid="observatory-draft-commit"
            >
              <Check size={15} aria-hidden="true" />
              {committing ? "正在写入 Overlay…" : "确认审阅并写入 Overlay"}
            </button>
            <button type="button" className="rs-library-action" onClick={onCancel} disabled={committing}>
              取消
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
