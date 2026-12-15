import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const previewsRoot = path.join(root, "docs/archive/ui-previews-v2");
const outRoot = path.join(root, "artifacts/ui-previews-v2");
const chromePath = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

const styles = ["g", "c", "l"];
const modes = ["light", "dark"];
const pages = ["dashboard", "signals", "runs", "sources", "settings"];

await fs.mkdir(outRoot, { recursive: true });

const browser = await chromium.launch({
  executablePath: chromePath,
  headless: true,
});

const page = await browser.newPage({
  viewport: { width: 1520, height: 980 },
  deviceScaleFactor: 1,
});

const shots = [];

for (const style of styles) {
  for (const mode of modes) {
    for (const pageName of pages) {
      const url = new URL(`file://${path.join(previewsRoot, "index.html")}`);
      url.searchParams.set("style", style);
      url.searchParams.set("mode", mode);
      url.searchParams.set("page", pageName);
      await page.goto(url.href);
      await page.screenshot({
        path: path.join(outRoot, `${style}-${mode}-${pageName}.png`),
        fullPage: true,
      });
      shots.push({
        style,
        mode,
        page: pageName,
        file: `${style}-${mode}-${pageName}.png`,
      });
    }
  }
}

await browser.close();

const gallery = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>UI Preview Gallery v2</title>
  <link rel="stylesheet" href="../../docs/archive/ui-previews-v2/obsidian-fonts.css">
  <style>
    body { margin:0; background:#f3f4f6; color:#111827; font-size:14px; line-height:1.45; }
    .wrap { max-width:1280px; margin:0 auto; padding:24px; }
    .header { display:grid; gap:8px; margin-bottom:18px; }
    .grid { display:grid; grid-template-columns:repeat(2, minmax(0, 1fr)); gap:18px; }
    .card { background:#fff; border:1px solid #d1d5db; padding:12px; }
    .meta { margin:0 0 10px; color:#6b7280; }
    img { width:100%; height:auto; border:1px solid #d1d5db; }
    @media (max-width:920px) { .grid { grid-template-columns:1fr; } }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="header">
      <h1>GetInformation UI Preview Gallery v2</h1>
      <div>Unified shell · 3 styles · 2 modes · 5 pages</div>
    </div>
    <div class="grid">
      ${shots.map((shot) => `<div class="card"><p class="meta">${shot.style.toUpperCase()} / ${shot.mode} / ${shot.page}</p><img src="${shot.file}" alt="${shot.style} ${shot.mode} ${shot.page}"></div>`).join("")}
    </div>
  </div>
</body>
</html>`;

await fs.writeFile(path.join(outRoot, "gallery.html"), gallery, "utf8");
console.log(`Wrote ${shots.length} screenshots to ${outRoot}`);
