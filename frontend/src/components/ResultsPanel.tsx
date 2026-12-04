import { lazy, Suspense, useId, useLayoutEffect, useRef, useState } from 'react';
import type { ClaimCitation, QueryResponse, QueryError, CollectionSummary, ValidatedExcerptItem } from '../types/query';
import { EvidenceCard } from './EvidenceCard';
import { Icon } from './Icon';
import { ResearchText } from './ResearchText';
import { SourcePassage } from './SourcePassage';

const PdfPreview = lazy(() => import('./PdfPreview'));

interface ResultsPanelProps {
  isLoading: boolean;
  error: QueryError | null;
  response: QueryResponse | null;
  selectedCollection?: CollectionSummary | null;
  token?: string | null;
  workspaceId?: string | null;
  onRetry?: () => void;
}

const statusLabels: Record<string, string> = {
  FULLY_ANSWERED: 'Answer with sources',
  PARTIALLY_ANSWERED: 'Partially answered',
  ABSTAINED: 'Insufficient evidence',
  PROVIDER_FAILED: 'Answer service unavailable',
  UNSUPPORTED_CLAIMS_REJECTED: 'No verified answer',
};

export function citationIndexes(claim: ClaimCitation, excerpts: ValidatedExcerptItem[]): number[] {
  return excerpts.flatMap((excerpt, index) => claim.citations?.some(citation =>
    citation.source_chunk_id === excerpt.source_chunk_id && citation.document_id === excerpt.document_id
    && citation.page_start === excerpt.page_start && citation.page_end === excerpt.page_end
    && JSON.stringify(citation.source_locator ?? null) === JSON.stringify(excerpt.source_locator ?? null)
    && (!citation.collection_id || !excerpt.collection_id || citation.collection_id === excerpt.collection_id))
    ? [index] : []);
}

function focusSources(panel: HTMLElement) {
  panel.focus({ preventScroll: true });
  panel.scrollIntoView({ block: 'nearest' });
}

export function ResultsPanel({ isLoading, error, response, selectedCollection, token, workspaceId, onRetry }: ResultsPanelProps) {
  const [sourcesPreference, setSourcesOpen] = useState<boolean>();
  const [activeSource, setActiveSource] = useState<number>();
  const [preview, setPreview] = useState<ValidatedExcerptItem | null>(null);
  const [copyStatus, setCopyStatus] = useState('');
  const sourcesRef = useRef<HTMLElement>(null);
  const focusOnSelection = useRef(false);
  const sourcesId = useId();
  const excerpts = response?.verified_excerpts ?? [];
  const status = response?.synthesis_status ?? '';
  const answerUnverified = status === 'ABSTAINED' || status === 'UNSUPPORTED_CLAIMS_REJECTED';
  const hasRelatedExcerpts = answerUnverified && excerpts.length > 0;
  const fallbackIndex = hasRelatedExcerpts
    ? excerpts.findIndex(excerpt => excerpt.excerpt_text.trim().split(/\s+/).length >= 6) : -1;
  const fallback = excerpts[fallbackIndex];
  const sourcesOpen = sourcesPreference ?? !fallback;
  useLayoutEffect(() => {
    if (focusOnSelection.current && sourcesRef.current) {
      focusOnSelection.current = false;
      focusSources(sourcesRef.current);
    }
  }, [activeSource, sourcesOpen]);
  if (isLoading) return <section className="state-panel loading-state" role="status" aria-live="polite"><span className="spinner" aria-hidden="true" /><div>
    <h2>Searching the collection</h2><p>Finding relevant passages and checking citations.</p></div></section>;

  if (error) {
    const awaitingIndex = error.status === 409;
    const message = error.status === 429 ? 'The request limit was reached. Give it a moment before trying again.'
      : error.status === 503 ? 'The search index or answer service is temporarily unavailable.'
      : error.status === 401 ? 'Your session is no longer valid. Sign in or start a new guest session.'
      : error.status === 403 || error.status === 404 ? 'This collection is unavailable in the current workspace.'
      : awaitingIndex ? error.message
      : error.status === 400 && /unpublished|no active published index snapshot/i.test(error.message) ? 'This collection has no published index yet. Check its ingestion status in Collections & Documents.'
      : error.status === 400 ? error.message : error.isNetworkError ? 'The request could not reach Citenza. Check your connection or retry when the service is ready.'
      : error.status ? 'Citenza could not complete this request.' : error.message;
    return <div role="alert" className="state-panel error-state"><div><h2>{awaitingIndex ? 'Documents not ready' : 'Question not completed'}</h2><p>{message}</p></div>
      {onRetry && ![401, 403, 404].includes(error.status ?? 0) && <button className="button button-outlined" type="button" onClick={onRetry}>Retry question</button>}
    </div>;
  }
  if (!response) return null;

  const historical = response.historical_superseded_excerpts ?? [];
  const claims = response.claim_citations ?? [];
  const withheld = ['ABSTAINED', 'PROVIDER_FAILED', 'UNSUPPORTED_CLAIMS_REJECTED'].includes(status);
  const text = withheld ? null : response.answer_text?.trim();
  const answerCaption = fallback ? 'Verified passage' : hasRelatedExcerpts ? 'Related sources'
    : statusLabels[status] ?? (excerpts.length ? 'Verified excerpts' : 'Insufficient evidence');
  const summary = status === 'PROVIDER_FAILED' ? 'You can read the verified excerpts while the answer service recovers.'
    : hasRelatedExcerpts || status === 'UNSUPPORTED_CLAIMS_REJECTED' ? 'Citenza couldn’t verify a direct answer.'
    : response.abstention_reason || response.summary_narrative || 'The selected collection did not supply enough evidence.';
  const mock = Boolean(text?.includes('[MOCK SYNTHESIS') || response.synthesis_failure_reason?.includes('Mock offline mode'));
  const sources = [...excerpts, ...historical];
  const selectedIndex = activeSource !== undefined && sources[activeSource]
    ? activeSource : claims.flatMap(claim => citationIndexes(claim, excerpts))[0] ?? (fallback ? fallbackIndex : 0);
  const selected = sources[selectedIndex];
  const hasSources = sources.length > 0;
  const canPreview = (excerpt: ValidatedExcerptItem) => Boolean(
    token && selectedCollection?.is_private && excerpt.page_start && (workspaceId || excerpt.source_locator?.format === 'pdf')
    && (!excerpt.collection_id || excerpt.collection_id === selectedCollection.collection_id));

  function showSource(index: number) {
    if (sourcesRef.current && selectedIndex === index) {
      focusSources(sourcesRef.current);
      return;
    }
    focusOnSelection.current = true;
    setActiveSource(index);
    setSourcesOpen(true);
  }

  function sourceLinks(claim: ClaimCitation) {
    return citationIndexes(claim, excerpts).map(index => <button type="button" className="source-number" key={index} onClick={() => showSource(index)}
      aria-label={'Open citation ' + (index + 1) + ' from ' + (excerpts[index].title || 'source document')}>{index + 1}</button>);
  }

  const inlineClaims = text && claims.length > 0 && [...new Set(claims.map(claim => claim.claim_text))].join('\n\n') === text;
  return (
    <section aria-label="Query results" className={'answer-layout' + (sourcesOpen && hasSources ? ' answer-with-sources' : '')}>
      <article className="answer-card">
        <header className="answer-header">
          <div>
            <h2 data-testid={text ? undefined : 'synthesis-status-badge'}>{text ? 'Answer' : answerCaption}</h2>
            {text && <p className="source-note" data-testid="synthesis-status-badge">{answerCaption}</p>}
          </div>
          <div className="answer-actions">
            {hasSources && <button type="button" className="button button-outlined" aria-expanded={sourcesOpen}
              aria-controls={sourcesOpen ? sourcesId : undefined} onClick={() => setSourcesOpen(!sourcesOpen)}>
              <Icon name="source" size={16} />{sourcesOpen ? 'Hide sources' : 'Show sources'}
            </button>}
            {text && <button type="button" className="icon-button" aria-label="Copy answer" title="Copy answer"
              onClick={async () => {
                try { await navigator.clipboard.writeText(text); setCopyStatus('Answer copied.'); }
                catch { setCopyStatus('Copy unavailable. Select the answer text to copy it.'); }
              }}><Icon name="copy" size={17} /></button>}
          </div>
        </header>
        {copyStatus && <p className="copy-status" role="status">{copyStatus}</p>}
        {mock && <p className="answer-notice" data-testid="mock-mode-disclaimer"><span data-testid="mock-mode-indicator">Offline test answer</span>. This response was generated from fixture excerpts.</p>}
        {text && <div data-testid="direct-answer-section"><div data-testid="direct-answer-text">
          {inlineClaims ? [...new Set(claims.map(claim => claim.claim_text))].map(claimText => <div className="claim-line" key={claimText}>
            <ResearchText text={claimText} /><span className="claim-sources">{sourceLinks({ claim_text: claimText, supporting_chunk_ids: [], citations: claims.filter(claim => claim.claim_text === claimText).flatMap(claim => claim.citations ?? []) })}</span>
          </div>) : <ResearchText text={text} />}
        </div></div>}
        {!text && <p className="answer-summary">{summary}</p>}
        {fallback && <div data-testid="verified-passage-fallback">
          <SourcePassage text={fallback.excerpt_text} label={fallback.title || 'Source document'} />
          <button type="button" className="button button-quiet" onClick={() => showSource(fallbackIndex)}>View source</button>
        </div>}
        {text && !inlineClaims && claims.some(claim => citationIndexes(claim, excerpts).length > 0) && <div className="claim-list">
          <h3>Claim citations</h3>{claims.map((claim, index) => <div key={index}><span>{claim.claim_text}</span> {sourceLinks(claim)}</div>)}
        </div>}
        {response.unresolved_subquestions?.length ? <div className="answer-notice" data-testid="unresolved-subquestions-section"><h3>Open questions</h3>
          <ul>{response.unresolved_subquestions.map((item, index) => <li key={index}><strong>{item.subquestion}</strong> {item.reason}</li>)}</ul>
        </div> : null}
        {status === 'PROVIDER_FAILED' && onRetry && <button type="button" className="button button-outlined" onClick={onRetry}>Retry question</button>}
        {(response.regulatory_warnings?.length || response.pilot_corpus_scope_limitation || response.summary_narrative) ? <details className="answer-details">
          <summary>Evidence and scope notes</summary>
          {response.disposition && <p>Evidence disposition {response.disposition.replaceAll('_', ' ').toLowerCase()}.</p>}
          {response.summary_narrative && <p>{response.summary_narrative}</p>}
          {response.pilot_corpus_scope_limitation && <p>{response.pilot_corpus_scope_limitation}</p>}
          {response.regulatory_warnings?.length ? <ul>{response.regulatory_warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul> : null}
          {status === 'ABSTAINED' && response.abstention_reason && <p>{response.abstention_reason}</p>}
        </details> : null}
      </article>
      {hasSources && sourcesOpen && <aside id={sourcesId} className="evidence-panel answer-sources" aria-label="Supporting sources" ref={sourcesRef} tabIndex={-1}>
        <header className="evidence-panel-heading">
          <h2>Sources</h2>
          <span className="source-note">{sources.length} {sources.length === 1 ? 'excerpt' : 'excerpts'}</span>
        </header>
        {sources.length > 1 && <select className="source-selector" aria-label="Select a source" value={selectedIndex}
          onChange={event => setActiveSource(Number(event.target.value))}>
          {sources.map((excerpt, index) => <option key={index} value={index}>
            {index + 1}. {index >= excerpts.length ? 'Historical · ' : ''}{excerpt.title || 'Source document'}
          </option>)}
        </select>}
        {selected && <EvidenceCard key={selectedIndex} excerpt={selected}
          isHistorical={selectedIndex >= excerpts.length} onPreview={canPreview(selected) ? () => setPreview(selected) : undefined} />}
      </aside>}
      {preview && preview.page_start && token && selectedCollection && <Suspense fallback={<p role="status">Opening PDF viewer…</p>}>
        <PdfPreview key={preview.source_chunk_id} workspaceId={workspaceId} collectionId={selectedCollection.collection_id}
          documentId={preview.document_id} page={preview.page_start} title={preview.title || 'Source document'} token={token}
          locator={preview.source_locator} excerpt={preview.excerpt_text}
          checksum={claims.flatMap(claim => claim.citations || []).find(citation => citation.source_chunk_id === preview.source_chunk_id
            && citation.document_id === preview.document_id)?.sha256}
          onClose={() => setPreview(null)} />
      </Suspense>}
    </section>
  );
}
