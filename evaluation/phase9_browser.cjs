// Exercises the built application, local Postgres and the real ingestion worker with synthetic data.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.CITENZA_PLAYWRIGHT || 'playwright-core');

const baseline = 'http://127.0.0.1:5177';
const phase10 = process.env.CITENZA_BROWSER_PROFILE === 'phase10';
const web = `http://127.0.0.1:${phase10 ? 5179 : 5178}`;
const api = `http://127.0.0.1:${phase10 ? 8195 : 8194}/api/v1`;
const [output, pdf] = process.argv.slice(2);
assert(output && pdf && process.env.CITENZA_AXE);
const report = { checks: [], widths: [], axe: {}, baseline: {}, candidate: {} };
const retention = 'For Nordic subscribers, archive retention is 45 days.';
const save = async (page, name) => {
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
  await page.screenshot({ path: path.join(output, name + '.png'), fullPage: name !== 'candidate-pdf-highlight', animations: 'disabled' });
};
const button = (page, name) => page.getByRole('button', { name, exact: true });
const check = name => report.checks.push(name);
const mobile = [320, 360, 390, 768];
const widths = [...mobile, 1024, 1280, 1440, 1920];

async function response(page, endpoint, action, status = 200) {
  const [result] = await Promise.all([page.waitForResponse(r => r.url() === api + endpoint && r.request().method() === 'POST'), action()]);
  assert.equal(result.status(), status, endpoint);
  return result;
}

async function axe(page, name) {
  if (!await page.evaluate(() => !!window.axe)) await page.addScriptTag({ path: process.env.CITENZA_AXE });
  const audit = await page.evaluate(() => window.axe.run({ runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'] } }));
  report.axe[name] = { passes: audit.passes.length, violations: audit.violations.map(item => ({ id: item.id, nodes: item.nodes.map(node => node.target) })) };
}

async function fit(page) {
  const sizing = await page.evaluate(() => [innerWidth, document.documentElement.scrollWidth]);
  assert(sizing[1] <= sizing[0] + 1, `Horizontal overflow at ${sizing.join(' / ')}`);
}

async function layout(page, name) {
  for (const width of widths) {
    await page.setViewportSize({ width, height: 960 });
    await fit(page);
  }
  await page.setViewportSize({ width: 1440, height: 960 });
  (report.responsiveViews ??= []).push(name);
}

async function terminate(token) {
  return fetch(api + '/guest/session/terminate', { method: 'POST', headers: { Authorization: 'Bearer ' + token } });
}

async function run(browser, origin, capture, exercise) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 960 }, serviceWorkers: 'block', colorScheme: 'light' });
  await context.route('**/*', route => [origin, new URL(api).origin].includes(new URL(route.request().url()).origin) ? route.continue() : route.abort());
  const page = await context.newPage();
  const cdp = await context.newCDPSession(page);
  const requestCounts = {};
  page.on('request', request => {
    if (!request.url().startsWith(api + '/')) return;
    const endpoint = request.method() + ' ' + new URL(request.url()).pathname.replace(/^\/api\/v1/, '');
    requestCounts[endpoint] = (requestCounts[endpoint] || 0) + 1;
  });
  let guest;
  try {
    const started = Date.now();
    await page.goto(origin, { waitUntil: 'networkidle' });
    capture.firstIdleMs = Date.now() - started;
    capture.assets = await page.evaluate(() => performance.getEntriesByType('resource').filter(r => r.name.includes('/assets/')).map(r => r.name.split('/').pop()));
    capture.landingHeapBytes = (await cdp.send('Runtime.getHeapUsage')).usedSize;
    await save(page, exercise ? 'candidate-landing' : 'baseline-landing');
    if (exercise) {
      await page.keyboard.press('Tab');
      assert.equal(await page.evaluate(() => document.activeElement.textContent), 'Skip to content');
      await page.keyboard.press('Enter');
      assert.equal(await page.evaluate(() => document.activeElement.id), 'main-content');
      check('keyboard skip link');
      await layout(page, 'landing');
      await axe(page, 'landing');
      await button(page, 'Sign In').click();
      await page.getByRole('dialog').waitFor();
      await layout(page, 'sign-in dialog');
      await axe(page, 'sign in');
      await page.keyboard.press('Escape');
      assert.equal(await page.evaluate(() => document.activeElement.textContent), 'Sign In');
      check('sign-in keyboard focus return');
    }
    guest = await (await response(page, '/guest/session', () => button(page, 'Continue as Guest').click(), 201)).json();
    const catalog = await fetch(api + '/guest/collections', { headers: { Authorization: 'Bearer ' + guest.token } });
    assert.deepEqual(await catalog.json(), []);
    await button(page, 'Collections & Documents').click();
    await page.getByLabel('Display Name').fill('Synthetic research library');
    const collection = await (await response(page, '/guest/collections', () => button(page, 'Create Temporary Collection').click(), 201)).json();
    if (!exercise) {
      await button(page, 'AI Research').click();
      await button(page, 'Advanced research').click();
      await page.getByLabel('Research mode').waitFor();
      await save(page, 'baseline-research');
      return;
    }
    assert.equal((await (await fetch(api + '/guest/collections', { headers: { Authorization: 'Bearer ' + guest.token } })).json()).length, 1);
    check('isolated guest collection');
    await page.locator('input[type=file]').setInputFiles([
      { name: 'Archive retention.txt', mimeType: 'text/plain', buffer: Buffer.from(retention + '\n\nSubmission deadline is 2027-02-17.') },
      { name: 'Optical equations.pdf', mimeType: 'application/pdf', buffer: fs.readFileSync(pdf) },
    ]);
    const upload = Date.now();
    await button(page, 'Upload 2 documents').click();
    for (const title of ['Archive retention', 'Optical equations']) {
      await page.locator('.document-row').filter({ hasText: title }).getByText('Ready', { exact: true }).waitFor({ timeout: 120000 });
    }
    capture.uploadToBothReadyMs = Date.now() - upload;
    assert.equal(await page.locator('.upload-list strong').filter({ hasText: /^Ready$/ }).count(), 2);
    await layout(page, 'document library');
    await axe(page, 'document library');
    await save(page, 'candidate-library');
    check('two-file upload to indexed');
    await button(page, 'AI Research').click();
    const question = page.getByLabel('Research question');
    await question.fill('How long is archive retention for Nordic subscribers?');
    const initial = await (await response(page, '/query', () => button(page, 'Ask question').click())).json();
    assert(initial.verified_excerpts.some(item => item.excerpt_text.includes(retention)));
    await button(page, 'Ask a follow-up').click();
    await question.fill('Explain this further.');
    const followUp = await response(page, '/query', () => button(page, 'Ask question').click());
    assert.match(followUp.request().postDataJSON().query, /Earlier question: How long is archive retention/);
    const sourceIds = [...new Set(initial.verified_excerpts.map(item => item.document_id))];
    assert.equal(followUp.request().postDataJSON().document_id, sourceIds.length === 1 ? sourceIds[0] : undefined);
    check('Quick Ask and bounded follow-up');
    await button(page, 'Advanced research').click();
    const mode = page.getByLabel('Research mode');
    const objective = page.getByLabel('Research objective');
    const runResearch = () => response(page, '/research/v1', () => button(page, 'Run research').click());
    await mode.selectOption('comparison');
    await page.getByLabel('Comparison dimensions').fill('Archive retention');
    for (const title of ['Archive retention', 'Optical equations']) await page.getByRole('checkbox', { name: new RegExp(title) }).check();
    const comparison = await (await runResearch()).json();
    assert(comparison.findings.some(item => item.evidence_ids.length));
    assert(comparison.findings.some(item => !item.evidence_ids.length));
    const comparisonCitation = page.getByRole('region', { name: 'Document comparison' }).getByRole('button', { name: /^Citation / }).first();
    await comparisonCitation.click();
    await page.getByText('Extracted TXT preview').waitFor();
    await layout(page, 'comparison and extracted citation');
    for (const [name, ext] of [['Markdown', 'md'], ['Plain text', 'txt'], ['CSV', 'csv']]) {
      const [file] = await Promise.all([page.waitForEvent('download'), button(page, name).click()]);
      assert(file.suggestedFilename().endsWith('.' + ext));
      assert.match(fs.readFileSync(await file.path(), 'utf8'), /Archive retention/i);
    }
    await page.evaluate(() => { window.print = () => { window.citenzaPrintText = document.querySelector('.research-print').textContent; }; });
    await button(page, 'Print / Save as PDF').click();
    await page.waitForFunction(() => window.citenzaPrintText?.includes('Archive retention'));
    const printFile = await page.pdf({ format: 'A4', printBackground: false });
    assert.equal(printFile.subarray(0, 5).toString(), '%PDF-');
    capture.printBytes = printFile.length;
    await page.evaluate(() => window.dispatchEvent(new Event('afterprint')));
    await axe(page, 'advanced comparison');
    await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' });
    await page.waitForFunction(() => document.documentElement.dataset.theme === 'dark');
    await save(page, 'candidate-research-dark');
    await axe(page, 'dark comparison');
    check('comparison, TXT excerpt, Markdown, text, CSV and authorized print payload');
    await button(page, 'Close citation').click();
    assert(await comparisonCitation.evaluate(element => document.activeElement === element));
    await mode.selectOption('claim_verification');
    await page.getByLabel('Claim to verify').fill(retention);
    await page.getByRole('checkbox', { name: /Archive retention/ }).check();
    assert.equal((await (await runResearch()).json()).claim_outcome, 'supported');
    check('claim verification with an indexed source');
    await page.route(api + '/research/v1', route => route.fulfill({ status: 503, json: { detail: 'Synthetic availability failure.' } }));
    await response(page, '/research/v1', () => button(page, 'Run research').click(), 503);
    await page.getByRole('alert').filter({ hasText: /synthetic availability failure/i }).waitFor();
    await page.unroute(api + '/research/v1');
    let held;
    await page.route(api + '/research/v1', route => { held = route; });
    const startedRequest = page.waitForRequest(api + '/research/v1');
    await button(page, 'Run research').click();
    await startedRequest;
    await button(page, 'Cancel').click();
    await page.getByText('Examining selected document versions…').waitFor({ state: 'hidden' });
    await held?.abort().catch(() => {});
    await page.unroute(api + '/research/v1');
    assert.equal((await (await runResearch()).json()).claim_outcome, 'supported');
    check('failed and canceled research requests recover');
    await mode.selectOption('question');
    await objective.fill('What is Equation 2?');
    await page.getByRole('checkbox', { name: /Optical equations/ }).check();
    const research = await (await runResearch()).json();
    const index = research.evidence.findIndex(item => item.locator.bbox?.length === 4);
    assert(index >= 0 && research.sources[0].sha256?.length === 64);
    await button(page, 'Citation ' + (index + 1)).first().click();
    await button(page, 'Preview cited page').click();
    const preview = page.getByRole('dialog', { name: /Optical equations/ });
    await preview.getByTestId('pdf-evidence-highlight').waitFor();
    await layout(page, 'PDF preview');
    assert(await preview.getByRole('img', { name: /Original PDF page/ }).evaluate(canvas => canvas.width > 200));
    await preview.getByLabel('Zoom').selectOption('1.25');
    await preview.getByTestId('pdf-evidence-highlight').waitFor();
    await save(page, 'candidate-pdf-highlight');
    await axe(page, 'PDF preview');
    capture.previewHeapBytes = (await cdp.send('Runtime.getHeapUsage')).usedSize;
    await page.keyboard.press('Escape');
    await preview.waitFor({ state: 'hidden' });
    check('version-checked PDF rendering and index-coordinate highlight');
    for (const width of widths) {
      await page.setViewportSize({ width, height: 940 });
      await fit(page);
      report.widths.push(width);
      if (width === 390) {
        await save(page, 'candidate-mobile');
        await button(page, 'Open navigation').click();
        await page.getByRole('dialog').waitFor();
        await page.keyboard.press('Escape');
        assert.equal(await page.evaluate(() => document.activeElement.getAttribute('aria-label')), 'Open navigation');
      }
    }
    check('eight widths and mobile keyboard focus return');
    await button(page, 'Research History').click();
    await page.getByText('How long is archive retention for Nordic subscribers?', { exact: true }).first().waitFor();
    await layout(page, 'research history');
    await page.getByLabel('Filter research history').fill('no synthetic match');
    await page.getByText('No Query History Records Found').waitFor();
    await page.getByLabel('Filter research history').clear();
    await button(page, 'Guest Session').click();
    const theme = page.getByLabel('Theme', { exact: true });
    await theme.waitFor();
    await layout(page, 'guest settings');
    await theme.selectOption('light');
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
    await theme.selectOption('system');
    assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
    check('system, light and dark theme preference');
    const outsider = await (await fetch(api + '/guest/session', { method: 'POST' })).json();
    try {
      const hidden = await fetch(api + '/research/v1/sources?collection_id=' + collection.id, { headers: { Authorization: 'Bearer ' + outsider.token } });
      assert.equal(hidden.status, 404);
    } finally { await terminate(outsider.token); }
    const erased = await terminate(guest.token);
    assert.equal(erased.status, 200);
    const revoked = await fetch(api + '/research/v1/sources?collection_id=' + collection.id, { headers: { Authorization: 'Bearer ' + guest.token } });
    assert.equal(revoked.status, 401);
    guest = undefined;
    check('history, cross-guest denial, and erasure revocation');
  } finally {
    capture.apiRequests = Object.values(requestCounts).reduce((sum, count) => sum + count, 0);
    capture.statusPollRequests = (requestCounts['GET /guest/jobs'] || 0) + (requestCounts['GET /guest/documents'] || 0);
    if (guest) await terminate(guest.token);
    await context.close();
  }
}

(async () => {
  fs.mkdirSync(output, { recursive: true });
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--disable-background-networking'] });
  try {
    await run(browser, baseline, report.baseline, false);
    await run(browser, web, report.candidate, true);
    report.passed = true;
  } finally {
    await browser.close();
    fs.writeFileSync(path.join(output, 'browser.json'), JSON.stringify(report, null, 2));
  }
})().catch(error => { console.error(error.stack); process.exitCode = 1; });
