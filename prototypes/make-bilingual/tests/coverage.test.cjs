const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');
const root = path.resolve(__dirname, '..');
const catalogue = JSON.parse(fs.readFileSync(path.join(root, 'src/i18n/messages.json'), 'utf8'));

test('component interface text and accessible labels use localization', () => {
  const missing = [];
  for (const directory of ['src/components', 'src/local']) {
  const folder = path.join(root, directory);
  for (const file of fs.readdirSync(folder, { recursive: true }).filter(f => f.endsWith('.tsx'))) {
    const source = ts.createSourceFile(file, fs.readFileSync(path.join(folder, file), 'utf8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    function visit(node) {
      if (ts.isJsxText(node) && /[A-Za-z]{2}/.test(node.getText(source))) missing.push({ file, text: node.getText(source).trim() });
      if (ts.isJsxAttribute(node) && ['label', 'title', 'aria-label', 'placeholder'].includes(node.name.getText(source)) && node.initializer && ts.isStringLiteral(node.initializer) && /[A-Za-z]{2}/.test(node.initializer.text)) missing.push({ file, attribute: node.name.getText(source), text: node.initializer.text });
      if (ts.isCallExpression(node) && node.expression.getText(source) === 't' && node.arguments[0] && ts.isStringLiteral(node.arguments[0])) assert.ok(catalogue[node.arguments[0].text], `${file}: missing translation ${node.arguments[0].text}`);
      ts.forEachChild(node, visit);
    }
    visit(source);
  }
  }
  assert.deepEqual(missing, []);
});

test('prototype reuses the canonical packet and contract without a second copy', () => {
  const adapter = fs.readFileSync(path.join(root, 'src/data/readFixtureAdapter.ts'), 'utf8');
  const contract = fs.readFileSync(path.join(root, 'src/contracts/ui-read-model-v0.1.ts'), 'utf8');
  assert.ok(adapter.includes('docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json'));
  assert.ok(contract.includes('docs/contracts/ui-read-model-v0.1'));
  assert.equal(fs.existsSync(path.join(root, 'src/data/fixtures/design-handoff.json')), false);
});

test('fixture-backed presentation metadata has display translations', () => {
  const packet = JSON.parse(fs.readFileSync(path.join(root, '../../docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json'), 'utf8'));
  for (const dataset of Object.values(packet.datasets)) {
    for (const entity of Object.values(dataset.models.entities)) {
      if (entity.workMetadata) {
        assert.ok(catalogue[entity.workMetadata.workType], entity.workMetadata.workType);
        if (entity.workMetadata.publicationDateBasis) assert.ok(catalogue[entity.workMetadata.publicationDateBasis.replace(/_/g, ' ')]);
      }
      for (const channel of entity.sourceChannels) {
        assert.ok(catalogue[channel.type], channel.type);
        assert.ok(catalogue[channel.captureStatus], channel.captureStatus);
      }
      assert.ok(catalogue[entity.identityState], entity.identityState);
    }
    for (const relation of Object.values(dataset.models.relations)) assert.ok(catalogue[relation.verification.basis.replace(/_/g, ' ')]);
  }
});

test('provenance hashes match runtime source and shared canonical resources', () => {
  const origin = JSON.parse(fs.readFileSync(path.join(root, 'origin.json'), 'utf8'));
  const sha = file => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  for (const item of origin.sourceFiles) assert.equal(sha(path.join(root, item.path)), item.derivedSha256, item.path);
  for (const item of origin.sharedCanonicalResources) assert.equal(sha(path.join(root, '../..', item.path)), item.sha256, item.path);
});

test('ignore rules allow only the two reviewed source adapters', () => {
  for (const file of ['groundedStream.ts', 'readFixtureAdapter.ts']) {
    const result = spawnSync('git', ['check-ignore', '--no-index', '-q', `prototypes/make-bilingual/src/data/${file}`], { cwd: path.join(root, '../..') });
    assert.equal(result.status, 1, file);
  }
  const blocked = spawnSync('git', ['check-ignore', '--no-index', '-q', 'prototypes/make-bilingual/src/data/private-capture.json'], { cwd: path.join(root, '../..') });
  assert.equal(blocked.status, 0);
});
