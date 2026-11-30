// Run Chrome against the isolated localhost API, worker and actual frontend.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { chromium } = require(process.env.CITENZA_PLAYWRIGHT || 'playwright-core');
const web = 'http://127.0.0.1:5180';
const enabled = 'http://127.0.0.1:8196/api/v1';
const disabled = 'http://127.0.0.1:8197/api/v1';
const research = '/research/v1';
const [output, figure] = process.argv.slice(2);
assert(output && figure);

async function api(base, endpoint, status, token, method = 'GET', data) {
  const response = await fetch(base + endpoint, { method, signal: AbortSignal.timeout(25_000),
    headers: { ...(token && { Authorization: 'Bearer ' + token }), ...(data && { 'Content-Type': 'application/json' }) },
    body: data ? JSON.stringify(data) : undefined });
  assert.equal(response.status, status, endpoint.split('?')[0]);
  return response.json();
}

async function post(page, path, click, status = 200) {
  const [response] = await Promise.all([page.waitForResponse(r => r.url() === enabled + path && r.request().method() === 'POST'), click()]);
  assert.equal(response.status(), status, path);
  return response.json();
}

async function main() {
  const report = { checks: [], provider_requests: 0 };
  let off = false;
  let owner, outsider;
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--disable-background-networking'] });
  const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, serviceWorkers: 'block' });
  await context.route('**/*', async route => {
    const url = route.request().url();
    if (url.startsWith(enabled) && off) {
      const response = await route.fetch({ url: disabled + url.slice(enabled.length) });
      return route.fulfill({ response });
    }
    return [web, new URL(enabled).origin].includes(new URL(url).origin) ? route.continue() : route.abort();
  });
  const page = await context.newPage();
  const button = name => page.getByRole('button', { name, exact: true });
  const errors = [];
  page.on('pageerror', error => errors.push(error.name));
  try {
    assert.deepEqual(await api(disabled, research + '/status', 200), { enabled: true });
    assert.deepEqual(await api(enabled, research + '/status', 200), { enabled: true, experimental: true });
    await page.goto(web);
    owner = await post(page, '/guest/session', () => button('Continue as Guest').click(), 201);
    outsider = await api(enabled, '/guest/session', 201, undefined, 'POST');
    assert.deepEqual(await api(enabled, '/guest/collections', 200, owner.token), []);
    await button('Collections & Documents').click();
    await page.getByLabel('Display Name').fill('Synthetic research collection');
    const collection = await post(page, '/guest/collections', () => button('Create Temporary Collection').click(), 201);
    const text = 'Cobalt Relay depends on Birch Module.\n\nBirch Module uses Evening Clock.\n\nThe archive retention is 31 days.';
    await page.locator('input[type=file]').setInputFiles([
      { name: 'Relay manual.txt', mimeType: 'text/plain', buffer: Buffer.from(text) },
      { name: 'Sensor schematic.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(figure) },
    ]);
    const started = Date.now();
    await button('Upload 2 documents').click();
    for (const title of ['Relay manual', 'Sensor schematic']) {
      await page.locator('.document-row').filter({ hasText: title }).getByText('Ready', { exact: true }).waitFor({ timeout: 120000 });
    }
    report.upload_to_ready_ms = Date.now() - started;
    report.checks.push('empty guest workspace and physical upload to indexed');
    const catalog = await api(enabled, research + '/sources?collection_id=' + collection.id, 200, owner.token);
    const sources = catalog.sources.map(({ document_id, version_id }) => ({ document_id, version_id }));
    const request = { mode: 'experimental', collection_id: collection.id, sources, objective: 'Show Figure 3' };
    await api(disabled, research, 404, owner.token, 'POST', request);
    await api(enabled, research, 404, outsider.token, 'POST', request);
    await api(enabled, research + '/validate', 404, outsider.token, 'POST', { collection_id: collection.id, sources });
    report.checks.push('API feature guard and cross-guest evidence isolation');

    await button('AI Research').click();
    await button('Advanced research').click();
    const mode = page.getByLabel('Research mode');
    const objective = page.getByLabel('Research objective');
    await mode.selectOption('experimental');
    for (const name of ['Relay manual', 'Sensor schematic']) await page.getByRole('checkbox', { name: new RegExp(name) }).check();
    const run = question => objective.fill(question).then(() => post(page, research, () => button('Run research').click()));
    const graph = await run('What dependencies connect Cobalt Relay to other components?');
    assert(graph.evidence.some(item => item.excerpt.startsWith('Birch Module uses Evening Clock') && item.method === 'graph'));
    assert(graph.findings.every(item => item.status === 'source_excerpt'));
    report.checks.push('two-hop source discovery with original version links');
    const visual = await run('Show Figure 3');
    const original = visual.evidence.find(item => item.figure_region?.bbox?.length === 4);
    assert(original && original.locator.method === 'caption');
    await button('Citation ' + (visual.evidence.indexOf(original) + 1)).click();
    const opener = button('Preview figure region');
    await opener.click();
    const dialog = page.getByRole('dialog', { name: /Sensor schematic/ });
    await dialog.getByTestId('pdf-evidence-highlight').waitFor();
    await dialog.getByText('Highlighted image region from the indexed figure.').waitFor();
    await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'hidden' });
    assert(await opener.evaluate(element => document.activeElement === element));
    report.checks.push('checksum-verified PDF preview with distinct figure region and keyboard focus return');

    const arithmetic = await run('Evaluate: x² + 2; x=3');
    assert.equal(arithmetic.findings[0].value, '11');
    assert.deepEqual(arithmetic.evidence, []);
    await page.getByText('System calculation', { exact: true }).waitFor();
    const refused = await run('Equivalence: x / x = 1');
    assert.equal(refused.status, 'insufficient');
    report.checks.push('exact arithmetic with clear attribution and conservative domain rejection');
    if (process.env.CITENZA_AXE) {
      await page.addScriptTag({ path: process.env.CITENZA_AXE });
      const scan = await page.evaluate(() => window.axe.run({ runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'] } }));
      report.axe = { passes: scan.passes.length, violations: scan.violations.map(rule => rule.id) };
      assert.deepEqual(report.axe.violations, []);
    }
    await page.setViewportSize({ width: 390, height: 850 });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.setViewportSize({ width: 1440, height: 960 });
    off = true;
    await page.reload();
    await button('AI Research').click();
    await page.waitForFunction(() => document.querySelector('#collection-select')?.selectedOptions[0]?.textContent === 'Synthetic research collection');
    await page.getByLabel('Research question').fill('How long is archive retention?');
    const stable = await post(page, '/query', () => page.locator('#main-content .composer form').locator('button[type=submit]:enabled').click());
    assert(stable.verified_excerpts.some(item => item.excerpt_text.includes('31 days')));
    await button('Advanced research').click();
    await mode.waitFor();
    assert.equal(await mode.locator('option[value=experimental]').count(), 0);
    report.checks.push('ordinary lexical workflow and supported Advanced Research with experiments off');
    await api(enabled, '/guest/session/terminate', 200, owner.token, 'POST');
    await api(enabled, research, 401, owner.token, 'POST', request);
    owner = undefined;
    report.checks.push('guest erasure revokes experimental sources');
    assert.deepEqual(errors, []);
    report.passed = true;
  } finally {
    for (const session of [owner, outsider]) if (session) await api(enabled, '/guest/session/terminate', 200, session.token, 'POST');
    await browser.close();
    fs.writeFileSync(output, JSON.stringify(report, null, 2), { flag: 'wx' });
  }
}

main().catch(error => { console.error(error.stack); process.exitCode = 1; });
