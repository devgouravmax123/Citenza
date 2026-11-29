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
import { TechnicalInfoDrawer } from './components/TechnicalInfoDrawer';
import { LandingPage } from './components/LandingPage';
import { AuthModal } from './components/AuthModal';
import { Icon } from './components/Icon';

const DashboardView = lazy(() => import('./components/DashboardView').then(module => ({ default: module.DashboardView })));
const CollectionsView = lazy(() => import('./components/CollectionsView').then(module => ({ default: module.CollectionsView })));
const QueryHistoryView = lazy(() => import('./components/QueryHistoryView').then(module => ({ default: module.QueryHistoryView })));
const WorkspaceSettingsView = lazy(() => import('./components/WorkspaceSettingsView').then(module => ({ default: module.WorkspaceSettingsView })));
const SessionSettingsView = lazy(() => import('./components/SessionSettingsView').then(module => ({ default: module.SessionSettingsView })));
const AdvancedResearch = lazy(() => import('./components/AdvancedResearch'));

function AssistantMain() {
  const { token, isAuthenticated, isGuest, guestToken, refreshGuestStatus } = useAuth();
  const { activeWorkspaceId, workspaceCollections, isCollectionsLoading: isWsColsLoading,
    collectionsError: workspaceCollectionsError, refreshCollections } = useWorkspace();

  // Active view tab
  const [activeTab, setActiveTab] = useState<NavTab>('dashboard');

  // Backend connection status
  const [apiStatus, setApiStatus] = useState<'checking' | 'connected' | 'disconnected'>('checking');
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [error, setError] = useState<QueryError | null>(null);
  const [response, setResponse] = useState<QueryResponse | null>(null);
  const [lastSubmittedRequest, setLastSubmittedRequest] = useState<QueryRequest | null>(null);
  const [composerVersion, setComposerVersion] = useState(0);
  const [researchEnabled, setResearchEnabled] = useState(false);
  const [showAdvancedResearch, setShowAdvancedResearch] = useState(false);
  const researchToken = isAuthenticated ? token : guestToken;
  useEffect(() => {
    if (activeTab !== 'research' || !researchToken) return;
    const controller = new AbortController();
    import('./api/research').then(api => api.fetchResearchStatus(controller.signal))
      .then(status => { if (!controller.signal.aborted) setResearchEnabled(status.enabled); })
      .catch(() => undefined);
    return () => controller.abort();
  }, [activeTab, researchToken]);

  // Collections state
  const [publicCollections, setPublicCollections] = useState<CollectionSummary[]>([]);
  const [guestCollections, setGuestCollections] = useState<GuestCollection[]>([]);
  const [guestCatalogVersion, setGuestCatalogVersion] = useState(0);
  const [selectedCollectionId, selectCollection] = useState<string>('');
  const activeQuery = useRef<AbortController | null>(null);
  useLayoutEffect(() => () => { activeQuery.current?.abort(); }, []);
  function clearResearch() {
    activeQuery.current?.abort();
    setResponse(null);
    setLastSubmittedRequest(null);
    setError(null);
    setIsLoading(false);
    setComposerVersion(version => version + 1);
  }
  function setSelectedCollectionId(id: string) {
    if (id === selectedCollectionId) return;
    clearResearch();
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
      fetchGuestCollections(guestToken)
        .then((cols) => {
          if (!ignore) setGuestCollections(cols);
        })
        .catch(() => {
          if (!ignore) setGuestCollections([]);
        });
    } else {
      setGuestCollections([]);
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
  const handleQuerySubmit = async (request: QueryRequest) => {
    activeQuery.current?.abort();
    const queryController = new AbortController();
    activeQuery.current = queryController;
    setIsLoading(true);
    setError(null);
    setResponse(null);
    setLastSubmittedRequest(request);

    const authToken = token || guestToken;

    try {
      const res = await queryRegulatoryAssistant(request, authToken, undefined, queryController.signal);
      if (queryController.signal.aborted) return;
      setResponse(res);
      setApiStatus('connected');

      // Record query history in guest session if in guest mode
      if (isGuest && guestToken) {
        try {
          await refreshGuestStatus();
        } catch (recErr) {
          console.warn('Failed to record guest query history:', recErr);
        }
      }
    } catch (err: unknown) {
      if (queryController.signal.aborted) return;
      const queryErr = err as QueryError;
      setError(queryErr);
      if (queryErr.isNetworkError) {
        setApiStatus('disconnected');
      }
    } finally {
      if (!queryController.signal.aborted) setIsLoading(false);
    }
  };

  const handleRetry = () => {
    if (lastSubmittedRequest) {
      handleQuerySubmit(lastSubmittedRequest);
    }
  };
  const handleCancel = () => {
    activeQuery.current?.abort();
    setIsLoading(false);
    setError({ message: 'Request canceled.' });
  };

  const handleReplayHistoryQuery = (queryText: string, collectionId: string) => {
    if (!combinedCollections.some(collection => collection.collection_id === collectionId)) return;
    setSelectedCollectionId(collectionId);
    setActiveTab('research');
    handleQuerySubmit({
      query: queryText,
      collection_id: collectionId,
    });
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
        onNewResearch={() => { clearResearch(); setActiveTab('research'); }}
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
              <span className="research-mark"><Icon name="search" size={23} /></span>
              <h1>Research your documents</h1>
              <p>Ask a question about the selected collection and follow citations back to the source.</p>
              {researchEnabled && researchToken && <button className="button button-outlined" type="button"
                aria-pressed={showAdvancedResearch}
                onClick={() => { clearResearch(); setShowAdvancedResearch(!showAdvancedResearch); }}>
                {showAdvancedResearch ? 'Back to questions' : 'Advanced research'}
              </button>}
            </div>

            {showAdvancedResearch && researchEnabled && researchToken ? <Suspense fallback={<p role="status">Opening research…</p>}>
              <AdvancedResearch key={composerVersion} token={researchToken} workspaceId={activeWorkspaceId}
                collectionId={selectedCollectionId} collections={combinedCollections} selectCollection={setSelectedCollectionId} />
            </Suspense> : <>
            {/* Main Search and Configuration Form */}
            <QueryForm
              key={composerVersion}
              isLoading={isLoading}
              onSubmit={handleQuerySubmit}
              collections={combinedCollections}
              selectedCollectionId={selectedCollectionId}
              onSelectCollection={(id) => setSelectedCollectionId(id)}
              isCollectionsLoading={isAuthenticated ? isWsColsLoading : isCollectionsLoading}
              collectionsError={isAuthenticated ? workspaceCollectionsError : collectionsError}
              onBrowseCollections={() => setActiveTab('collections')}
              onRetryCollections={isAuthenticated ? () => { void refreshCollections(); } : checkHealth}
              onCancel={handleCancel}
              initialQuery={lastSubmittedRequest?.query || ''}
              initialTopK={lastSubmittedRequest?.top_k || 5}
              initialIncludeSuperseded={lastSubmittedRequest?.include_superseded || false}
            />

            {/* Results / Disposition Panel */}
            {lastSubmittedRequest && response && <div className="asked-question"><span>Question</span><p>{lastSubmittedRequest.query}</p></div>}
            <ResultsPanel
              key={lastSubmittedRequest ? JSON.stringify(lastSubmittedRequest) : composerVersion}
              isLoading={isLoading}
              error={error}
              response={response}
              selectedCollection={activeCollection}
              onRetry={lastSubmittedRequest ? handleRetry : undefined}
              token={isAuthenticated ? token : guestToken}
              workspaceId={activeWorkspaceId}
            />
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
          <WorkspaceSettingsView onOpenAuthModal={handleOpenAuthModal} />
        )}

        {/* Tab 6: Session Settings / Account Settings View */}
        {activeTab === 'session' && (
          <SessionSettingsView
            onOpenAuthModal={handleOpenAuthModal}
            onSessionEnded={() => setActiveTab('dashboard')}
          />
        )}
        </Suspense>
      </main>

      {/* Global Auth Modal */}
      <AuthModal
        isOpen={isAuthModalOpen}
        onClose={() => setIsAuthModalOpen(false)}
        defaultMode={authModalMode}
      />

      {/* Footer */}
    </div>
  );
}

function PrivateSession() {
  const { user, guestSession } = useAuth();
  const { activeWorkspaceId } = useWorkspace();
  return <AssistantMain key={JSON.stringify([user?.id, guestSession?.session_id, activeWorkspaceId])} />;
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
