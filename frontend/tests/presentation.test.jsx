import test from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { ResultsPanel, citationIndexes } from '../src/components/ResultsPanel.tsx';
import { EvidenceCard } from '../src/components/EvidenceCard.tsx';
import { ResearchText } from '../src/components/ResearchText.tsx';

const baseExcerpt = {
  excerpt_id: 'exc_test_001',
  document_id: 'doc_acme_2024',
  circular_number: 'ACME-SEC-2024-001',
  issue_date: '2024-08-20',
  title: 'Acme Information Security Policy',
  page_start: 13,
  page_end: 13,
  source_chunk_id: 'acme_sec_p13_01',
  match_confidence: 1.0,
  mechanical_match_verified: true,
  regulatory_status: 'UNRESOLVED',
  status_reason: 'Corpus scope limitation: provision currency unverified globally.',
  acting_document_ids: ['doc_acme_2024'],
  applicable_edge_ids: [],
  excerpt_text: 'The Information Security Policy has been formulated to provide a structured approach to cybersecurity resilience for systems.',
};

const baseResponse = {
  query_text: 'What is the security policy?',
  retrieval_candidate_count: 5,
  verified_excerpts: [baseExcerpt],
  historical_superseded_excerpts: [],
  disposition: 'QUALIFIED_HISTORICAL_EXCERPTS',
  summary_narrative: 'Found 1 verified excerpt in active corpus.',
  regulatory_warnings: ['Scope Warning: Verification limited to indexed documents.'],
  pilot_corpus_scope_limitation: 'Indexed documents in active snapshot.',
  abstention_reason: null,
};

test('1. ResultsPanel: renders non-empty answer_text in direct grounded answer card', () => {
  const resp = {
    ...baseResponse,
    answer_text: 'The security policy provides a structured approach to cybersecurity resilience across systems.',
    synthesis_status: 'FULLY_ANSWERED',
  };

  const html = renderToStaticMarkup(React.createElement(ResultsPanel, {
    isLoading: false,
    error: null,
    response: resp,
  }));

  assert.match(html, /data-testid="direct-answer-text"/);
  assert.match(html, /The security policy provides a structured approach to cybersecurity resilience across systems\./);
  assert.match(html, /Answer with sources/);
});

test('2. ResultsPanel: does not render direct answer card when answer_text is missing or empty', () => {
  const respMissing = {
    ...baseResponse,
    answer_text: undefined,
  };

  const htmlMissing = renderToStaticMarkup(React.createElement(ResultsPanel, {
    isLoading: false,
    error: null,
    response: respMissing,
  }));

  assert.doesNotMatch(htmlMissing, /data-testid="direct-answer-text"/);

  const respEmpty = {
    ...baseResponse,
    answer_text: '   ',
  };

  const htmlEmpty = renderToStaticMarkup(React.createElement(ResultsPanel, {
    isLoading: false,
    error: null,
    response: respEmpty,
  }));

  assert.doesNotMatch(htmlEmpty, /data-testid="direct-answer-text"/);
});

test('ResultsPanel explains why a queued document cannot answer yet', () => {
  const html = renderToStaticMarkup(React.createElement(ResultsPanel, {
    isLoading: false,
    error: { status: 409, message: 'Documents in Research are queued for indexing.' },
    response: null,
  }));
  assert.match(html, /Documents not ready/);
  assert.match(html, /Documents in Research are queued for indexing/);
  assert.doesNotMatch(html, /Insufficient evidence/);
});

test('3. ResultsPanel: displays distinct synthesis status labels accurately and without legal overclaims', () => {
  const testCases = [
    { status: 'FULLY_ANSWERED', expected: 'Answer with sources' },
    { status: 'PARTIALLY_ANSWERED', expected: 'Partially answered' },
    { status: 'ABSTAINED', expected: 'Insufficient evidence' },
    { status: 'PROVIDER_FAILED', expected: 'Answer service unavailable' },
  ];

  for (const { status, expected } of testCases) {
    const resp = {
      ...baseResponse,
      answer_text: 'Tested answer for status labeling.',
      synthesis_status: status,
      verified_excerpts: status === 'ABSTAINED' ? [] : baseResponse.verified_excerpts,
    };

    const html = renderToStaticMarkup(React.createElement(ResultsPanel, {
      isLoading: false,
      error: null,
      response: resp,
    }));

    assert.match(html, new RegExp(expected));
    // Verify FULLY_ANSWERED is never equated with verified current legal status
    assert.doesNotMatch(html, /verified current law/i);
    assert.doesNotMatch(html, /verified current legal status/i);
  }
});

test('4. ResultsPanel: displays unresolved subquestions compactly', () => {
  const resp = {
    ...baseResponse,
    answer_text: 'The security policy establishes baseline cyber requirements.',
    synthesis_status: 'PARTIALLY_ANSWERED',
    unresolved_subquestions: [
      {
        subquestion: 'What is the compliance penalty schedule under Section 15HA?',
        reason: 'Penalty schedules are not contained in the indexed document snapshot.',
      },
    ],
  };

  const html = renderToStaticMarkup(React.createElement(ResultsPanel, {
    isLoading: false,
    error: null,
    response: resp,
  }));

  assert.match(html, /Open questions/);
  assert.match(html, /What is the compliance penalty schedule under Section 15HA\?/);
  assert.match(html, /Penalty schedules are not contained in the indexed document snapshot\./);
});

test('5. ResultsPanel: withholds interrupted synthesis and internal provider detail', () => {
  const resp = {
    ...baseResponse,
    answer_text: 'Partial text generated before service interruption.',
    synthesis_status: 'PROVIDER_FAILED',
    synthesis_failure_reason: 'Synthesis upstream timeout after 5000ms.',
  };

  const html = renderToStaticMarkup(React.createElement(ResultsPanel, {
    isLoading: false,
    error: null,
    response: resp,
  }));

  assert.match(html, /Answer service unavailable/);
  assert.match(html, /read the verified excerpts/);
  assert.doesNotMatch(html, /upstream timeout|Partial text generated|Copy answer/);
});

test('ResultsPanel surfaces a substantive verified passage when no answer is verified', () => {
  for (const status of ['ABSTAINED', 'UNSUPPORTED_CLAIMS_REJECTED']) {
    const html = renderToStaticMarkup(React.createElement(ResultsPanel, {
      isLoading: false, error: null,
      response: {
        ...baseResponse,
        answer_text: 'Generated material the source does not establish.',
        synthesis_status: status,
        verified_excerpts: [{ ...baseExcerpt, excerpt_text: 'Policy definition' }, baseExcerpt],
        claim_citations: [],
      },
    }));
    assert.match(html, /Verified passage/);
    assert.match(html, /The Information Security Policy has been formulated/);
    assert.match(html, /View source/);
    assert.doesNotMatch(html, /Insufficient evidence|Policy definition|Generated material|direct-answer-text|Copy answer/);
  }
});

test('ResultsPanel keeps a heading-only match under related sources', () => {
  const html = renderToStaticMarkup(React.createElement(ResultsPanel, {
    isLoading: false, error: null,
    response: {
      ...baseResponse,
      synthesis_status: 'ABSTAINED',
      verified_excerpts: [{ ...baseExcerpt, excerpt_text: 'Riesz Lemma: Definition' }],
    },
  }));
  assert.match(html, /Related sources/);
  assert.match(html, /Riesz Lemma: Definition/);
  assert.doesNotMatch(html, /direct-answer-text|verified-passage-fallback/);
});

test('6. ResultsPanel: preserves safety-gate disposition, warnings, and corpus boundary', () => {
  const resp = {
    ...baseResponse,
    answer_text: 'Security policy details.',
    synthesis_status: 'FULLY_ANSWERED',
  };

  const demoCollection = {
    collection_id: 'general_synthetic',
    name: 'General Technical Knowledge',
    description: 'Master documentation and guidelines',
    domain: 'TECHNICAL',
    regulator: null,
    policy_type: 'general_static',
    status: 'active',
  };

  const html = renderToStaticMarkup(React.createElement(ResultsPanel, {
    isLoading: false,
    error: null,
    response: resp,
    selectedCollection: demoCollection,
  }));

  assert.match(html, /Evidence and scope notes/);
  assert.match(html, /Evidence disposition qualified historical excerpts/);
  assert.match(html, /Scope Warning: Verification limited to indexed documents/);
  assert.match(html, /Indexed documents in active snapshot\./);
});

test('ResearchText structures Markdown while escaping active markup and unsafe links', () => {
  const html = renderToStaticMarkup(React.createElement(ResearchText, {
    text: '## Summary\n\n- **90 days**\n\n| Data | Days |\n| --- | --- |\n| Logs | 90 |\n\n```\n<unsafe>\n```\n\n<img src=x onerror=alert(1)> [click](javascript:alert(1))',
  }));
  assert.match(html, /<h3>Summary<\/h3>/);
  assert.match(html, /<ul><li><strong>90 days<\/strong><\/li><\/ul>/);
  assert.match(html, /<table>.*<td>90<\/td>.*<\/table>/);
  assert.match(html, /<code>&lt;unsafe&gt;<\/code>/);
  assert.match(html, /&lt;img/);
  assert.doesNotMatch(html, /<img|<a\b|href=/);
});

test('Citation links require the served document, chunk, page range and collection to match', () => {
  const citation = { document_id: baseExcerpt.document_id, source_chunk_id: baseExcerpt.source_chunk_id, page_start: 13, page_end: 13, collection_id: 'authorized' };
  const excerpt = { ...baseExcerpt, collection_id: 'authorized' };
  const claim = { claim_text: 'Supported claim', citations: [citation] };
  assert.deepEqual(citationIndexes(claim, [
    { ...excerpt, document_id: 'different' },
    { ...excerpt, page_end: 14 },
    { ...excerpt, collection_id: 'different' },
    { ...excerpt, source_chunk_id: 'different' },
    excerpt,
  ]), [4]);
  const props = { isLoading: false, response: { ...baseResponse, verified_excerpts: [excerpt] }, selectedCollection: { collection_id: 'different', is_private: true } };
  const authorized = { ...props, selectedCollection: { ...props.selectedCollection, collection_id: 'authorized' } };
  assert.doesNotMatch(renderToStaticMarkup(React.createElement(ResultsPanel, { ...props, token: 'fixture', workspaceId: 'ws' })), /Preview cited page/);
  assert.doesNotMatch(renderToStaticMarkup(React.createElement(ResultsPanel, authorized)), /Preview cited page/);
  assert.match(renderToStaticMarkup(React.createElement(ResultsPanel, { ...authorized, token: 'fixture', workspaceId: 'ws' })), /Preview cited page/);
});

test('Spreadsheet citations use cells without inventing page numbers', () => {
  const locator = { format: 'xlsx', label: 'Retention · A2:B2', sheet: 'Retention', cells: 'A2:B2', method: 'structured_cells' };
  const source = { ...baseExcerpt, source_locator: locator, page_start: null, page_end: null };
  const html = renderToStaticMarkup(React.createElement(EvidenceCard, { excerpt: source }));
  assert.match(html, /Retention · A2:B2/);
  assert.doesNotMatch(html, /Page null|Page 1/);
});

test('7. EvidenceCard: clarifies unresolved currency without implying active law', () => {
  const html = renderToStaticMarkup(React.createElement(EvidenceCard, {
    excerpt: baseExcerpt,
  }));

  assert.match(html, /Currency not resolved/);
  assert.match(html, /Passage verified from collection; active legal or operational currency is not established beyond the indexed collection\./);
  assert.doesNotMatch(html, /verified current law/i);
});

test('8. EvidenceCard: truncates long evidence passages by default and renders accessible toggle', () => {
  const longPassage = `${'An extracted line from the PDF.\n'.repeat(15)}End of quoted text.`;
  const longExcerpt = {
    ...baseExcerpt,
    excerpt_text: longPassage,
  };

  const html = renderToStaticMarkup(React.createElement(EvidenceCard, {
    excerpt: longExcerpt,
  }));

  assert.match(html, /An extracted line from the PDF\. An extracted line from the PDF\./);
  assert.match(html, /…/);
  assert.match(html, /Read full passage/);
  assert.match(html, /aria-expanded="false"/);
  assert.match(html, /aria-controls="/);
  assert.strictEqual(html.includes(longPassage), false);
  assert.doesNotMatch(html, /End of quoted text/);
});

test('Historical and current excerpts share one source selector and only one reader is rendered', () => {
  const cited = { ...baseExcerpt, source_chunk_id: 'cited_chunk', excerpt_text: 'Text that supports the answer.' };
  const historical = { ...baseExcerpt, title: 'Previous policy', excerpt_text: 'Archived text shown when selected.' };
  const html = renderToStaticMarkup(React.createElement(ResultsPanel, {
    isLoading: false,
    response: {
      ...baseResponse,
      verified_excerpts: [baseExcerpt, cited],
      historical_superseded_excerpts: [historical],
      claim_citations: [{ claim_text: 'Supported claim', citations: [cited] }],
    },
  }));
  assert.match(html, /<option value="2">3\. Historical · Previous policy<\/option>/);
  assert.equal((html.match(/class="evidence-card"/g) || []).length, 1);
  assert.match(html, /Text that supports the answer/);
  assert.doesNotMatch(html, /Archived text shown when selected/);
});

test('9. EvidenceCard: preserves document metadata, page numbers, and source links', () => {
  const html = renderToStaticMarkup(React.createElement(EvidenceCard, {
    excerpt: baseExcerpt,
  }));

  assert.match(html, /ACME-SEC-2024-001/);
  assert.match(html, /2024-08-20/);
  assert.match(html, /Page 13/);
  assert.doesNotMatch(html, /acme_sec_p13_01/);
});
import { followUpRequest } from '../src/researchSession';
import { csvCell, exportFilename } from '../src/researchExports';
import { pdfBoxInPoints } from '../src/pdfGeometry';

test('contextual follow-ups preserve the chosen files and do not inherit an earlier scope', () => {
  const earlier = { question: 'Explain the scope '.repeat(35), collectionId: 'first', documentIds: ['a', 'b'] };
  const followUp = followUpRequest({ query: 'Explain this further.', collection_id: 'first', document_ids: ['b', 'a'] }, earlier);
  assert.match(followUp.query, /Earlier question: Explain the scope/);
  assert.deepEqual(followUp.document_ids, ['b', 'a']);
  assert(followUp.query.length < 250);
  const whole = { query: 'Explain this further.', collection_id: 'first' };
  assert.deepEqual(followUpRequest(whole, earlier), whole);
  assert.deepEqual(followUpRequest({ query: 'Explain this further.', collection_id: 'second' }, earlier),
    { query: 'Explain this further.', collection_id: 'second' });
});

test('spreadsheet exports escape formulas and keep filenames within a flat download path', () => {
  assert.equal(csvCell(' =SUM(1,2)'), '"\' =SUM(1,2)"');
  assert.equal(csvCell('\u200b＝1'), '"\'\u200b＝1"');
  assert.equal(csvCell('“text”, "second"'), '"“text”, ""second"""');
  assert.equal(exportFilename('../..\\%2Fnotes', 'csv'), 'citenza-2fnotes.csv');
});

test('PDF evidence geometry rejects missing or out-of-page coordinates', () => {
  assert.deepEqual(pdfBoxInPoints([15, 10, 60, 25], [0, 0, 100, 200]), [15, 175, 60, 190]);
  assert.equal(pdfBoxInPoints([15, 10, 110, 25], [0, 0, 100, 200]), null);
  assert.equal(pdfBoxInPoints([15, 10, Number.NaN, 25], [0, 0, 100, 200]), null);
});
