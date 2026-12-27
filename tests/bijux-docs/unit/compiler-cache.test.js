"use strict";
const test = require("node:test"), assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path"), cp = require("node:child_process"), crypto = require("node:crypto");
const root = path.resolve(__dirname, "../../.."), tests = path.join(root, "tests/bijux-docs");
const sha1 = text => crypto.createHash("sha1").update(text).digest("hex").slice(0, 20);

function environment(suite, output, fixture) {
  const program = [
    "import json, sys",
    "from pathlib import Path",
    "from types import ModuleType",
    "source = Path(sys.argv[1])",
    "gate = ModuleType('bijux_compiler_cache_controls')",
    "gate.__file__ = str(source)",
    "exec(compile(source.read_bytes(), str(source), 'exec'), gate.__dict__)",
    "print(json.dumps(gate.environment(sys.argv[2], Path(sys.argv[3]))))",
  ].join("\n");
  const env = JSON.parse(cp.execFileSync(process.env.BIJUX_UI_PYTHON || "python3",
    ["-B", "-c", program, path.join(tests, "execution/browser_gate.py"), suite, output], { encoding: "utf8" }));
  return { ...env, BIJUX_GENERATED_ROOT: fixture, BIJUX_COMPILER_CONTROL_SUITE: suite };
}

function launch(args, env, log) {
  return new Promise((resolve, reject) => {
    const child = cp.spawn(process.execPath, args, { cwd: root, env });
    const chunks = [];
    child.stdout.on("data", bytes => chunks.push(bytes));
    child.stderr.on("data", bytes => chunks.push(bytes));
    child.on("error", reject);
    child.on("close", code => {
      fs.writeFileSync(log, Buffer.concat(chunks));
      if (code !== 0) reject(new Error(`Compiler metadata process exited ${code}: ${log}\n${Buffer.concat(chunks)}`));
      else resolve();
    });
  });
}

test("concurrent helper inventories and real workers retain complete metadata with cold and warm owned caches", { timeout: 120_000 }, async () => {
  const owner = path.join(root, "artifacts/bijux-docs/compiler-cache-controls");
  fs.mkdirSync(owner, { recursive: true });
  const workspace = fs.mkdtempSync(path.join(owner, "metadata-"));
  const fixture = path.join(workspace, "fixture"), source = path.join(workspace, "source");
  fs.mkdirSync(path.join(fixture, "site"), { recursive: true });
  fs.mkdirSync(source);
  const html = "<p>Compiler metadata control; no browser qualification.</p>";
  fs.writeFileSync(path.join(fixture, "site/index.html"), html);
  const configBytes = "site_name: Compiler metadata control\n";
  fs.mkdirSync(path.join(fixture, "inputs/hub"), { recursive: true });
  fs.writeFileSync(path.join(fixture, "inputs/hub/mkdocs.yml"), configBytes);
  const digest = text => crypto.createHash("sha256").update(text).digest("hex");
  const configuration = { bytes: Buffer.byteLength(configBytes), sha256: digest(configBytes) };
  fs.writeFileSync(path.join(fixture, "manifest.json"), JSON.stringify({
    site_files: { "index.html": digest(html) }, source_files: {},
    configurations_sha256: digest(JSON.stringify({ "inputs/hub/mkdocs.yml": configuration })),
    scenarios: [{ route: "/", configuration: { path: "inputs/hub/mkdocs.yml", ...configuration } }],
  }));
  const helper = path.join(source, "helper.js");
  const helperText = [
    `const { test, expect } = require(${JSON.stringify(require.resolve("@playwright/test"))});`,
    'const fs = require("node:fs"), path = require("node:path");',
    'const barrier = process.env.BIJUX_COMPILER_CONTROL_BARRIER;',
    'fs.writeFileSync(path.join(barrier, process.env.BIJUX_COMPILER_CONTROL_OWNER), "collecting");',
    'const deadline = Date.now() + 15000;',
    'while (fs.readdirSync(barrier).length !== 4) { if (Date.now() > deadline) throw new Error("Four compiler collectors did not overlap"); Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 10); }',
    "module.exports = function defineWidths(widths) {",
    "  for (const width of widths) {",
    "    test(`helper width ${width}`, async () => {",
    "      await new Promise(resolve => setTimeout(resolve, 10));",
    "      expect(width).toBeGreaterThan(0);",
    "    });",
    "  }",
    "};",
  ].join("\n");
  fs.writeFileSync(helper, helperText);
  for (const [suite, widths] of [["phone", [320, 390, 767]], ["tablet", [768, 900, 1023]]]) {
    fs.writeFileSync(path.join(source, `${suite}.spec.js`), `require("./helper")(${JSON.stringify(widths)});\n`);
  }
  const reporter = path.join(source, "metadata-reporter.js");
  fs.writeFileSync(reporter, [
    'const fs = require("node:fs"), path = require("node:path");',
    `const { cases, sourceIdentity, fixtureIdentity } = require(${JSON.stringify(path.join(tests, "reporting/identity"))});`,
    "module.exports = class MetadataReporter {",
    "  onBegin(config, suite) { this.suite = suite; this.report = { cases: cases(suite), source_identity: sourceIdentity(), fixture_identity: fixtureIdentity({ generatedRoot: process.env.BIJUX_GENERATED_ROOT }), results: [] }; }",
    "  onTestEnd(test, result) { this.report.results.push({ id: test.id, status: result.status, retry: result.retry }); }",
    '  onEnd(result) { this.report.status = result.status; this.report.final_cases = cases(this.suite); fs.writeFileSync(path.join(process.env.BIJUX_UI_ARTIFACT_ROOT, "metadata.json"), JSON.stringify(this.report)); }',
    "};",
  ].join("\n"));
  const config = path.join(source, "playwright.config.js");
  fs.writeFileSync(config, [
    'const path = require("node:path");',
    `const { configureProjects } = require(${JSON.stringify(path.join(tests, "reporting/projects"))});`,
    'const output = process.env.BIJUX_UI_ARTIFACT_ROOT;',
    'const projects = ["chromium", "firefox", "webkit"].map(engine => ({ name: engine + "-control", use: { browserName: engine }, metadata: { required_case_count: 3 } }));',
    "module.exports = configureProjects({",
    '  testDir: __dirname, testMatch: process.env.BIJUX_COMPILER_CONTROL_SUITE + ".spec.js",',
    '  workers: 1, retries: 0, outputDir: path.join(output, "test-results"), projects,',
    `  reporter: [[${JSON.stringify(path.join(tests, "generated/strict-reporter.js"))}, { generatedRoot: process.env.BIJUX_GENERATED_ROOT, output: path.join(output, "qualification.json"), scope: "compiler_metadata_control" }]],`,
    "});",
  ].join("\n"));
  const inherited = path.join(workspace, "inherited-cache");
  const declarationLine = helperText.split("\n").findIndex(line => line.includes("test(`helper width")) + 1;
  const record = { node: process.version, playwright: require("@playwright/test/package.json").version,
    scope: "Synthetic helper metadata with real Playwright workers; no browser fixtures or historical race reproduction.", rounds: [] };
  const previous = process.env.PWTEST_CACHE_DIR;
  process.env.PWTEST_CACHE_DIR = inherited;
  try {
    for (const state of ["cold", "warm"]) {
      const barrier = path.join(workspace, state);
      fs.mkdirSync(barrier);
      const executions = [];
      for (const suite of ["phone", "tablet"]) {
        for (const operation of ["inventory", "execution"]) {
          const output = path.join(workspace, operation, suite);
          fs.mkdirSync(output, { recursive: true });
          const env = environment(suite, output, fixture);
          assert.equal(env.PWTEST_CACHE_DIR, path.join(output, "playwright-transform-cache"));
          env.BIJUX_COMPILER_CONTROL_BARRIER = barrier;
          env.BIJUX_COMPILER_CONTROL_OWNER = `${operation}-${suite}`;
          const args = operation === "inventory"
            ? [path.join(tests, "reporting/inventory.js"), "--config", config, "--output", path.join(output, "inventory.json")]
            : [require.resolve("@playwright/test/cli"), "test", "--config", config, "--reporter", reporter];
          executions.push(launch(args, env, path.join(output, `${state}.log`)));
        }
      }
      const terminal = await Promise.allSettled(executions);
      assert.ok(terminal.every(result => result.status === "fulfilled"),
        terminal.filter(result => result.status === "rejected").map(result => result.reason.stack).join("\n"));
      assert.deepEqual(fs.readdirSync(barrier).sort(),
        ["execution-phone", "execution-tablet", "inventory-phone", "inventory-tablet"]);
      for (const [suite, widths] of [["phone", [320, 390, 767]], ["tablet", [768, 900, 1023]]]) {
        const inventory = JSON.parse(fs.readFileSync(path.join(workspace, "inventory", suite, "inventory.json")));
        const execution = JSON.parse(fs.readFileSync(path.join(workspace, "execution", suite, "metadata.json")));
        // Derive every expected ID from the pinned Playwright identity format and literal titles,
        // independently of both collected lists and execution observations.
        const expected = ["chromium", "firefox", "webkit"].flatMap(engine => widths.map(width => ({
          id: `${sha1(`${suite}.spec.js`)}-${sha1(`[project=${engine}-control]${suite}.spec.js\x1ehelper width ${width}`)}`,
          project: `${engine}-control`, title: `helper width ${width}`,
          file: path.relative(root, helper), line: declarationLine,
        })));
        assert.deepEqual(inventory.cases, expected);
        assert.deepEqual(execution.cases, expected);
        assert.deepEqual(execution.final_cases, expected);
        assert.deepEqual(execution.source_identity, inventory.source_identity);
        assert.deepEqual(execution.fixture_identity, inventory.fixture_identity);
        assert.equal(execution.status, "passed");
        assert.deepEqual(execution.results.map(result => result.id).sort(), expected.map(item => item.id).sort());
        assert.ok(execution.results.every(result => result.status === "passed" && result.retry === 0));
        for (const operation of ["inventory", "execution"]) {
          const cache = path.join(workspace, operation, suite, "playwright-transform-cache");
          assert.ok(fs.readdirSync(cache, { recursive: true }).some(name => name.endsWith(".map")), `Missing real compiler maps: ${cache}`);
        }
        record.rounds.push({ state, suite, cases: expected.length, passed: execution.results.length, retries: 0 });
      }
      assert.equal(fs.existsSync(inherited), false);
    }
    fs.writeFileSync(path.join(workspace, "results.json"), JSON.stringify(record, null, 2) + "\n");
  } finally {
    if (previous === undefined) delete process.env.PWTEST_CACHE_DIR;
    else process.env.PWTEST_CACHE_DIR = previous;
  }
});
