import { fileURLToPath } from "node:url";
import { resolve } from "node:path";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import react from "../../prototypes/make-bilingual/node_modules/@vitejs/plugin-react/dist/index.js";

const here = fileURLToPath(new URL(".", import.meta.url));
const repo = resolve(here, "../..");
const dependencies = resolve(repo, "prototypes/make-bilingual/node_modules");
const packages = ["react", "react-dom", "lucide-react", "react-markdown", "remark-gfm"];
const entry = JSON.stringify(resolve(here, "entry-context.tsx"));
const sourcePaths = ["main.tsx", "ReaderBody.tsx", "styles.css", "graph.tsx", "layout.mjs",
  "entry-context.tsx", "vite.config.mjs", "../../webui/src/styles/reader-preview-tokens.css"];
const sourceFiles = sourcePaths.map(path => ({
  path, sha256: createHash("sha256").update(readFileSync(resolve(here, path))).digest("hex"),
}));
const buildId = "theme-" + createHash("sha256").update(JSON.stringify(sourceFiles)).digest("hex").slice(0, 12);
function replaceOne(source, before, after) {
  if (source.split(before).length !== 2) throw new Error("Preview adapter needs review: " + before);
  return source.replace(before, after);
}
export default {
  root: here,
  plugins: [{
    name: "preview-build-identity",
    transformIndexHtml() {
      return [{ tag: "meta", attrs: { name: "orbisarium-preview-build", content: buildId }, injectTo: "head" }];
    },
    generateBundle() {
      this.emitFile({ type: "asset", fileName: "build-info.json",
        source: JSON.stringify({ buildId, sourceFiles }, null, 2) });
    },
  }, {
    name: "isolated-graph-slots",
    enforce: "pre",
    transform(source, id) {
      if (id === resolve(repo, "webui/src/api/research.ts")) {
        let code = replaceOne(source, 'dataset: ResearchClient["dataset"] = "grounded",', 'dataset: ResearchClient["dataset"] = "grounded", prefix = "",');
        return replaceOne(code, 'const base = `/api/v1/research/${dataset}`;', 'const base = `${prefix}/api/v1/research/${dataset}`;');
      }
      if (id === resolve(repo, "webui/src/features/library/ResearchLibraryWorkspace.tsx")) {
        let code = source;
        for (const name of ["RelationInspector", "ResearchEvidence", "ResearchSource", "Snapshot"]) {
          code = replaceOne(code, "function " + name + "(", "export function " + name + "(");
        }
        code = replaceOne(code, '<h1 tabIndex={-1}>{s.displayName}</h1>', '<h1 tabIndex={-1}>{s.displayName}</h1><EntityGraphEntry snapshot={s} client={client} />');
        code = replaceOne(code, '<Link url={source.url}>Open original source</Link>', '<Link url={versionedUrl(source.url, source.versionLabel)}>Open original source</Link>');
        code = replaceOne(code,
          '<Fact fact={data.assertion} client={client} onEvidence={onEvidence} />',
          '<details className="kg-claim"><summary>Claim history and provenance</summary><Fact fact={data.assertion} client={client} onEvidence={onEvidence} /></details>' +
          '{data.assertion.evidenceIds.map(id => <button className="text-button" key={id} onClick={() => onEvidence(id)}>Inspect evidence</button>)}');
        code = replaceOne(code, '<p className="muted">{data.relation.verification.rationale}</p>', '{data.relation.verification.rationale !== data.relation.explanation && <p className="muted">{data.relation.verification.rationale}</p>}');
        code = replaceOne(code, '<summary>Claim history and provenance</summary>', '<summary>Claim history and provenance</summary><p className="muted">Named proposer not recorded.</p>');
        code = replaceOne(code, '<p className="hash">{evidence.id}</p>', '');
        code = replaceOne(code, '<h3>Evidence use</h3>', '<details className="kg-claim"><summary>Evidence use and record</summary><p className="hash">{evidence.id}</p>');
        code = replaceOne(code, ')}\n          <h3>Limits</h3>', ')}\n          </details><h3>Limits</h3>');
        return 'import { EntityGraphEntry, versionedUrl } from ' + entry + ';\n' + code;
      }
    },
  }, react()],
  resolve: { alias: packages.map(name => ({
    find: new RegExp("^" + name + "(?=/|$)"), replacement: resolve(dependencies, name),
  })) },
  build: { outDir: "dist" },
};
