import { lazy, Suspense, useState, useEffect, useMemo, useRef, useLayoutEffect } from 'react';
import type { QueryRequest, QueryResponse, QueryError, CollectionSummary } from './types/query';
import type { GuestCollection } from './types/guest';
import {
  queryRegulatoryAssistant,
  probeHealth,
  fetchCollections,
  fetchGuestCollections,
} from './api/client';
import { AuthProvider, useAuth } from './context/AuthContext';
import { WorkspaceProvider, useWorkspace } from './context/WorkspaceContext';
import { Header, type NavTab } from './components/Header';
import { DisclosureBanner } from './components/DisclosureBanner';
import { QueryForm } from './components/QueryForm';
import { ResultsPanel } from './components/ResultsPanel';
import { DocumentScopePrompt } from './components/DocumentScopePrompt';
import { TechnicalInfoDrawer } from './components/TechnicalInfoDrawer';
import { LandingPage } from './components/LandingPage';
import { SourceCodeLink } from './components/SourceCodeLink';
import { AuthModal } from './components/AuthModal';
import { Icon } from './components/Icon';
import { followUpRequest, rememberQuestion, type ConversationTurn } from './researchSession';

const DashboardView = lazy(() => import('./components/DashboardView').then(module => ({ default: module.DashboardView })));
const CollectionsView = lazy(() => import('./components/CollectionsView').then(module => ({ default: module.CollectionsView })));
const QueryHistoryView = lazy(() => import('./components/QueryHistoryView').then(module => ({ default: module.QueryHistoryView })));
const WorkspaceSettingsView = lazy(() => import('./components/WorkspaceSettingsView').then(module => ({ default: module.WorkspaceSettingsView })));
const SessionSettingsView = lazy(() => import('./components/SessionSettingsView').then(module => ({ default: module.SessionSettingsView })));
const AdvancedResearch = lazy(() => import('./components/AdvancedResearch'));
const CreateWorkspaceDialog = lazy(() => import('./components/CreateWorkspaceDialog').then(module => ({ default: module.CreateWorkspaceDialog })));

function AssistantMain({ activeTab, setActiveTab }: { activeTab: NavTab; setActiveTab: (tab: NavTab) => void }) {
  const { token, isAuthenticated, isGuest, guestToken, refreshGuestStatus } = useAuth();
  const { activeWorkspaceId, workspaceCollections, isCollectionsLoading: isWsColsLoading,
    collectionsError: workspaceCollectionsError, refreshCollections } = useWorkspace();

  const [showCreateWorkspace, setShowCreateWorkspace] = useState(false);

  // Backend connection status
  const [apiStatus, setApiStatus] = useState<'checking' | 'connected' | 'disconnected'>('checking');
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [error, setError] = useState<QueryError | null>(null);
  const [response, setResponse] = useState<QueryResponse | null>(null);
  const [lastSubmittedRequest, setLastSubmittedRequest] = useState<QueryRequest | null>(null);
  const submittedFileCount = lastSubmittedRequest?.document_ids?.length || (lastSubmittedRequest?.document_id ? 1 : 0);
  const [displayedQuestion, setDisplayedQuestion] = useState('');
  const [turns, setTurns] = useState<ConversationTurn[]>([]);
  const [conversationTitle, setConversationTitle] = useState('');
  const [composerVersion, setComposerVersion] = useState(0);
  const [researchCapabilities, setResearchCapabilities] = useState({ enabled: false, experimental: false });
  const researchEnabled = researchCapabilities.enabled;
  const [showAdvancedResearch, setShowAdvancedResearch] = useState(false);
  const researchToken = isAuthenticated ? token : guestToken;
  useEffect(() => {
    if (activeTab !== 'research' || !researchToken) return;
    const controller = new AbortController();
    import('./api/research').then(api => api.fetchResearchStatus(controller.signal))
      .then(status => {
        if (!controller.signal.aborted) setResearchCapabilities({ enabled: status.enabled, experimental: !!status.experimental });
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [activeTab, researchToken]);

  // Collections state
  const [publicCollections, setPublicCollections] = useState<CollectionSummary[]>([]);
  const [guestCollections, setGuestCollections] = useState<GuestCollection[]>([]);
  const [guestCollectionsLoading, setGuestCollectionsLoading] = useState(false);
  const [guestCollectionsError, setGuestCollectionsError] = useState<string | null>(null);
  const [guestCatalogVersion, setGuestCatalogVersion] = useState(0);
  const [selectedCollectionId, selectCollection] = useState<string>('');
  const activeQuery = useRef<AbortController | null>(null);
  useLayoutEffect(() => () => { activeQuery.current?.abort(); }, []);
  function clearResearch({ resetComposer = true } = {}) {
    activeQuery.current?.abort();
    setResponse(null);
    setLastSubmittedRequest(null);
    setDisplayedQuestion('');
    setTurns([]);
    setConversationTitle('');
    setError(null);
    setIsLoading(false);
    if (resetComposer) setComposerVersion(version => version + 1);
  }
  function setSelectedCollectionId(id: string) {
    if (id === selectedCollectionId) return;
    clearResearch({ resetComposer: false });
    selectCollection(id);
  }
  const [isCollectionsLoading, setIsCollectionsLoading] = useState<boolean>(true);
  const [collectionsError, setCollectionsError] = useState<string | null>(null);

  // Auth modal triggered from anywhere
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<'login' | 'signup'>('login');

  const [healthAttempt, setHealthAttempt] = useState(0);
  const checkHealth = () => setHealthAttempt(attempt => attempt + 1);

  // Fetch guest collections when in guest mode
  useEffect(() => {
    let ignore = false;
    if (isGuest && guestToken) {
      setGuestCollectionsLoading(true);
      setGuestCollectionsError(null);
      fetchGuestCollections(guestToken)
        .then((cols) => {
          if (!ignore) setGuestCollections(cols);
        })
        .catch(() => {
          if (!ignore) setGuestCollectionsError('Couldn’t load your collections.');
        })
        .finally(() => {
          if (!ignore) setGuestCollectionsLoading(false);
        });
    } else {
      setGuestCollections([]);
      setGuestCollectionsLoading(false);
      setGuestCollectionsError(null);
    }
    return () => {
      ignore = true;
    };
  }, [isGuest, guestToken, guestCatalogVersion]);

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    const run = async () => {
      setApiStatus('checking');
      setIsCollectionsLoading(true);
      setCollectionsError(null);
      try {
        let result = await probeHealth(70_000, signal);
        if (!signal.aborted && !result.ok) {
          await new Promise(resolve => setTimeout(resolve, 4000));
          if (signal.aborted) return;
          result = await probeHealth(15_000, signal);
        }
        if (signal.aborted) return;
        setApiStatus(result.ok ? 'connected' : 'disconnected');
        if (!result.ok) throw new Error('The API is still unavailable. Retry to load the collections.');
        const collections = await fetchCollections(20_000, signal);
        if (!signal.aborted) setPublicCollections(collections);
      } catch (err) {
        if (!signal.aborted) setCollectionsError(err instanceof Error ? err.message : 'Failed to load collections.');
      } finally {
        if (!signal.aborted) setIsCollectionsLoading(false);
      }
    };
    void run();
    return () => controller.abort();
  }, [healthAttempt]);

  // Compute active collections based on session context
  const combinedCollections: CollectionSummary[] = useMemo(() => {
    if (isAuthenticated) {
      // Authenticated users strictly work with their workspace collections
      return workspaceCollections.map((wc) => ({
        collection_id: wc.id,
        name: wc.name,
        description: wc.description,
        policy_type: wc.policy_name,
        status: 'active',
        is_private: true,
      }));
    }
    if (isGuest) {
      return guestCollections.map((gc) => ({
        collection_id: gc.id,
        name: gc.name,
        description: gc.description,
        policy_type: 'general_static',
        status: 'active',
        is_private: true,
      }));
    }
    return publicCollections;
  }, [isAuthenticated, isGuest, workspaceCollections, guestCollections, publicCollections]);

  // Validate that selected collection still exists in combined collections
  useEffect(() => {
    if (combinedCollections.length > 0) {
      const exists = combinedCollections.some((c) => c.collection_id === selectedCollectionId);
      if (!exists) {
        setSelectedCollectionId(combinedCollections[0].collection_id);
      }
    } else {
      setSelectedCollectionId('');
    }
  }, [combinedCollections, selectedCollectionId]);

  // Query submission handler
  const handleQuerySubmit = async (input: QueryRequest, original = input.query, useContext = true) => {
    if (activeQuery.current && !activeQuery.current.signal.aborted) return;
    const request = useContext ? followUpRequest(input, turns.at(-1)) : input;
    const queryController = new AbortController();
    activeQuery.current = queryController;
    setIsLoading(true);
    setError(null);
    setResponse(null);
    setLastSubmittedRequest(request);
    setDisplayedQuestion(original);

    const authToken = token || guestToken;

    try {
      const res = await queryRegulatoryAssistant(request, authToken, undefined, queryController.signal);
      if (queryController.signal.aborted) return;
      setResponse(res);
      const turn = rememberQuestion(request, original);
      setTurns(previous => previous.at(-1)?.question === original
        ? [...previous.slice(0, -1), turn] : [...previous.slice(-5), turn]);
      setApiStatus('connected');

      // Record query history in guest session if in guest mode
      if (isGuest && guestToken) {
        try {
          await refreshGuestStatus();
        } catch { /* A failed status refresh does not change the answer. */ }
      }
    } catch (err: unknown) {
      if (queryController.signal.aborted) return;
      const queryErr = err as QueryError;
      setError(queryErr);
      if (queryErr.isNetworkError) {
        setApiStatus('disconnected');
      }
    } finally {
      if (activeQuery.current === queryController) activeQuery.current = null;
      if (!queryController.signal.aborted) setIsLoading(false);
    }
  };

  const handleRetry = () => {
    if (lastSubmittedRequest) {
      void handleQuerySubmit(lastSubmittedRequest, displayedQuestion, false);
    }
  };
  const handleCancel = () => {
    activeQuery.current?.abort();
    setIsLoading(false);
    setError({ message: 'Request canceled.' });
  };

  const handleReplayHistoryQuery = (queryText: string, collectionId: string, options: Record<string, unknown> = {}) => {
    if (!combinedCollections.some(collection => collection.collection_id === collectionId)) return;
    clearResearch();
    selectCollection(collectionId);
    setActiveTab('research');
    setShowAdvancedResearch(false);
    if (isGuest) {
      setDisplayedQuestion(queryText);
      return;
    }
    const documentIds: string[] = Array.isArray(options.document_ids)
      ? options.document_ids.filter((id): id is string => typeof id === 'string')
      : typeof options.document_id === 'string' ? [options.document_id] : [];
    void handleQuerySubmit({
      query: queryText,
      collection_id: collectionId,
      top_k: typeof options.top_k === 'number' ? options.top_k : undefined,
      include_superseded: options.include_superseded === true,
      document_ids: documentIds,
    }, queryText, false);
  };

  const handleSelectCollectionAndResearch = (collectionId: string) => {
    setSelectedCollectionId(collectionId);
    setActiveTab('research');
  };

  const handleOpenAuthModal = (mode: 'login' | 'signup') => {
    setAuthModalMode(mode);
    setIsAuthModalOpen(true);
  };

  const activeCollection =
    combinedCollections.find((c) => c.collection_id === selectedCollectionId) || null;

  // 1. PRODUCT ENTRY EXPERIENCE: If unauthenticated and NOT in guest mode, show the dedicated Landing Page!
  if (!isAuthenticated && !isGuest) {
    return (
      <>
        <LandingPage
          onOpenAuth={handleOpenAuthModal}
        />
        <AuthModal
          isOpen={isAuthModalOpen}
          onClose={() => setIsAuthModalOpen(false)}
          defaultMode={authModalMode}
        />
      </>
    );
  }

  // 2. ACTIVE APPLICATION: When authenticated or in active guest mode
  return (
    <div className="app-shell">
      {/* Header with connection indicator, workspace switcher, and user auth */}
      <Header
        apiStatus={apiStatus}
        selectedCollection={activeTab === 'research' ? activeCollection : null}
        activeTab={activeTab}
        onSelectTab={(tab) => {
          if (tab === 'workspace' && isGuest) {
            setActiveTab('session');
          } else {
            setActiveTab(tab);
          }
        }}
        onRetryHealth={checkHealth}
        onNewResearch={() => { clearResearch(); setShowAdvancedResearch(false); setActiveTab('research'); }}
        onCreateWorkspace={() => setShowCreateWorkspace(true)}
      />

      {/* Main Container */}
      <main id="main-content" tabIndex={-1} className="shell-main">
        <Suspense fallback={<p className="view-loading" role="status">Loading view…</p>}>
        {/* Tab 1: Dashboard View */}
        {activeTab === 'dashboard' && (
          <DashboardView
            collections={combinedCollections}
            onNavigate={(tab) => setActiveTab(tab)}
            onSelectCollectionAndResearch={handleSelectCollectionAndResearch}
            onOpenAuthModal={handleOpenAuthModal}
          />
        )}

        {/* Tab 2: Collections / My Documents View */}
        {activeTab === 'collections' && (
          <CollectionsView
            onPrivateDataRevoked={clearResearch}
            onGuestCollectionsChanged={() => setGuestCatalogVersion(version => version + 1)}
            onNavigateToResearch={handleSelectCollectionAndResearch}
            onOpenAuthModal={handleOpenAuthModal}
          />
        )}

        {/* Tab 3: Ask AI View */}
        {activeTab === 'research' && (
          <div className="research-workspace">
            <div className="research-heading">
              <h1>Research your documents</h1>
              <p>Ask a question, review the evidence, and follow citations back to the source.</p>
              {researchEnabled && researchToken && <div className="research-switch" role="group" aria-label="Research workspace">
                <button className="button" type="button" aria-pressed={!showAdvancedResearch}
                  onClick={() => { if (showAdvancedResearch) { clearResearch(); setShowAdvancedResearch(false); } }}>
                  Quick Ask
                </button>
                <button className="button" type="button" aria-pressed={showAdvancedResearch}
                  onClick={() => { if (!showAdvancedResearch) { clearResearch(); setShowAdvancedResearch(true); } }}>
                  Advanced research
                </button>
              </div>}
            </div>

            {showAdvancedResearch && researchEnabled && researchToken ? <Suspense fallback={<p role="status">Opening research…</p>}>
              <AdvancedResearch key={JSON.stringify([composerVersion, selectedCollectionId])} token={researchToken} workspaceId={activeWorkspaceId}
                experimental={researchCapabilities.experimental}
                collectionId={selectedCollectionId} collections={combinedCollections} selectCollection={setSelectedCollectionId} />
            </Suspense> : <>
            {/* Main Search and Configuration Form */}
            <QueryForm
              key={`composer-${composerVersion}`}
              isLoading={isLoading}
              onSubmit={request => void handleQuerySubmit(request)}
              collections={combinedCollections}
              selectedCollectionId={selectedCollectionId}
              onSelectCollection={(id) => setSelectedCollectionId(id)}
              isCollectionsLoading={isAuthenticated ? isWsColsLoading : isGuest ? guestCollectionsLoading : isCollectionsLoading}
              collectionsError={isAuthenticated ? workspaceCollectionsError : isGuest ? guestCollectionsError : collectionsError}
              onBrowseCollections={() => setActiveTab('collections')}
              onRetryCollections={isAuthenticated ? () => { void refreshCollections(); }
                : isGuest ? () => setGuestCatalogVersion(version => version + 1) : checkHealth}
              onCancel={handleCancel}
              initialQuery={displayedQuestion}
              initialTopK={lastSubmittedRequest?.top_k || 5}
              initialIncludeSuperseded={lastSubmittedRequest?.include_superseded || false}
              initialDocumentIds={lastSubmittedRequest?.document_ids
                ?? (lastSubmittedRequest?.document_id ? [lastSubmittedRequest.document_id] : [])}
              researchToken={isGuest || activeWorkspaceId ? researchToken : null}
              workspaceId={isGuest ? null : activeWorkspaceId}
            />

            {/* Results / Disposition Panel */}
            {turns.length > 0 && <details className="question-thread">
              <summary>{conversationTitle || 'Current conversation'} · {turns.length} {turns.length === 1 ? 'question' : 'questions'}</summary>
              <label className="field-label">Conversation title<input value={conversationTitle} maxLength={80}
                onChange={event => setConversationTitle(event.target.value)} placeholder="Current conversation" /></label>
              <ol>{turns.map((turn, index) => <li key={index}>{turn.question}</li>)}</ol>
            </details>}
            {lastSubmittedRequest && <div className="asked-question"><span>Your question</span><p>{displayedQuestion}</p>
              {submittedFileCount > 0 && <small>{submittedFileCount} selected {submittedFileCount === 1 ? 'file' : 'files'}</small>}
              {displayedQuestion !== lastSubmittedRequest.query && <small>Includes context from your previous question.</small>}
            </div>}
            {error?.code === 'document_scope_required' && lastSubmittedRequest?.collection_id && researchToken && (isGuest || activeWorkspaceId)
              ? <DocumentScopePrompt collectionId={lastSubmittedRequest.collection_id} workspaceId={isGuest ? null : activeWorkspaceId}
                  token={researchToken} onSelect={documentId => {
                    setComposerVersion(version => version + 1);
                    void handleQuerySubmit({ ...lastSubmittedRequest, document_id: undefined, document_ids: [documentId] }, displayedQuestion, false);
                  }} />
              : <ResultsPanel
              key={lastSubmittedRequest ? `answer-${JSON.stringify(lastSubmittedRequest)}` : `answer-${composerVersion}`}
              isLoading={isLoading}
              error={error}
              response={response}
              selectedCollection={activeCollection}
              onRetry={lastSubmittedRequest ? handleRetry : undefined}
              token={isAuthenticated ? token : guestToken}
              workspaceId={activeWorkspaceId}
            />}
            {response && !isLoading && <button type="button" className="button button-outlined"
              onClick={() => { const input = document.getElementById('query-input'); if (input instanceof HTMLTextAreaElement) { input.focus(); input.select(); } }}>
              Ask a follow-up <Icon name="arrow" size={15} />
            </button>}
            </>}

            {/* Mechanical vs Legal Technical Validation Explainer */}
            {activeCollection?.policy_type === 'sebi_cscrf_strict' && <div className="space-y-3"><DisclosureBanner selectedCollection={activeCollection} /><TechnicalInfoDrawer selectedCollection={activeCollection} /></div>}
          </div>
        )}

        {/* Tab 4: Research History View */}
        {activeTab === 'history' && (
          <QueryHistoryView
            workspaceId={activeWorkspaceId}
            collections={combinedCollections}
            onReplayQuery={handleReplayHistoryQuery}
            onOpenAuthModal={handleOpenAuthModal}
          />
        )}

        {/* Tab 5: Workspace Settings View (Registered Users Only) */}
        {activeTab === 'workspace' && !isGuest && (
          <WorkspaceSettingsView onOpenAuthModal={handleOpenAuthModal} onCreateWorkspace={() => setShowCreateWorkspace(true)} />
        )}

        {/* Tab 6: Session Settings / Account Settings View */}
        {activeTab === 'session' && (
          <>
            <SessionSettingsView
              onOpenAuthModal={handleOpenAuthModal}
              onSessionEnded={() => setActiveTab('dashboard')}
            />
            <div className="settings-licenses max-w-4xl mx-auto"><SourceCodeLink /></div>
          </>
        )}
        </Suspense>
      </main>

      {isAuthenticated && showCreateWorkspace && (
        <Suspense fallback={<p className="view-loading" role="status">Opening workspace form…</p>}>
          <CreateWorkspaceDialog onClose={() => setShowCreateWorkspace(false)} onCreated={() => {
            setShowCreateWorkspace(false);
            setActiveTab('workspace');
            window.scrollTo(0, 0);
          }} />
        </Suspense>
      )}

      {/* Global Auth Modal */}
      <AuthModal
        isOpen={isAuthModalOpen}
        onClose={() => setIsAuthModalOpen(false)}
        defaultMode={authModalMode}
      />
    </div>
  );
}

function PrivateSession() {
  const { user, guestSession } = useAuth();
  return <SessionNavigation key={JSON.stringify([user?.id, guestSession?.session_id])} />;
}

function SessionNavigation() {
  const { activeWorkspaceId } = useWorkspace();
  const [activeTab, setActiveTab] = useState<NavTab>('dashboard');
  return <AssistantMain key={activeWorkspaceId} activeTab={activeTab} setActiveTab={setActiveTab} />;
}

export default function App() {
  return (
    <AuthProvider>
      <WorkspaceProvider>
        <PrivateSession />
      </WorkspaceProvider>
    </AuthProvider>
  );
}
