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
  onReplayQuery: (queryText: string, collectionId: string) => void;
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
  const [selectedDetail, setSelectedDetail] = useState<QueryHistoryDetail | null>(null);
  const [isDetailLoading, setIsDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const detailRequest = useRef<AbortController | null>(null);
  const listRequest = useRef<AbortController | null>(null);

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
          answer_preview: item.answer_text,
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
    };
  }, [isAuthenticated, token, isGuest, guestToken, workspaceId]);

  const handleInspectDetail = async (item: HistoryItem) => {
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
    detailRequest.current?.abort();
    const controller = new AbortController();
    detailRequest.current = controller;
    setSelectedDetail(null);
    setIsDetailLoading(true);
    setDetailError(null);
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

  const filteredItems = historyItems.filter((item) => {
    if (historyCollection && item.collection_id !== historyCollection) return false;
    if (!searchFilter.trim()) return true;
    const q = searchFilter.toLowerCase();
    return (
      item.query_text.toLowerCase().includes(q) ||
      collectionName(item.collection_id).toLowerCase().includes(q) ||
      item.disposition.toLowerCase().includes(q)
    );
  });

  return (
    <div className="management-view space-y-6">
      {/* Header section */}
      <section className="border-b border-slate-800/80 pb-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="page-heading">
              {isGuest ? 'Guest research history' : 'Research history'}
            </h1>
            <p className="text-sm text-slate-300 mt-1 max-w-3xl leading-relaxed">
              Reopen a saved answer or run its question again against the current collection.
            </p>
          </div>

          {(isAuthenticated || isGuest) && (
            <button
              onClick={loadHistory}
              disabled={isLoading}
              className="px-3.5 py-1.5 bg-slate-800/90 hover:bg-slate-700 text-slate-200 text-xs font-medium rounded-lg transition border border-slate-700 cursor-pointer flex items-center gap-1.5 self-start sm:self-auto shrink-0"
            >
              <Icon name="refresh" size={16} />
              <span>Refresh history</span>
            </button>
          )}
        </div>
      </section>

      {/* Guest Mode Notice */}
      {isGuest && (
        <div className="rounded-xl border border-amber-800/80 bg-amber-950/40 p-4 space-y-1">
          <div className="flex items-center gap-2 text-xs font-semibold text-amber-300">
            <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
            <span>Temporary history</span>
          </div>
          <p className="text-xs text-slate-300 leading-relaxed">
            Guest history is available only while this session is active.
          </p>
        </div>
      )}

      {/* Unauthenticated Prompt */}
      {!isAuthenticated && !isGuest && (
        <div className="rounded-xl border border-cyan-900/60 bg-gradient-to-r from-cyan-950/30 via-slate-900/40 to-slate-950 p-6 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
          <div className="space-y-1">
            <h3 className="text-sm font-semibold text-cyan-300 flex items-center gap-2">
              <span>🔒</span>
              <span>Sign In Required for Persistent Query History</span>
            </h3>
            <p className="text-xs text-slate-400">
              In anonymous mode, queries are not recorded. Sign in or continue as guest to maintain an active research ledger.
            </p>
          </div>
          {onOpenAuthModal && (
            <div className="flex items-center gap-2 shrink-0">
              <button
                onClick={() => onOpenAuthModal('login')}
                className="px-3.5 py-1.5 text-xs font-medium text-slate-300 hover:text-white bg-slate-800 hover:bg-slate-700 rounded-lg transition border border-slate-700 cursor-pointer"
              >
                Sign In
              </button>
              <button
                onClick={() => onOpenAuthModal('signup')}
                className="px-3.5 py-1.5 text-xs font-semibold text-slate-950 bg-gradient-to-r from-teal-400 to-cyan-500 hover:from-teal-300 hover:to-cyan-400 rounded-lg transition shadow-sm cursor-pointer"
              >
                Sign Up
              </button>
            </div>
          )}
        </div>
      )}

      {/* Main Ledger Content */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
        {/* Left Column: Filterable History List (7 cols) */}
        <div className="lg:col-span-7 space-y-4">
          {/* Search Filter Bar */}
          <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-2.5">
            <div className="relative flex-1">
              <input
                aria-label="Filter research history"
                type="text"
                value={searchFilter}
                onChange={(e) => setSearchFilter(e.target.value)}
                placeholder="Filter by question, collection, or disposition..."
                className="w-full px-3.5 py-2 pl-9 bg-slate-900/80 border border-slate-800 rounded-xl text-xs text-white placeholder-slate-500 focus:border-cyan-500 focus:outline-none transition"
              />
              <span className="absolute left-3 top-2.5 text-slate-500"><Icon name="search" size={15} /></span>
            </div>
            {collections.length > 1 && <label className="field-label">History collection
              <select value={historyCollection} onChange={event => {
                detailRequest.current?.abort();
                setSelectedDetail(null);
                setIsDetailLoading(false);
                setHistoryCollection(event.target.value);
              }}>
                <option value="">All collections</option>
                {collections.map(collection => <option key={collection.collection_id} value={collection.collection_id}>{collection.name}</option>)}
              </select>
            </label>}
            <span className="text-xs text-slate-400 shrink-0" role="status">
              {filteredItems.length} of {totalCount} records
            </span>
          </div>

          {error && (
            <div role="alert" className="p-3 bg-rose-950/60 border border-rose-800/80 rounded-xl text-xs text-rose-300">
              {error}
            </div>
          )}

          {isLoading ? (
            <div role="status" className="p-12 text-center text-slate-400 text-xs">
              Loading research history...
            </div>
          ) : filteredItems.length === 0 ? (
            <div className="p-12 text-center rounded-2xl border border-dashed border-slate-800 text-xs text-slate-400 space-y-2">
              <div className="text-2xl">📜</div>
              <p className="font-semibold text-slate-300">No Query History Records Found</p>
              <p className="text-slate-500 max-w-sm mx-auto">
                {searchFilter || historyCollection
                  ? 'No past inquiries matched your search criteria.'
                  : 'Ask a question from AI Research to start your history.'}
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {filteredItems.map((item) => {
                const isSelected = selectedDetail?.id === item.id;
                const isAbstention = item.disposition.toLowerCase().includes('abstention');
                const isVerified = item.disposition.toLowerCase().includes('verified');

                return (
                  <div
                    key={item.id}
                    className={`p-4 rounded-xl border transition cursor-pointer flex flex-col justify-between gap-3 ${
                      isSelected
                        ? 'bg-slate-900 border-cyan-500/80 shadow-lg shadow-cyan-950/20'
                        : 'bg-slate-900/50 border-slate-800/80 hover:border-slate-700 hover:bg-slate-900/80'
                    }`}
                  >
                    <div>
                      <div className="flex items-start justify-between gap-3 mb-1.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="px-2 py-0.5 rounded text-[10px] font-mono text-cyan-400 bg-cyan-950/80 border border-cyan-800/60">
                            {collectionName(item.collection_id)}
                          </span>
                          <span
                            className={`px-2 py-0.5 rounded text-[10px] font-semibold uppercase tracking-wider border ${
                              isVerified
                                ? 'bg-emerald-950/80 text-emerald-300 border-emerald-800/60'
                                : isAbstention
                                ? 'bg-amber-950/80 text-amber-300 border-amber-800/60'
                                : 'bg-slate-800 text-slate-300 border-slate-700'
                            }`}
                          >
                            {item.disposition.replace(/_/g, ' ')}
                          </span>
                        </div>
                        <span className="text-[11px] text-slate-500 font-mono shrink-0">
                          {new Date(item.created_at).toLocaleTimeString([], {
                            hour: '2-digit',
                            minute: '2-digit',
                          })}
                        </span>
                      </div>

                      <h3 className="text-sm font-semibold text-slate-100 leading-snug">
                        <button type="button" className="history-record" onClick={() => { void handleInspectDetail(item); }}>{item.query_text}</button>
                      </h3>

                      {item.answer_preview && (
                        <p className="text-xs text-slate-400 mt-2 line-clamp-2 leading-relaxed">
                          {historyText(item.answer_preview, item.collection_id).slice(0, 120)}
                        </p>
                      )}
                    </div>

                    <div className="pt-2.5 border-t border-slate-800/80 flex items-center justify-between text-xs text-slate-400">
                      <span>
                        {(item.citation_count ?? item.verified_excerpts_count) > 0
                          ? `📑 ${item.citation_count ?? item.verified_excerpts_count} verified citation(s)`
                          : 'Zero verified citations'}
                      </span>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onReplayQuery(item.query_text, item.collection_id);
                        }}
                        className="px-2 py-1 bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white rounded text-[11px] font-medium transition cursor-pointer flex items-center gap-1 border border-slate-700"
                        title="Replay query in Ask AI"
                      >
                        <span>Replay</span>
                        <span>&rarr;</span>
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Right Column: Selected Record Detail & Evidence Inspector (5 cols) */}
        <div className="lg:col-span-5">
          <div className="bg-slate-900/60 border border-slate-800 rounded-2xl p-5 sticky top-24 space-y-4">
            <h3 className="text-sm font-semibold text-white flex items-center gap-2 pb-3 border-b border-slate-800">
              <span>🔍</span>
              <span>Evidence &amp; Citation Inspector</span>
            </h3>

            {detailError && (
              <div className="p-3 bg-rose-950/60 border border-rose-800/80 rounded-lg text-xs text-rose-300">
                {detailError}
              </div>
            )}

            {isDetailLoading ? (
              <div className="p-8 text-center text-xs text-slate-400 animate-pulse">
                Loading query details...
              </div>
            ) : !selectedDetail ? (
              <div className="p-8 text-center text-xs text-slate-400 space-y-1">
                <p className="font-semibold text-slate-300">Select a question</p>
                <p className="text-slate-500">
                  Open a question to read its saved answer and citation references.
                </p>
              </div>
            ) : (
              <div className="space-y-4 text-xs">
                <div>
                  <label className="text-[11px] font-medium text-slate-400 uppercase tracking-wider block">
                    Query Inquired
                  </label>
                  <p className="mt-1 font-semibold text-slate-200 bg-slate-950/80 p-3 rounded-xl border border-slate-800/80 leading-relaxed">
                    {selectedDetail.query_text}
                  </p>
                </div>

                <div className="grid grid-cols-2 gap-3 text-slate-300">
                  <div className="bg-slate-950/50 p-2.5 rounded-lg border border-slate-800/80">
                    <span className="text-[10px] text-slate-500 uppercase block">Collection</span>
                    <span className="font-semibold">{collectionName(selectedDetail.collection_id)}</span>
                  </div>
                  <div className="bg-slate-950/50 p-2.5 rounded-lg border border-slate-800/80">
                    <span className="text-[10px] text-slate-500 uppercase block">Disposition</span>
                    <span className="font-mono text-teal-400 font-semibold truncate block">
                      {selectedDetail.disposition}
                    </span>
                  </div>
                </div>

                {(selectedDetail.answer_text || selectedDetail.summary_narrative) && <section className="history-answer">
                  <h4>Saved answer</h4><ResearchText text={historyText(selectedDetail.answer_text || selectedDetail.summary_narrative || '', selectedDetail.collection_id)} />
                </section>}
                {selectedDetail.claim_citations.length > 0 && <section className="history-answer">
                  <h4>Saved claim citations</h4>
                  <ul>{selectedDetail.claim_citations.map((claim, index) =>
                    typeof claim.claim_text === 'string' ? <li key={index}>{claim.claim_text}</li> : null)}</ul>
                  <p>Run the question again to inspect current source excerpts.</p>
                </section>}
                <button
                  disabled={isAuthenticated && !workspaceCollections.some(collection => collection.id === selectedDetail.collection_id)}
                  onClick={() => onReplayQuery(selectedDetail.query_text, selectedDetail.collection_id)}
                  className="w-full py-2 bg-gradient-to-r from-teal-500 to-cyan-600 hover:from-teal-400 hover:to-cyan-500 text-slate-950 font-bold rounded-xl transition shadow cursor-pointer flex items-center justify-center gap-1.5"
                >
                  <span>Run question again</span>
                  <span>&rarr;</span>
                </button>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
