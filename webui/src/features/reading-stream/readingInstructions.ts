/** Response preferences change presentation, never tool permissions or source scope. */
export const readingProfiles = [
  {id: "brief", label: "速览", instruction: "先说材料谈什么，再给一处原文依据；没有正文时不从标题推测结论。"},
  {id: "explain", label: "直觉 → 机制", instruction: "先用原文的最小实例或恰当类比建立直觉；再给准确的技术定义、机制和关键细节。说明类比的边界，不为简单牺牲准确性。只整理摘录时，分开例子和正文；不把摘录说成自己的讲解。"},
  {id: "evidence", label: "看依据", instruction: "分开写检索命中的理由、原文能支持什么、还不能确定什么。多篇转述同一出处不算独立验证。"},
] as const;

export type ReadingProfileId = (typeof readingProfiles)[number]["id"];
type ReadingHit = {title: string; publisher: string; excerpt: string; reason: string; example?: {quote: string} | null};

export function describeReadingHit(profile: ReadingProfileId, hit: ReadingHit): string {
  const passage = hit.excerpt.trim();
  if (profile === "explain" && hit.example) {
    const example = `先看原文里的例子\n${hit.example.quote}`;
    return passage && !hit.example.quote.includes(passage) && !passage.includes(hit.example.quote)
      ? example + "\n\n再看作者怎么说\n" + passage : example;
  }
  if (!passage) return `${hit.publisher} · ${hit.title}\n这个版本没有可展示的摘录，不能只凭标题说明文章内容。`;
  switch (profile) {
    case "brief":
      return `${hit.publisher} · 原文片段\n${passage}`;
    case "explain":
      return `没有定位到明确标作例子的段落。可以从这段正文读起：\n${passage}`;
    case "evidence":
      return `命中依据：${hit.reason}\n\n${hit.publisher} 的这个版本写道：\n${passage}\n\n这是一份材料里的表述，不是独立核验结果。`;
  }
}
