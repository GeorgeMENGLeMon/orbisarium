// Pass a local prepared public capture root. Build and serve only in a temporary HOME.
const { chromium, expect } = require("@playwright/test");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const repo = path.resolve(__dirname, "../..");
const launch = `
import os, shutil, socket, sys
from pathlib import Path
import uvicorn
source, dest_home, bundle = map(Path, sys.argv[1:])
os.environ["HOME"] = str(dest_home)
from scripts.prepare_stream_demo import INDEXES, URLS, ROOT, main
(ROOT/"originals").mkdir(parents=True)
for name in [*INDEXES, *(k+".html" for k in URLS), "openai-cover.webp"]:
    shutil.copyfile(source/"originals"/name, ROOT/"originals"/name)
shutil.copytree(source/"publisher-layouts/resources", ROOT/"publisher-layouts/resources")
if (source/"focused-pngs").is_dir():
    shutil.copytree(source/"focused-pngs", ROOT/"focused-pngs")
sys.argv = ["prepare_stream_demo", "--offline"]
main()
from scripts.serve_reading_stream import build_app
app = build_app(bundle)
sock = socket.socket()
sock.bind(("127.0.0.1", 0))
print("PORT", sock.getsockname()[1], flush=True)
uvicorn.Server(uvicorn.Config(app, log_level="error")).run(sockets=[sock])
`;

async function run() {
  assert.ok(process.argv[2], "Expected a public capture directory with originals and publisher-layouts/resources");
  const source = fs.realpathSync(process.argv[2]);
  const temp = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "focused-capture-")));
  const bundle = path.join(temp, "ui");
  let browser, child, done;
  try {
    const {build} = await import("vite");
    await build({root: path.join(repo, "webui"), logLevel: "error", build: {outDir: bundle,
      rolldownOptions: {input: path.join(repo, "webui/reading-stream.html")}}});
    child = spawn(process.env.PYTHON || "python3", ["-c", launch, source, temp, bundle],
      {cwd: repo, stdio: ["ignore", "pipe", "inherit"]});
    done = once(child, "exit");
    const lines = createInterface({input:child.stdout});
    let port;
    for await (const line of lines) {
      if (line.startsWith("PORT ")) { port = Number(line.slice(5)); break; }
    }
    assert.ok(port > 0, "Temporary Reader did not start");
    const origin = "http://127.0.0.1:" + port;
    const api = origin + "/api/v1/workbench/reading-stream";
    const view = await (await fetch(api)).json();
    browser = await chromium.launch({channel:"chrome"});
    const cases = [
      ["azure-cobalt-", ["s1","s12","s14","s17"]],
      ["from-sovereign-", ["s1","s4","s4","s7"]],
      ["developers.openai.com", ["s1"]],
      ["news.mit.edu", []], ["arxiv.org", []],
    ];
    const pngSlots = {
      "Workspace_Models_-_MIT_News3.png":"s1", "wsm_teaser_2_cropped.png":"s2", "synthetic.png":"s7",
      "newsysfig_crop_drawio_cropped_compressed.png":"s9", "vlm_prompt_fig_new.png":"s14", "filmstrips.png":"s16",
      "traj_5.png":"s26", "vlm_firing.png":"s28", "wksp_pca.png":"s28", "half_task.png":"s42",
    };
    for (const [needle, fixed] of cases) {
      const item = view.items.find(i => i.url?.includes(needle));
      assert.equal(item.focusedMedia?.versionId, item.versionId, item.title);
      const cacheDir = path.join(source, "focused-pngs", item.versionId);
      const captured = fs.existsSync(cacheDir) ? fs.readdirSync(cacheDir, {withFileTypes:true})
        .filter(d => d.isDirectory()).map(d => JSON.parse(fs.readFileSync(path.join(cacheDir, d.name, "receipt.json")))) : [];
      const byName = new Map(captured.map(m => [path.basename(new URL(m.url).pathname), m]));
      const ordered = Object.keys(pngSlots).filter(name => byName.has(name));
      assert.equal(ordered.length, captured.length);
      const expected = [...fixed, ...ordered.map(name => pngSlots[name])];
      for (const width of [1440, 390]) {
        const page = await browser.newPage({viewport:{width, height:900}});
        const external = [], errors = [];
        await page.route("**/*", route => {
          if (new URL(route.request().url()).origin === origin) return route.continue();
          external.push(route.request().url()); return route.abort();
        });
        page.on("pageerror", e => errors.push(e.message));
        await page.goto(origin + "/?" + new URLSearchParams({item:item.id, version:item.versionId, layout:"focused"}));
        const reader = page.getByTestId("stream-reader");
        await expect(reader.locator("h1")).toHaveText(item.title);
        assert.deepEqual(await reader.locator(".rs-body > section").evaluateAll(nodes => nodes.map(n => n.id)),
          item.sections.map(s => s.id));
        const images = reader.locator("img:not(.rs-byline img)");
        await expect(images).toHaveCount(expected.length);
        const decoded = await images.evaluateAll(async nodes => Promise.all(nodes.map(async img => {
          await img.decode();
          const box = img.getBoundingClientRect();
          if (box.width <= 0 || Math.abs(box.height - box.width * img.naturalHeight / img.naturalWidth) > 1) {
            throw new Error("Figure lost its intrinsic aspect ratio: " + img.alt);
          }
          return [img.closest("section").id, img.naturalWidth, img.naturalHeight, img.src];
        })));
        assert.deepEqual(decoded.map(d => d[0]), expected);
        for (const [,w,h,url] of decoded) {
          assert.ok(w > 0 && h > 0 && url.startsWith(api + "/asset/" + item.versionId));
        }
        for (const [i, name] of ordered.entries()) {
          const meta = byName.get(name), [,w,h,url] = decoded[i];
          assert.equal(new URL(url).searchParams.get("media"), meta.sha256);
          assert.deepEqual([w,h], [meta.width,meta.height]);
          const response = await fetch(url);
          assert.equal(response.headers.get("content-type"), "image/png");
          assert.equal(createHash("sha256").update(Buffer.from(await response.arrayBuffer())).digest("hex"), meta.sha256);
        }
        if (needle === "azure-cobalt-") {
          const fig = reader.locator("#s12 figure");
          await expect(fig.locator("figcaption")).toHaveText("Azure Cobalt 200 server board");
          assert.ok((await fig.evaluate(e => e.previousElementSibling.textContent)).includes("agentic compute"));
          assert.ok((await fig.evaluate(e => e.nextElementSibling.textContent)).startsWith("At the center of every"));
          assert.equal(decoded.at(-1)[1], 1024);
          await expect(reader.locator("#s17 .rs-media-variant a")).toHaveAttribute("href", /-1024x576.jpg$/);
        } else if (needle === "from-sovereign-") {
          const figs = reader.locator("#s4 figure");
          assert.ok((await figs.first().evaluate(e => e.nextElementSibling.querySelector("li").textContent.trim())).startsWith("Perceive:"));
          assert.ok((await figs.last().evaluate(e => e.nextElementSibling.textContent)).startsWith("Ecopetrol"));
        } else if (needle === "developers.openai.com") {
          await expect(reader.locator("#s2 .loop-step")).toHaveCount(8);
          await expect(reader.locator("#s2 .return-path")).toHaveCount(2);
          await expect(reader.locator("#s3 .monitoring-item")).toHaveCount(3);
          assert.equal(await reader.locator(".monitoring-loop").evaluate(e => getComputedStyle(e).display), "grid");
          assert.ok((await reader.locator("#s1 figure").evaluate(e => e.previousElementSibling.textContent)).startsWith("Investigate production"));
        } else if (needle === "arxiv.org") {
          await expect(reader.locator(".rs-focused-figure")).toHaveCount(11);
          await expect(reader.locator(".rs-media-reference")).toHaveCount(12 - captured.length);
          await expect(reader.locator("#s40 figcaption")).toContainText("Figure 10:");
        } else {
          await expect(reader.locator("figcaption")).toContainText("Image: Alex Shipps/MIT CSAIL");
        }
        assert.ok(await reader.evaluate(e => e.scrollWidth <= e.clientWidth + 1));
        await expect(reader.locator("iframe,script,object,embed")).toHaveCount(0);
        assert.deepEqual(external, []); assert.deepEqual(errors, []);
        if (width === 1440 && process.argv[3] && expected.length) {
          const output = path.resolve(process.argv[3]);
          fs.mkdirSync(output, {recursive:true});
          const figures = captured.length ? [["#" + expected[0] + " figure", needle === "arxiv.org" ? "wsm-paper" : "mit-article"]] :
            needle === "azure-cobalt-" ? [["#s12 figure", "cobalt-board"]] :
            needle === "from-sovereign-" ? [["#s4 figure", "physical-ai"]] :
            [["#s2 figure", "openai-loop"], ["#s3 figure", "openai-layers"]];
          for (const [selector, name] of figures) {
            const figure = reader.locator(selector).first();
            const height = Math.ceil((await figure.boundingBox()).height);
            // Fit the full figure inside the Reader scrollport, including its fixed bars.
            await page.setViewportSize({width, height:Math.max(900, height + 240)});
            await figure.evaluate(e => e.scrollIntoView({block:"center", behavior:"instant"}));
            await figure.screenshot({path:path.join(output, name + ".png")});
          }
        }
        console.log(width, item.title, decoded.map(([s,w,h]) => s + ":" + w + "x" + h).join(", ") || "local text and captions");
        await page.close();
      }
    }
  } finally {
    if (browser) await browser.close();
    if (child && child.exitCode === null && child.signalCode === null) child.kill();
    if (done) await done;
    fs.rmSync(temp, {recursive:true, force:true});
  }
}
run().catch(err => { console.error(err); process.exitCode = 1; });
