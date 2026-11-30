// Uses Chrome, the real upload worker and localhost services only.
const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const fs = require('node:fs');
const { chromium } = require(process.env.CITENZA_PLAYWRIGHT || 'playwright-core');

const WEB = process.env.CITENZA_WEB || 'http://127.0.0.1:5176';
const API = process.env.CITENZA_API || 'http://127.0.0.1:8193/api/v1';
assert([WEB, API].every(url => new URL(url).origin.match(/^http:\/\/127\.0\.0\.1:\d+$/)));
const RESEARCH = '/research/v1';
const [output, equationPdf, only] = process.argv.slice(2);
assert(output && equationPdf, 'Provide a new report path and the synthetic Phase 7 equations PDF.');
assert(!only || only === '--member', 'Unknown verification scope.');
const retention = 'For Nordic subscribers, archive retention is 45 days.';
const other = 'For Nordic subscribers, archive retention is 50 days.';
const results = { checks: [], provider_requests: 0 };

async function api(path, status, { token, method = 'GET', data, form } = {}) {
  const response = await fetch(API + path, { method, signal: AbortSignal.timeout(25000),
    headers: { ...(token && { Authorization: 'Bearer ' + token }), ...(data && { 'Content-Type': 'application/json' }) },
    body: data ? JSON.stringify(data) : form });
  assert(status.includes(response.status), `${method} ${path.replace(/\?.*/, '')} returned ${response.status}`);
  return response.json();
}

async function browserContext(browser) {
  const context = await browser.newContext({ viewport: { width: 1420, height: 950 }, serviceWorkers: 'block' });
  await context.route('**/*', route => {
    const origin = new URL(route.request().url()).origin;
    return [WEB, new URL(API).origin].includes(origin) ? route.continue() : route.abort();
  });
  return context;
}

async function browserPost(page, path, button, status = 200) {
  try {
    const [response] = await Promise.all([
      page.waitForResponse(item => item.url() === API + path && item.request().method() === 'POST'),
      button.click(),
    ]);
    assert.equal(response.status(), status, path);
    return response.json();
  } catch (error) {
    throw new Error(`Browser POST ${path}: ${error.message}`);
  }
}

async function uploadGuest(page, title, content, filename) {
  await page.locator('input[type=file]').setInputFiles({
    name: filename, mimeType: filename.endsWith('.pdf') ? 'application/pdf' : 'text/plain',
    buffer: Buffer.isBuffer(content) ? content : Buffer.from(content),
  });
  await page.getByLabel('Document Title').fill(title);
  const upload = await browserPost(page, '/guest/upload', page.getByRole('button', { name: 'Upload document' }), 202);
  await page.locator('.document-row').filter({ hasText: title }).getByText('Ready', { exact: true }).waitFor({ timeout: 100000 });
  return upload.document_id;
}

async function guestChecks(browser) {
  const context = await browserContext(browser);
  const page = await context.newPage();
  const consoleErrors = [];
  page.on('pageerror', error => consoleErrors.push(error.name));
  let guest, observer;
  try {
    await page.goto(WEB);
    guest = await browserPost(page, '/guest/session', page.getByRole('button', { name: 'Continue as Guest' }), 201);
    observer = await api('/guest/session', [201], { method: 'POST' });
    assert.deepEqual(await api('/guest/collections', [200], { token: guest.token }), []);
    await page.getByRole('button', { name: 'Collections & Documents' }).click();
    await page.getByLabel('Display Name').fill('Phase 8 synthetic trials');
    const chosen = await browserPost(page, '/guest/collections', page.getByRole('button', { name: 'Create Temporary Collection' }), 201);
    const beforeId = await uploadGuest(page, 'Archive draft', `Methodology uses a synthetic scanner.\n\n${other}\n\nPrior workflow is manual.`, 'draft.txt');
    const afterId = await uploadGuest(page, 'Archive revision', `Methodology uses a synthetic scanner and a reference sample.\n\n${retention}\n\nSubmission deadline is 2027-02-17.\n\nThe authors identify calibration as a limitation for future work.`, 'revision.txt');
    await page.getByRole('button', { name: 'AI Research', exact: true }).click();
    await page.getByLabel('Research question').fill('How long is archive retention for Nordic subscribers?');
    const ordinary = await browserPost(page, '/query', page.getByRole('button', { name: 'Ask question' }));
    assert(ordinary.verified_excerpts.length > 0);
    results.checks.push('ordinary_question');
    await page.getByRole('button', { name: 'Advanced research', exact: true }).click();
    await page.getByLabel('Research mode').waitFor();

    async function submit(mode, objective, sourceNames, fill) {
      await page.getByLabel('Research mode').selectOption(mode);
      await page.getByLabel(mode === 'claim_verification' ? 'Claim to verify' : 'Research objective').fill(objective);
      for (const name of sourceNames) await page.getByRole('checkbox', { name: new RegExp(name) }).check();
      if (fill) await fill();
      return browserPost(page, RESEARCH, page.getByRole('button', { name: 'Run research' }));
    }
    const pair = ['Archive draft', 'Archive revision'];
    const revision = ['Archive revision'];
    const deep = await submit('deep_research', 'Investigate the selected archives', pair,
      () => page.getByLabel('Subquestions').fill('Methodology\nArchive retention'));
    assert.equal(deep.steps.length, 2);
    assert.equal(new Set(deep.evidence.map(item => item.document_id)).size, 2);
    results.checks.push('deep_research');

    const compare = await submit('comparison', '', pair, () => page.getByLabel('Comparison dimensions').fill('Archive retention'));
    assert.equal(compare.findings.filter(item => item.evidence_ids.length).length, 2);
    const comparison = page.getByRole('region', { name: 'Document comparison' });
    await comparison.getByText(retention).waitFor();
    await comparison.getByRole('button', { name: 'Citation 1', exact: true }).last().click();
    await page.getByRole('complementary', { name: 'Research citation' }).getByText(/Line/).waitFor();
    results.checks.push('comparison_and_citation_navigation');

    const supported = await submit('claim_verification', retention, revision);
    assert.equal(supported.claim_outcome, 'supported');
    const unanswered = await submit('claim_verification', 'The operating temperature is 100.', revision);
    assert.equal(unanswered.claim_outcome, 'insufficient');
    results.checks.push('claim_verification_and_abstention');

    const conflicts = await submit('contradictions', '', pair);
    assert(conflicts.findings.some(item => item.status === 'direct_conflict'));
    results.checks.push('direct_conflict');

    const versions = await submit('version_comparison', '', [], async () => {
      await page.getByLabel('Older version').selectOption({ label: 'Archive draft · Version 1' });
      await page.getByLabel('Newer version').selectOption({ label: 'Archive revision · Version 1' });
    });
    assert(versions.findings.some(item => item.status === 'modified' && item.change_type === 'number'));
    results.checks.push('explicit_version_comparison');

    const extraction = await submit('extraction', '', revision, () => page.getByLabel('Fields to extract').fill('Deadline: date'));
    assert(extraction.findings.some(item => item.value === '2027-02-17' && item.evidence_ids.length));
    results.checks.push('source_linked_extraction');
    const gaps = await submit('gaps', '', pair, () => page.getByLabel('Comparison dimensions').fill('Limitations'));
    assert(gaps.findings.some(item => item.status === 'author_stated_gap'));
    assert(gaps.findings.some(item => item.status === 'corpus_gap'));
    results.checks.push('corpus_bounded_gaps');

    const report = await submit('report', 'Report on archive retention', pair, () => page.getByLabel('Subquestions').fill('Archive retention'));
    assert(report.evidence.every(item => report.markdown.includes(item.id)));
    await page.getByText('Markdown report', { exact: true }).click();
    await page.getByText('## Sources', { exact: false }).waitFor();
    results.checks.push('markdown_report');

    await api(RESEARCH, [404], { token: observer.token, method: 'POST',
      data: { collection_id: chosen.id, mode: 'summary', sources: [{ document_id: beforeId }] } });
    await api(RESEARCH + '/sources?collection_id=' + chosen.id, [404], { token: observer.token });
    results.checks.push('cross_guest_denied');
    await page.route(API + RESEARCH, route => route.fulfill({ status: 503, json: { detail: 'Research sources are temporarily unavailable.' } }));
    await browserPost(page, RESEARCH, page.getByRole('button', { name: 'Run research' }), 503);
    await page.getByRole('alert').filter({ hasText: /temporarily unavailable/i }).waitFor();
    await page.unroute(API + RESEARCH);
    await browserPost(page, RESEARCH, page.getByRole('button', { name: 'Run research' }));
    results.checks.push('recoverable_research_error');

    const last = await api(RESEARCH, [200], { token: guest.token, method: 'POST',
      data: { collection_id: chosen.id, mode: 'summary', sources: [{ document_id: afterId }] } });
    const refs = { collection_id: chosen.id, sources: last.sources.map(({ document_id, version_id }) => ({ document_id, version_id })) };
    await api(RESEARCH + '/validate', [200], { token: guest.token, method: 'POST', data: refs });
    await api('/guest/session/terminate', [200], { token: guest.token, method: 'POST' });
    await api(RESEARCH + '/validate', [401], { token: guest.token, method: 'POST', data: refs });
    results.checks.push('guest_erasure_invalidates_reference');
    guest = undefined;
    assert.deepEqual(consoleErrors, []);
  } finally {
    for (const identity of [guest, observer]) if (identity) {
      await api('/guest/session/terminate', [200,401], { token: identity.token, method: 'POST' });
    }
    await context.close();
  }
}

async function memberChecks(browser) {
  const context = await browserContext(browser);
  const page = await context.newPage();
  const unique = randomUUID().replaceAll('-', '').slice(0, 12);
  const credentials = { email: `phase8-${unique}@example.com`, password: randomUUID() };
  await api('/auth/signup', [201], { method: 'POST', data: credentials });
  let owner, collectionRoute;
  try {
    await page.goto(WEB);
    await page.getByRole('button', { name: 'Sign In', exact: true }).first().click();
    const modal = page.getByRole('dialog');
    await modal.getByLabel('Email', { exact: false }).fill(credentials.email);
    await modal.getByLabel('Password', { exact: false }).fill(credentials.password);
    owner = (await browserPost(page, '/auth/login', modal.getByRole('button', { name: 'Sign In', exact: true }))).access_token;
    assert.deepEqual(await api('/workspaces', [200], { token: owner }), []);
    const ws = await api('/workspaces', [201], { token: owner, method: 'POST', data: { name: 'Synthetic research workspace', slug: 'phase8-' + unique } });
    const base = '/workspaces/' + ws.id + '/collections';
    const collection = await api(base, [201], { token: owner, method: 'POST', data: { id: 'phase8_' + unique, name: 'Synthetic research collection' } });
    collectionRoute = base + '/' + collection.id;
    const form = new FormData();
    form.set('file', new Blob([retention], { type: 'text/plain' }), 'private.txt');
    form.set('title', 'Synthetic private archive');
    const document = await api(collectionRoute + '/upload', [202], { token: owner, method: 'POST', form });
    const formula = new FormData();
    formula.set('file', new Blob([fs.readFileSync(equationPdf)], { type: 'application/pdf' }), 'equations.pdf');
    formula.set('title', 'Synthetic optical equation');
    await api(collectionRoute + '/upload', [202], { token: owner, method: 'POST', form: formula });
    for (let i = 0; i < 100; i++) {
      const state = await api(collectionRoute + '/documents', [200], { token: owner });
      if (state.documents.length === 2 && state.documents.every(item => item.is_published)) break;
      if (i === 99) assert.fail('The private trial did not publish.');
      await new Promise(resolve => setTimeout(resolve, 700));
    }
    const catalog = page.waitForResponse(response => response.url() === API + base && response.status() === 200);
    await page.reload();
    await catalog;
    await page.getByRole('button', { name: 'AI Research', exact: true }).click();
    await page.getByRole('button', { name: 'Advanced research', exact: true }).click();
    await page.getByLabel('Research collection').selectOption({ label: 'Synthetic research collection' });
    await page.getByLabel('Research mode').selectOption('question');
    await page.getByLabel('Research objective').fill('What is Equation 2?');
    await page.getByRole('checkbox', { name: /Synthetic optical equation/ }).check();
    const math = await browserPost(page, RESEARCH, page.getByRole('button', { name: 'Run research' }));
    assert(math.evidence.some(item => item.excerpt.includes('²') && item.locator.label.includes('Equation 2')));
    assert(math.evidence.some(item => /fixed input/i.test(item.excerpt)));
    results.checks.push('math_notation_and_context');
    await page.getByLabel('Research mode').selectOption('claim_verification');
    await page.getByLabel('Claim to verify').fill(retention);
    await page.getByRole('checkbox', { name: /Synthetic private archive/ }).check();
    const result = await browserPost(page, RESEARCH, page.getByRole('button', { name: 'Run research' }));
    assert.equal(result.claim_outcome, 'supported');
    const scope = { workspace_id: ws.id, collection_id: collection.id,
      sources: result.sources.map(({ document_id, version_id }) => ({ document_id, version_id })) };
    await api(RESEARCH + '/validate', [401], { method: 'POST', data: scope });
    const otherCredentials = { email: `phase8-other-${unique}@example.com`, password: randomUUID() };
    await api('/auth/signup', [201], { method: 'POST', data: otherCredentials });
    const outsider = (await api('/auth/login', [200], { method: 'POST', data: otherCredentials })).access_token;
    await api(RESEARCH + '/validate', [404], { token: outsider, method: 'POST', data: scope });
    await api(RESEARCH, [404], { token: outsider, method: 'POST', data: { ...scope, mode: 'summary' } });
    await api(collectionRoute + '/documents/' + document.document_id, [200], { token: owner, method: 'DELETE' });
    await api(RESEARCH + '/validate', [404], { token: owner, method: 'POST', data: scope });
    await page.getByRole('button', { name: 'Citation 1', exact: true }).click();
    await page.getByRole('alert').filter({ hasText: /no longer available/i }).waitFor();
    assert.equal(await page.getByRole('region', { name: 'Research result' }).count(), 0);
    results.checks.push('member_workflow_and_document_revocation');
  } finally {
    if (owner && collectionRoute) await api(collectionRoute, [200,404], { token: owner, method: 'DELETE' });
    await context.close();
  }
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true, args: ['--disable-background-networking'] });
  try {
    if (!only) await guestChecks(browser);
    await memberChecks(browser);
    results.passed = true;
  } finally {
    await browser.close();
    fs.writeFileSync(output, JSON.stringify(results, null, 2), { flag: 'wx' });
  }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
