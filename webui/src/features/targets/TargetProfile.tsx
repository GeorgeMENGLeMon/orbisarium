import { useEffect, useState } from "react";
import { ArrowLeft, ExternalLink } from "lucide-react";
import { dateLabel, type TargetProfile as Profile, type WorkbenchClient } from "../../api/workbench";

export function TargetProfile({ entityId, client, onReturn, onSelectEvent }: {
  entityId: string;
  client: WorkbenchClient;
  onReturn: () => void;
  onSelectEvent: (id: string) => void;
}) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    setProfile(null);
    setError("");
    client.targetProfile(entityId).then((result) => {
      if (!cancelled) setProfile(result);
    }).catch((reason) => {
      if (!cancelled) setError(String(reason));
    });
    return () => { cancelled = true; };
  }, [client, entityId]);
  return (
    <div className="target-profile" aria-label="目标档案页面">
      <button className="text-button profile-return" onClick={onReturn}><ArrowLeft size={15} /> 返回研究文章</button>
      {error && <p className="status-note">目标档案暂不可用：{error}</p>}
      {!error && !profile && <p className="status-note">正在读取目标档案…</p>}
      {profile && <>
        <header className="profile-header"><span className="avatar">{profile.identity.name.slice(0, 1)}</span><div><h1>{profile.identity.name}</h1><p className="muted">{profile.identity.kind} · {profile.profileStatus === "partial" ? "资料待补全" : "已有档案"}</p></div></header>
        <div className="profile-grid"><div>
          <section className="profile-section"><h2>身份与研究方向</h2>
            {profile.identity.canonicalUrl && <a href={profile.identity.canonicalUrl} target="_blank" rel="noreferrer">身份入口 <ExternalLink size={13} /></a>}
            {profile.whyTracked && <p>{profile.whyTracked}</p>}
            {profile.topics.length ? <p>{profile.topics.join(" · ")}</p> : <p className="muted">研究方向尚未核实。</p>}
          </section>
          <section className="profile-section"><h2>近期动态</h2>
            {profile.activity.length ? <ul className="profile-activity">{profile.activity.map((item) => <li key={item.id}><button onClick={() => onSelectEvent(item.id)}>{item.title}</button><small>{item.publishedAt ? "发布" : "获取"} {dateLabel(item.publishedAt || item.capturedAt)} · {item.sourceLabel}</small></li>)}</ul> : <p className="muted">本地尚无关联事件。</p>}
          </section>
        </div><aside className="profile-side">
          <section><h2>信息源</h2>{profile.channels.length ? profile.channels.map((channel) => <p key={`${channel.type}:${channel.url}`}><a href={channel.url} target="_blank" rel="noreferrer">{channel.type} <ExternalLink size={12} /></a><small>{channel.status}</small></p>) : <p className="muted">暂无已核实渠道。</p>}</section>
          <section><h2>来源缺口</h2>{profile.gaps.length ? <ul>{profile.gaps.map((gap) => <li key={gap}>{gap}</li>)}</ul> : <p className="muted">暂无已记录缺口。</p>}</section>
        </aside></div>
      </>}
    </div>
  );
}
