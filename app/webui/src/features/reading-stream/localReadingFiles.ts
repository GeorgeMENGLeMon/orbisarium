// Selected files remain in the component's memory. This module has no transport.
export type ReadingFile = {name: string; text: string; url?: string};
export const fileAccept = ".txt,.md,.markdown,.csv,.json,.log";
export const fileLimit = 16;
const maxBytes = 256 * 1024;
const plainExtension = /\.(txt|md|markdown|csv|json|log)$/i;

function readText(file: File): Promise<string> {
  return new Promise((resolve,reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(file);
  });
}

export async function readLocalFiles(selection: File[], existing: readonly ReadingFile[]) {
  const files = [...existing];
  let skipped = 0;
  for (const file of selection) {
    const name = file.webkitRelativePath || file.name;
    if (files.some(current => current.name === name)) continue;
    if (!plainExtension.test(file.name) || file.size > maxBytes || files.length >= fileLimit || /(^|\/)\./.test(name)) {
      skipped++;
      continue;
    }
    try {
      const text = (await readText(file)).trim();
      if (!text || text.includes("\0")) skipped++;
      else files.push({name,text});
    } catch { skipped++; }
  }
  return {files,skipped};
}

export function excerptLocalFiles(question: string, files: readonly ReadingFile[]) {
  const parts = Array.from(new Set(question.toLowerCase().match(/[\p{Script=Han}]|[\p{L}\p{N}]{2,}/gu) ?? []));
  return files.map(file => {
    if (file.url && !file.text) return file.url + " · 仅保存链接，尚未提供原文摘录。";
    const paragraphs = file.text.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
    let selected = paragraphs[0] ?? "";
    let best = 0;
    for (const paragraph of paragraphs) {
      const lower = paragraph.toLowerCase();
      const score = parts.reduce((total,part) => total + Number(lower.includes(part)),0);
      if (score > best) {selected = paragraph; best = score;}
    }
    const quote = Array.from(selected).slice(0,320).join("");
    return file.name + (best ? " · 匹配段落" : " · 首段预览") + "\n" + quote + (quote.length < selected.length ? "…" : "");
  }).join("\n\n");
}
