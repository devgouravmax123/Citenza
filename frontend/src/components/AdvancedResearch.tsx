import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from 'react';
import { createPortal } from 'react-dom';
import {
  fetchResearchSources, researchModes, runResearch, validateResearch,
  type FieldKind, type ResearchFinding, type ResearchMode, type ResearchResult, type ResearchSource,
} from '../api/research';
import type { CollectionSummary } from '../types/query';
import { SourcePassage } from './SourcePassage';

const PdfPreview = lazy(() => import('./PdfPreview'));

type Props = {
  token: string;
  workspaceId?: string | null;
  collectionId: string;
  collections: CollectionSummary[];
  experimental?: boolean;
  selectCollection: (id: string) => void;
};

const fieldKinds = new Set<FieldKind>(['text', 'entity', 'date', 'quantity', 'definition', 'requirement', 'reference']);
const sourceName = (source: ResearchSource) => source.title + ' · Version ' + source.version_number;
const readable = (word: string) => word.charAt(0).toUpperCase() + word.slice(1).replaceAll('_', ' ');
const inputs = (value: string) => value.split(/[,\n]/).map(item => item.trim()).filter(Boolean);
const statusText = { complete: 'Research complete', partial: 'Partial research result', insufficient: 'Evidence not established' };
const modeHelp: Record<ResearchMode, string> = {
  auto: 'Suggest a research workflow from your objective.',
  question: 'Find passages that address a specific question.',
  summary: 'Read an introductory extract from each selected version.',
  deep_research: 'Investigate bounded subquestions across the selected versions.',
  comparison: 'Compare selected versions by the dimensions you specify.',
  claim_verification: 'Check an explicit claim against statements in your sources.',
  contradictions: 'Inspect differences in requirements, scope, units and dates.',
  version_comparison: 'Review changes between an older and a newer version.',
  extraction: 'Collect structured values with their original units and source locations.',
  gaps: 'Find stated limitations and questions the selected sources leave open.',
  report: 'Prepare a structured report with linked excerpts and limitations.',
  experimental: 'Find related source excerpts, sections, equations or figures. Caption and OCR results provide text evidence. Enter Calculate: 3 * (2 + 1) for arithmetic on your input.',
};

export default function AdvancedResearch({ token, workspaceId, collectionId, collections, selectCollection, experimental }: Props) {
  const [mode, setMode] = useState<ResearchMode>('deep_research');
  const [objective, setObjective] = useState('');
  const [dimensions, setDimensions] = useState('');
  const [fields, setFields] = useState('');
  const [sources, setSources] = useState<ResearchSource[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [offset, setOffset] = useState(0);
  const [more, setMore] = useState(false);
  const [loadingSources, setLoadingSources] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<ResearchResult | null>(null);
  const [activeEvidence, setActiveEvidence] = useState<string>();
  const [original, setOriginal] = useState<'page' | 'figure' | null>(null);
  const [actionStatus, setActionStatus] = useState('');
  const [printText, setPrintText] = useState('');
  const pendingAction = useRef<AbortController | null>(null);
  const activeRun = useRef<AbortController | null>(null);
  const sourceHeading = useRef<HTMLHeadingElement>(null);
  const citationOpener = useRef<HTMLButtonElement>(null);
  const scope = { collection_id: collectionId, workspace_id: workspaceId || undefined };

  useEffect(() => {
    if (!collectionId) return;
    const controller = new AbortController();
    setLoadingSources(true);
    fetchResearchSources({ collection_id: collectionId, workspace_id: workspaceId || undefined }, offset, token, controller.signal)
      .then(page => {
        if (controller.signal.aborted) return;
        setSources(existing => offset ? [...existing, ...page.sources] : page.sources);
        setMore(page.more);
      })
      .catch((err: Error) => { if (!controller.signal.aborted) setError(err.message); })
      .finally(() => { if (!controller.signal.aborted) setLoadingSources(false); });
    return () => controller.abort();
  }, [collectionId, workspaceId, offset, token]);
  useEffect(() => () => pendingAction.current?.abort(), []);

  useEffect(() => {
    if (!result) return;
    let current: AbortController | undefined;
    const recheck = () => {
      current?.abort();
      current = new AbortController();
      const { signal } = current;
      validateResearch(result, token, signal).catch(() => {
        if (!signal.aborted) {
          setOriginal(null);
          setPrintText('');
          setActiveEvidence(undefined);
          setResult(null);
          setError('Research sources changed or could not be verified. Run the research again.');
        }
      });
    };
    window.addEventListener('focus', recheck);
    return () => { window.removeEventListener('focus', recheck); current?.abort(); };
  }, [result, token]);

  useEffect(() => { if (activeEvidence) sourceHeading.current?.focus(); }, [activeEvidence]);
  useEffect(() => {
    if (!printText) return;
    const clearPrint = () => setPrintText('');
    window.addEventListener('afterprint', clearPrint, { once: true });
    const expiry = window.setTimeout(clearPrint, 120_000);
    window.print();
    return () => { window.clearTimeout(expiry); window.removeEventListener('afterprint', clearPrint); };
  }, [printText]);

  function clear() {
    pendingAction.current?.abort();
    activeRun.current = null;
    setPending(false);
    setResult(null);
    setActiveEvidence(undefined);
    setOriginal(null);
    setActionStatus('');
    setPrintText('');
    setError('');
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (activeRun.current) return;
    clear();
    const chosen = selected.map(id => sources.find(source => source.version_id === id)).filter(source => source !== undefined);
    const fieldList = mode === 'extraction' ? inputs(fields).map(line => {
      const [name, kind = 'text'] = line.split(':').map(item => item.trim());
      return { name, kind: kind as FieldKind };
    }) : [];
    const dimensionsList = ['comparison', 'gaps', 'deep_research', 'report', 'experimental'].includes(mode) ? inputs(dimensions) : [];
    if (mode === 'version_comparison' && chosen.length !== 2) {
      setError('Choose an older and a newer version.');
      return;
    }
    if (fieldList.length > 6 || dimensionsList.length > 6 || fieldList.some(field => !fieldKinds.has(field.kind))) {
      setError('Use up to six fields or dimensions. Fields can use text, entity, date, quantity, definition, requirement or reference.');
      return;
    }
    const controller = new AbortController();
    pendingAction.current = controller;
    activeRun.current = controller;
    setPending(true);
    try {
      const data = await runResearch({
        ...scope, mode, objective, fields: fieldList, dimensions: dimensionsList,
        sources: chosen.map(({ document_id, version_id }) => ({ document_id, version_id })),
      }, token, controller.signal);
      if (!controller.signal.aborted) setResult(data);
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof DOMException && err.name === 'TimeoutError'
        ? 'Research timed out. Try again when the connection is available.'
        : err instanceof Error ? err.message : 'Research is temporarily unavailable.');
    } finally {
      if (activeRun.current === controller) {
        activeRun.current = null;
        setPending(false);
      }
    }
  }

  async function withCurrentSources(action: (data: ResearchResult, signal: AbortSignal) => Promise<void> | void) {
    if (!result || activeRun.current) return;
    pendingAction.current?.abort();
    const controller = new AbortController();
    pendingAction.current = controller;
    try {
      await validateResearch(result, token, controller.signal);
    } catch {
      if (!controller.signal.aborted) {
        setOriginal(null);
        setPrintText('');
        setActiveEvidence(undefined);
        setResult(null);
        setError('The selected source is no longer available. Run the research again with the current documents.');
      }
      return;
    }
    if (!controller.signal.aborted) {
      try { await action(result, controller.signal); }
      catch { if (!controller.signal.aborted) setActionStatus('The operation did not finish. Try again.'); }
    }
  }

  const historical = mode === 'version_comparison' || mode === 'contradictions' || mode === 'auto';
  const choices = sources.filter(source => historical || source.is_latest);
  const evidence = result?.evidence.find(item => item.id === activeEvidence);
  const evidenceSource = result?.sources.find(item => item.version_id === evidence?.version_id);
  const citationNumbers = new Map(result?.evidence.map((item, index) => [item.id, index + 1]));
  const sourceButtons = (ids: string[], label: string) => ids.map((id, index) =>
    <button className="button button-outlined" type="button" key={id} onClick={event => {
      const opener = event.currentTarget;
      void withCurrentSources(() => {
        citationOpener.current = opener;
        setActiveEvidence(id);
        setOriginal(null);
        sourceHeading.current?.focus();
      });
    }}>
      {label} {citationNumbers.get(id) ?? index + 1}
    </button>);

  function findingContent(item: ResearchFinding, paired = false) {
    const quote = result?.evidence.find(e => e.id === item.evidence_ids[0])?.excerpt;
    const opposing = result?.evidence.find(e => e.id === item.opposing_evidence_ids[0])?.excerpt;
    const unit = item.original_unit && !item.value?.toLowerCase().endsWith(item.original_unit.toLowerCase()) ? item.original_unit : '';
    return <div className="phase8-finding-content">
      <strong>{readable(item.status)}</strong>
      {item.value ? <p>{item.value}{unit && ` ${unit}`}</p> : quote ? <blockquote>{paired && <strong>Before </strong>}{quote}</blockquote> : null}
      {opposing && <blockquote>{paired && <strong>After </strong>}{opposing}</blockquote>}
      {item.note && <p>{item.note}</p>}
      <div className="phase8-actions">{sourceButtons(item.evidence_ids, paired ? 'Older citation' : 'Citation')}
        {sourceButtons(item.opposing_evidence_ids, paired ? 'Newer citation' : 'Other citation')}
        {(quote || item.value || opposing) && <button className="button button-quiet" type="button"
          onClick={() => void withCurrentSources(async () => {
            await navigator.clipboard.writeText([item.label, item.value || quote, opposing].filter(Boolean).join('\n'));
            setActionStatus('Finding copied.');
          })}>Copy finding</button>}</div>
    </div>;
  }

  return <div className="phase8-research">
    <form className="answer-card phase8-form" onSubmit={submit}>
      <label className="field-label">Research collection
        <select value={collectionId} onChange={event => selectCollection(event.target.value)}>
          <option value="">Choose a collection</option>
          {collections.map(collection => <option key={collection.collection_id} value={collection.collection_id}>
            {collection.name || 'Collection'}
          </option>)}
        </select>
      </label>
      <label className="field-label">Research mode
        <select value={mode} onChange={event => { clear(); setMode(event.target.value as ResearchMode); setSelected([]); }}>
          {researchModes.filter(([id]) => id !== 'experimental' || experimental)
            .map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </label>
      <p className="form-note">{modeHelp[mode]}</p>
      <label className="field-label">{mode === 'claim_verification' ? 'Claim to verify' : 'Research objective'}
        <textarea rows={3} value={objective} maxLength={1000} onChange={event => setObjective(event.target.value)} />
      </label>
      {['comparison', 'gaps', 'deep_research', 'report', 'experimental'].includes(mode) && <label className="field-label">
        {mode === 'comparison' || mode === 'gaps' ? 'Comparison dimensions' : 'Subquestions'}
        <textarea rows={2} maxLength={550} value={dimensions} onChange={event => setDimensions(event.target.value)}
          placeholder="Optional, one per line" />
      </label>}
      {mode === 'extraction' && <label className="field-label">Fields to extract
        <textarea rows={2} maxLength={600} value={fields} onChange={event => setFields(event.target.value)}
          placeholder={'Deadline: date\nRetention: quantity'} />
      </label>}
      <details className="phase8-source-list" open={mode === 'version_comparison' || undefined}>
        <summary>{mode === 'version_comparison' ? 'Document versions'
          : selected.length ? `${selected.length} selected ${selected.length === 1 ? 'version' : 'versions'}` : 'Whole collection'}</summary>
        {mode !== 'version_comparison' && <p className="form-note">Choose up to four versions. With no selection, research uses the current versions in collections of up to four files.</p>}
        {selected.length > 0 && mode !== 'version_comparison' && <button type="button" className="text-action"
          onClick={() => setSelected([])}>Use whole collection</button>}
        {loadingSources && <p role="status">Loading indexed documents…</p>}
        {!loadingSources && !choices.length && <p>No indexed versions are available in this collection.</p>}
        {mode === 'version_comparison' ? ['Older version', 'Newer version'].map((label, index) =>
          <label key={label} className="field-label">{label}
            <select value={selected[index] || ''} onChange={event => {
              const selection = [selected[0] || '', selected[1] || ''];
              selection[index] = event.target.value;
              setSelected(selection);
            }}>
              <option value="">Choose a version</option>
              {choices.map(item => <option key={item.version_id} value={item.version_id}>{sourceName(item)}</option>)}
            </select>
          </label>) : choices.map(item => <label key={item.version_id} className="phase8-check">
          <input type="checkbox" checked={selected.includes(item.version_id)}
            disabled={selected.length >= 4 && !selected.includes(item.version_id)}
            onChange={event => {
              const checked = event.currentTarget.checked;
              setSelected(current => checked ? [...current, item.version_id] : current.filter(id => id !== item.version_id));
            }} />
          {sourceName(item)}
        </label>)}
        {more && <button type="button" className="button button-outlined" disabled={loadingSources}
          onClick={() => setOffset(offset + 40)}>Load more documents</button>}
      </details>
      <div className="phase8-actions">
        <button className="button button-primary" type="submit" disabled={!collectionId || pending ||
          (mode === 'version_comparison' && selected.filter(Boolean).length !== 2)}>Run research</button>
        {pending && <button type="button" className="button button-outlined" onClick={clear}>Cancel</button>}
      </div>
    </form>
    {error && <p className="state-panel" role="alert">{error}</p>}
    {actionStatus && <p role="status" className="form-note">{actionStatus}</p>}
    {pending && <p className="state-panel" role="status">Examining document versions…</p>}
    <div className={'research-output' + (evidence ? ' research-output-with-source' : '')}>
    {result && <section className="answer-card research-findings" aria-label="Research result">
      <h2>{statusText[result.status]}</h2>
      <p className="form-note">{result.sources.length} selected versions · {result.evidence.length} source excerpts</p>
      <div className="export-actions" role="group" aria-label="Research exports">
        {(['md', 'txt', ...(result.mode === 'comparison' || result.mode === 'extraction' ? ['csv'] : [])] as ('md' | 'txt' | 'csv')[])
          .map(format => <button key={format} type="button" className="button button-outlined"
            onClick={() => void withCurrentSources(async (data, signal) => {
              const exports = await import('../researchExports');
              if (!signal.aborted) exports.downloadResearch(data, format);
            })}>{({ md: 'Markdown', txt: 'Plain text', csv: 'CSV' })[format]}</button>)}
        <button type="button" className="button button-outlined" onClick={() => void withCurrentSources(async (data, signal) => {
          const exports = await import('../researchExports');
          if (!signal.aborted) setPrintText(exports.researchExport(data, 'txt'));
        })}>Print / Save as PDF</button>
      </div>
      {result.claim_outcome && <p>Claim outcome {readable(result.claim_outcome)}</p>}
      {result.mode === 'comparison' ? <div className="research-table" role="region" aria-label="Document comparison" tabIndex={0}>
        <table><thead><tr><th scope="col">Dimension</th>{result.sources.map(source =>
          <th scope="col" key={source.version_id}>{sourceName(source)}</th>)}</tr></thead><tbody>
          {result.steps.map(step => <tr key={step.id}><th scope="row">{step.question}</th>
            {result.sources.map(source => {
              const cell = result.findings.find(item => item.step_id === step.id && item.version_id === source.version_id);
              return <td key={source.version_id}>{cell ? findingContent(cell) : 'Outside the completed research budget'}</td>;
            })}</tr>)}
        </tbody></table>
      </div> : result.steps.map(step => {
        const findings = result.findings.filter(item => item.step_id === step.id);
        return <section className="phase8-step" key={step.id}><h3>{step.question}</h3>
          {findings.map(item => <div className="phase8-finding" key={item.id}>
            {item.label !== step.question && <h4>{item.label}</h4>}
            {findingContent(item, result.mode === 'version_comparison')}
          </div>)}
        </section>;
      })}
      <ul className="phase8-limits">{result.limitations.map(item => <li key={item}>{item}</li>)}</ul>
      {result.markdown && <details><summary>Markdown report</summary><pre>{result.markdown}</pre></details>}
    </section>}
    {evidence && evidenceSource && <aside className="evidence-panel" aria-label="Research citation">
      <div className="source-heading"><h2 ref={sourceHeading} tabIndex={-1}>{sourceName(evidenceSource)}</h2>
        <button type="button" className="button button-quiet" onClick={() => {
          setActiveEvidence(undefined);
          if (citationOpener.current?.isConnected) citationOpener.current.focus();
        }}>Close citation</button></div>
      <p>{evidence.locator.label}</p>
      <SourcePassage key={evidence.id} text={evidence.excerpt}
        label={evidence.locator.format === 'pdf' ? 'Indexed excerpt' : `Extracted ${evidence.locator.format.toUpperCase()} preview`} />
      {evidence.locator.limitation && <p>{evidence.locator.limitation}</p>}
      {evidence.locator.format === 'pdf' && evidence.locator.page && evidenceSource.sha256 && <button
        type="button" className="button button-outlined" onClick={() => void withCurrentSources(() => setOriginal('page'))}>Preview cited page</button>}
      {evidence.figure_region?.bbox && evidenceSource.sha256 && <button type="button" className="button button-outlined"
        onClick={() => void withCurrentSources(() => setOriginal('figure'))}>Preview figure region</button>}
      {original && evidence.locator.page && <Suspense fallback={<p role="status">Opening PDF viewer…</p>}>
        <PdfPreview key={evidence.id} collectionId={collectionId} workspaceId={workspaceId} documentId={evidence.document_id}
          page={evidence.locator.page} locator={original === 'figure' ? evidence.figure_region : evidence.locator}
          checksum={evidenceSource.sha256} excerpt={evidence.excerpt}
          highlightDescription={original === 'figure' ? 'Highlighted image region from the indexed figure.' : undefined}
          title={evidenceSource.title} token={token} onClose={() => setOriginal(null)} />
      </Suspense>}
    </aside>}
    </div>
    {printText && createPortal(<div className="research-print"><pre>{printText}</pre></div>, document.body)}
  </div>;
}
