import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const previewsRoot = path.join(root, "docs/archive/ui-previews");
const outRoot = path.join(root, "artifacts/ui-previews");
const chromePath = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

const concepts = [
  { id: "codex-led", pages: ["dashboard", "signals", "runs", "sources", "settings"] },
  { id: "claude-led", pages: ["dashboard", "signals", "runs", "sources", "settings"] },
  { id: "gemini-led", pages: ["dashboard", "signals", "runs", "sources", "settings"] },
];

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

for (const concept of concepts) {
  for (const pageName of concept.pages) {
    const url = new URL(`file://${path.join(previewsRoot, `${concept.id}.html`)}`);
    url.searchParams.set("page", pageName);
    await page.goto(url.href);
    await page.screenshot({
      path: path.join(outRoot, `${concept.id}-${pageName}.png`),
      fullPage: true,
    });
    shots.push({
      concept: concept.id,
      page: pageName,
      file: `${concept.id}-${pageName}.png`,
    });
  }
}

await browser.close();

const gallery = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>UI Preview Gallery</title>
  <style>
    body { margin: 0; font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#f4f1e8; color:#1f2937; }
    .wrap { max-width: 1280px; margin: 0 auto; padding: 24px; }
    .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; }
    .card { background:#fff; border:1px solid #d7d0c2; border-radius:6px; padding:12px; }
    img { width:100%; height:auto; border:1px solid #d7d0c2; border-radius:4px; }
    .meta { margin: 0 0 10px; color:#667085; }
    @media (max-width: 920px) { .grid { grid-template-columns:1fr; } }
  </style>
</head>
<body>
  <div class="wrap">
    <h1>GetInformation UI Preview Gallery</h1>
    <div class="grid">
      ${shots
        .map(
          (shot) => `<div class="card"><p class="meta">${shot.concept} / ${shot.page}</p><img src="${shot.file}" alt="${shot.concept} ${shot.page}"></div>`
        )
        .join("")}
    </div>
  </div>
</body>
</html>`;

await fs.writeFile(path.join(outRoot, "gallery.html"), gallery, "utf8");
console.log(`Wrote ${shots.length} screenshots to ${outRoot}`);
