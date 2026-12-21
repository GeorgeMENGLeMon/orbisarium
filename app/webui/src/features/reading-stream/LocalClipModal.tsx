import { useState } from "react";
import { ArrowUpRight, ClipboardPaste, Lock, Sparkles, X } from "lucide-react";
import { RequestError } from "../../api/workbench";
import { publicSourceUrl } from "../reader/sourceMarkupPolicy";
import { ingestLocalClip, type ClipIngestReceipt } from "./collectorV2Client";

export default function LocalClipModal({
  onClose,
  onClipped,
  onDraftPublicUrl,
  onOpenEntity,
}: {
  onClose: () => void;
  onClipped?: (receipt: ClipIngestReceipt) => void;
  onDraftPublicUrl?: (url: string) => void;
  onOpenEntity?: (entityId: string) => void;
}) {
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [platform, setPlatform] = useState<"zhihu" | "x" | "wechat" | "web" | "other">("zhihu");
  const [author, setAuthor] = useState("");
  const [tagsText, setTagsText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState<ClipIngestReceipt | null>(null);

  async function submitClip(event: React.FormEvent) {
    event.preventDefault();
    const cleanedUrl = url.trim();
    if (!publicSourceUrl(cleanedUrl, null)) {
      setError("请输入合法的 HTTP/HTTPS 原文链接（不含账号密码）。");
      return;
    }
    if (!title.trim() || !body.trim()) {
      setError("标题与剪藏正文不能为空。");
      return;
    }
    setError("");
    setBusy(true);
    try {
      const res = await ingestLocalClip({
        url: cleanedUrl,
        title: title.trim(),
        body: body.trim(),
        platform,
        author: author.trim() || null,
        tags: tagsText.split(/[,，]/).map(s => s.trim()).filter(Boolean),
      });
      setReceipt(res);
      onClipped?.(res);
    } catch (err) {
      setError(err instanceof RequestError ? err.message : "本地剪藏入库失败，请检查输入后重试。");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="rs-v2-clip-panel"
      aria-label="本地私有剪藏"
      data-testid="local-clip-panel"
    >
      <header className="rs-v2-clip-head">
        <div>
          <h3>
            <ClipboardPaste size={16} aria-hidden="true" />
            本地私有剪藏（`/api/ingest/clip`）
          </h3>
          <p className="rs-v2-privacy-notice" data-testid="clip-privacy-notice">
            <Lock size={13} aria-hidden="true" />
            强制 <code>privacy_scope=private</code>：仅写入本机旁路库，外部付费模型硬拦截 HTTP 403；不绕反爬、不保存登录凭据。
          </p>
        </div>
        <button type="button" className="rs-library-action" onClick={onClose} aria-label="关闭本地剪藏">
          <X size={15} aria-hidden="true" />
          关闭
        </button>
      </header>

      <form className="rs-library-form rs-v2-clip-form" onSubmit={e => void submitClip(e)}>
        <div className="rs-obs-review-grid">
          <label>
            原文 URL
            <input
              type="url"
              value={url}
              onChange={e => setUrl(e.target.value)}
              placeholder="https://zhuanlan.zhihu.com/p/... 或 https://x.com/..."
              required
              disabled={busy}
            />
          </label>
          <label>
            来源平台
            <select
              value={platform}
              onChange={e => setPlatform(e.target.value as "zhihu" | "x" | "wechat" | "web" | "other")}
              disabled={busy}
            >
              <option value="zhihu">知乎（Zhihu）</option>
              <option value="x">X / Twitter</option>
              <option value="wechat">微信公众号</option>
              <option value="web">其他网页</option>
              <option value="other">个人摘记</option>
            </select>
          </label>
        </div>

        <div className="rs-obs-review-grid">
          <label>
            标题
            <input
              value={title}
              onChange={e => setTitle(e.target.value)}
              placeholder="剪藏标题或核心论点"
              required
              disabled={busy}
            />
          </label>
          <label>
            作者（可选）
            <input
              value={author}
              onChange={e => setAuthor(e.target.value)}
              placeholder="原贴作者或账号名"
              disabled={busy}
            />
          </label>
        </div>

        <label>
          剪藏正文 / 选段（自动提取公开外链与实体提及作为本地线索）
          <textarea
            rows={5}
            value={body}
            onChange={e => setBody(e.target.value)}
            placeholder="粘贴需要保存的文字、论文链接（如 arXiv / GitHub）或人物讨论..."
            required
            disabled={busy}
          />
        </label>

        <label>
          标签（逗号分隔，可选）
          <input
            value={tagsText}
            onChange={e => setTagsText(e.target.value)}
            placeholder="world-model, quantization, counterexample"
            disabled={busy}
          />
        </label>

        {error && <p className="rs-library-error" role="alert">{error}</p>}

        <div className="rs-library-actions">
          <button
            type="submit"
            className="rs-library-action rs-obs-commit-btn"
            disabled={busy}
            data-testid="clip-submit-btn"
          >
            <Lock size={14} aria-hidden="true" />
            {busy ? "正在本地落盘…" : "保存到本地私有库"}
          </button>
          <button type="button" className="rs-library-action" onClick={onClose} disabled={busy}>
            取消
          </button>
        </div>
      </form>

      {receipt && (
        <div className="rs-v2-clip-receipt" data-testid="clip-receipt" role="status">
          <div className="rs-dossier-item-head">
            <strong>
              已写入本地私有库（v{receipt.versionNum} · {receipt.dedupStatus}）
            </strong>
            <span className="rs-status-chip" data-tone="rate_limited">
              仅本地 private · 外部模型禁用
            </span>
          </div>
          {receipt.diffSummary && <p className="rs-dossier-note">换版差异：{receipt.diffSummary}</p>}

          {receipt.extractedPublicLinks.length > 0 && (
            <div className="rs-v2-clip-subblock">
              <h4>提取出的公开外链线索（{receipt.extractedPublicLinks.length}）</h4>
              <ul className="rs-dossier-list" aria-label="提取出的公开外链线索">
                {receipt.extractedPublicLinks.map(link => (
                  <li key={link.url} className="rs-v2-clip-link-row">
                    <div>
                      <a
                        className="rs-library-link"
                        href={publicSourceUrl(link.url, null) ?? undefined}
                        target="_blank"
                        rel="noreferrer"
                      >
                        {link.url}
                        <ArrowUpRight size={13} aria-hidden="true" />
                      </a>
                      <span className="rs-status-chip">{link.kind}</span>
                      {link.alreadyInLibrary && <span className="rs-status-chip" data-tone="rss_verified">库中已有</span>}
                    </div>
                    {onDraftPublicUrl && (
                      <button
                        type="button"
                        className="rs-library-action"
                        onClick={() => onDraftPublicUrl(link.url)}
                      >
                        <Sparkles size={13} aria-hidden="true" />
                        转入 Observatory 建档
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {receipt.mentionedEntities.length > 0 && (
            <div className="rs-v2-clip-subblock">
              <h4>提及的已知研究对象（{receipt.mentionedEntities.length}）</h4>
              <div className="rs-v2-chip-row">
                {receipt.mentionedEntities.map(ent => (
                  <button
                    key={ent.entityId}
                    type="button"
                    className="rs-library-link"
                    onClick={() => onOpenEntity?.(ent.entityId)}
                  >
                    {ent.name}
                    <ArrowUpRight size={13} aria-hidden="true" />
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
