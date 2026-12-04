import { useState, useEffect, useRef } from 'react';
import { useAuth } from '../context/AuthContext';
import { fetchQueryHistory, fetchQueryHistoryDetail, fetchGuestHistory } from '../api/client';
import type { QueryHistoryItem, QueryHistoryDetail } from '../types/history';
import { ResearchText } from './ResearchText';
import { useWorkspace } from '../context/WorkspaceContext';
import { Icon } from './Icon';

interface QueryHistoryViewProps {
  workspaceId?: string | null;
  collections?: { collection_id: string; name: string }[];
  onReplayQuery: (queryText: string, collectionId: string, options?: Record<string, unknown>) => void;
  onOpenAuthModal?: (mode: 'login' | 'signup') => void;
}

type HistoryItem = QueryHistoryItem & { guestAnswer?: string | null };

export function QueryHistoryView({
  workspaceId,
  collections = [],
  onReplayQuery,
  onOpenAuthModal,
}: QueryHistoryViewProps) {
  const { token, isAuthenticated, isGuest, guestToken } = useAuth();
  const { workspaceCollections } = useWorkspace();

  const [historyItems, setHistoryItems] = useState<HistoryItem[]>([]);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // Search filter
  const [searchFilter, setSearchFilter] = useState('');
  const [historyCollection, setHistoryCollection] = useState('');

  // Selected detail state
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<QueryHistoryDetail | null>(null);
  const [isDetailLoading, setIsDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [replaying, setReplaying] = useState(false);
  const detailRequest = useRef<AbortController | null>(null);
  const listRequest = useRef<AbortController | null>(null);
  const replayRequest = useRef<AbortController | null>(null);

  const loadHistory = async () => {
    listRequest.current?.abort();
    const controller = new AbortController();
    listRequest.current = controller;
    setIsLoading(true);
    setError(null);

    try {
      if (isGuest && guestToken) {
        const res = await fetchGuestHistory(guestToken, controller.signal);
        if (controller.signal.aborted) return;
        const mappedItems: HistoryItem[] = res.items.map((item) => ({
          id: item.id,
          workspace_id: 'guest',
          collection_id: item.collection_id,
          query_text: item.query_text,
          disposition: item.disposition,
          verified_excerpts_count: item.citations_count,
          technical_validation_passed: true,
          created_at: item.created_at,
          guestAnswer: item.answer_text,
          citation_count: item.citations_count,
        }));
        setHistoryItems(mappedItems);
        setTotalCount(res.total);
      } else if (isAuthenticated && token && workspaceId) {
        const res = await fetchQueryHistory(token, { limit: 50, workspaceId }, controller.signal);
        if (controller.signal.aborted) return;
        setHistoryItems(res.items.filter(item => item.workspace_id === workspaceId));
        setTotalCount(res.total);
      }
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : 'Failed to load query history.');
    } finally {
      if (!controller.signal.aborted) setIsLoading(false);
    }
  };

  useEffect(() => {
    if ((isAuthenticated && token && workspaceId) || (isGuest && guestToken)) {
      loadHistory();
    } else {
      setHistoryItems([]);
      setTotalCount(0);
      setSelectedDetail(null);
    }
    return () => {
      listRequest.current?.abort();
      detailRequest.current?.abort();
      replayRequest.current?.abort();
    };
  }, [isAuthenticated, token, isGuest, guestToken, workspaceId]);

  const handleReplay = async (item: HistoryItem) => {
    if (isGuest) {
      onReplayQuery(item.query_text, item.collection_id);
      return;
    }
    if (!token || !workspaceId || item.workspace_id !== workspaceId || replaying) return;
    const controller = new AbortController();
    replayRequest.current = controller;
    setReplaying(true);
    setError(null);
    try {
      const detail = await fetchQueryHistoryDetail(item.id, token, controller.signal);
      if (!controller.signal.aborted && detail.workspace_id === workspaceId) {
        onReplayQuery(detail.query_text, detail.collection_id, detail.query_options);
      }
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : 'Couldn’t reopen the saved question.');
    } finally {
      if (replayRequest.current === controller) setReplaying(false);
    }
  };

  const handleInspectDetail = async (item: HistoryItem) => {
    detailRequest.current?.abort();
    setSelectedDetail(null);
    setIsDetailLoading(false);
    setDetailError(null);
    setExpandedId(expandedId === item.id ? null : item.id);
    if (expandedId === item.id) return;
    if (isGuest) {
      setSelectedDetail({
        id: item.id,
        workspace_id: 'guest',
        collection_id: item.collection_id,
        query_text: item.query_text,
        disposition: item.disposition,
        verified_excerpts_count: item.verified_excerpts_count,
        technical_validation_passed: item.technical_validation_passed,
        created_at: item.created_at,
        query_options: {},
        answer_text: item.guestAnswer || null,
        claim_citations: [],
      });
      return;
    }

    if (!token || !workspaceId || item.workspace_id !== workspaceId) return;
    const controller = new AbortController();
    detailRequest.current = controller;
    setIsDetailLoading(true);
    try {
      const detail = await fetchQueryHistoryDetail(item.id, token, controller.signal);
      if (!controller.signal.aborted && detail.workspace_id === workspaceId) setSelectedDetail(detail);
    } catch (err) {
      if (!controller.signal.aborted) setDetailError(err instanceof Error ? err.message : 'Failed to load query record details.');
    } finally {
      if (!controller.signal.aborted) setIsDetailLoading(false);
    }
  };

  const collectionName = (id: string) => collections.find(collection => collection.collection_id === id)?.name
    || workspaceCollections.find(collection => collection.id === id)?.name || 'Collection';

  const historyText = (text: string, id: string) => text.replaceAll(` (${id})`, '').replaceAll(`'${id}'`, `'${collectionName(id)}'`);

  const search = searchFilter.trim().toLowerCase();
  const statusSearch = search.replaceAll('_', ' ');
  const filteredItems = historyItems.filter((item) => {
    if (historyCollection && item.collection_id !== historyCollection) return false;
    return (
      !search ||
      item.query_text.toLowerCase().includes(search) ||
      collectionName(item.collection_id).toLowerCase().includes(search) ||
      item.disposition.toLowerCase().replaceAll('_', ' ').includes(statusSearch)
    );
  });

  const activeCollections = isAuthenticated ? workspaceCollections.map(collection => collection.id)
    : collections.map(collection => collection.collection_id);

  return (
    <div className="management-view history-view">
      <header className="view-heading">
        <div>
          <h1 className="page-heading">{isGuest ? 'Guest research history' : 'Research history'}</h1>
          <p className="page-description">Reopen a saved answer or run its question again.</p>
        </div>
        {(isAuthenticated || isGuest) && <button type="button" onClick={loadHistory}
          disabled={isLoading} className="button button-outlined">
          <Icon name="refresh" size={16} /> Refresh history
        </button>}
      </header>

      {isGuest && <p className="form-note">Guest history is available while this session is active.</p>}
      {!isAuthenticated && !isGuest ? (
        <div className="library-empty">
          <Icon name="lock" size={20} />
          <h2>Sign In Required for Persistent Query History</h2>
          {onOpenAuthModal && <button type="button" className="button button-primary" onClick={() => onOpenAuthModal('login')}>Sign in</button>}
        </div>
      ) : (
        <>
          <div className="history-toolbar">
            <label className="field-label">Search history
              <input type="search" aria-label="Filter research history" value={searchFilter}
                onChange={event => setSearchFilter(event.target.value)} placeholder="Search questions, collections, or status" />
            </label>
            {collections.length > 1 && <label className="field-label">History collection
              <select value={historyCollection} onChange={event => {
                detailRequest.current?.abort();
                setExpandedId(null);
                setSelectedDetail(null);
                setIsDetailLoading(false);
                setDetailError(null);
                setHistoryCollection(event.target.value);
              }}>
                <option value="">All collections</option>
                {collections.map(collection => <option key={collection.collection_id} value={collection.collection_id}>{collection.name}</option>)}
              </select>
            </label>}
            <span className="form-note history-count" role="status">{filteredItems.length} of {totalCount} records</span>
          </div>

          {error && <p role="alert" className="inline-error">{error}</p>}
          {isLoading ? <p role="status" className="form-note">Loading research history…</p>
            : !filteredItems.length ? <div className="library-empty">
              <Icon name="history" size={26} />
              <h2>{searchFilter || historyCollection ? 'No matching questions' : 'No research history yet'}</h2>
              <p>{searchFilter || historyCollection ? 'Try another search or collection.' : 'Your questions will appear here after you use AI Research.'}</p>
            </div>
            : <ul className="history-list">{filteredItems.map(item => {
              const expanded = expandedId === item.id;
              const citations = item.citation_count ?? item.verified_excerpts_count;
              const canReplay = activeCollections.includes(item.collection_id);
              return (
                <li key={item.id} className="history-item">
                  <div className="history-item-row">
                    <button type="button" className="history-record" aria-expanded={expanded}
                      aria-controls={expanded ? `history-answer-${item.id}` : undefined}
                      onClick={() => { void handleInspectDetail(item); }}>
                      <Icon name="down" size={16} />
                      <span>
                        <strong>{item.query_text}</strong>
                        <span className="history-meta">
                          <span>{collectionName(item.collection_id)}</span>
                          <span>{item.disposition.replaceAll('_', ' ').toLowerCase()}</span>
                          <span>{citations} {citations === 1 ? 'citation' : 'citations'}</span>
                        </span>
                      </span>
                    </button>
                    <div className="history-item-actions">
                      <time dateTime={item.created_at}>
                        {new Date(item.created_at).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}
                      </time>
                      <button type="button" className="button button-outlined" disabled={!canReplay || replaying}
                        title={canReplay ? undefined : 'Collection unavailable'}
                        onClick={() => void handleReplay(item)}>{isGuest ? 'Open question' : 'Replay'} <Icon name="arrow" size={15} /></button>
                    </div>
                  </div>
                  {expanded && <div className="history-detail" id={`history-answer-${item.id}`}>
                    {isDetailLoading && <p role="status" className="form-note">Loading saved answer…</p>}
                    {detailError && <p role="alert" className="inline-error">{detailError}</p>}
                    {selectedDetail?.id === item.id && <>
                      <h2>Saved answer</h2>
                      {selectedDetail.answer_text || selectedDetail.summary_narrative
                        ? <ResearchText text={historyText(selectedDetail.answer_text || selectedDetail.summary_narrative || '', item.collection_id)} />
                        : <p className="form-note">No answer was saved for this question.</p>}
                      {selectedDetail.claim_citations.length > 0 && <details className="saved-citations">
                        <summary>Saved claim citations</summary>
                        <ul>{selectedDetail.claim_citations.map((claim, index) =>
                          typeof claim.claim_text === 'string' ? <li key={index}>{claim.claim_text}</li> : null)}</ul>
                      </details>}
                    </>}
                  </div>}
                </li>
              );
            })}</ul>}
        </>
      )}
    </div>
  );
}
