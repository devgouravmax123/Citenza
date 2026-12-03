import { createContext, useContext, useState, useEffect, useCallback, useRef, type ReactNode } from 'react';
import type {
  Workspace,
  WorkspaceCreateInput,
  WorkspaceCollection,
  WorkspaceCollectionCreateInput,
} from '../types/workspace';
import {
  fetchWorkspaces,
  createWorkspace,
  fetchWorkspaceCollections,
  createWorkspaceCollection,
  deleteWorkspaceCollection,
} from '../api/client';
import { useAuth } from './AuthContext';

const ACTIVE_WS_STORAGE_KEY = 'citenza_active_workspace_id';
const LEGACY_ACTIVE_WS_STORAGE_KEY = 'sebi_rag_active_workspace_id';

interface WorkspaceContextValue {
  workspaces: Workspace[];
  activeWorkspace: Workspace | null;
  activeWorkspaceId: string | null;
  isWorkspacesLoading: boolean;
  workspacesError: string | null;
  selectWorkspace: (id: string) => void;
  createNewWorkspace: (input: WorkspaceCreateInput) => Promise<Workspace>;
  refreshWorkspaces: () => Promise<void>;
  workspaceCollections: WorkspaceCollection[];
  isCollectionsLoading: boolean;
  collectionsError: string | null;
  createNewCollection: (input: Omit<WorkspaceCollectionCreateInput, 'id'>) => Promise<WorkspaceCollection>;
  deleteExistingCollection: (collectionId: string) => Promise<void>;
  refreshCollections: (showLoading?: boolean) => Promise<void>;
}

const defaultWorkspaceValue: WorkspaceContextValue = {
  workspaces: [],
  activeWorkspace: null,
  activeWorkspaceId: null,
  isWorkspacesLoading: false,
  workspacesError: null,
  selectWorkspace: () => {},
  createNewWorkspace: async () => ({
    id: '',
    name: '',
    slug: '',
    is_system: false,
    created_at: '',
    updated_at: '',
  }),
  refreshWorkspaces: async () => {},
  workspaceCollections: [],
  isCollectionsLoading: false,
  collectionsError: null,
  createNewCollection: async () => ({
    id: '',
    workspace_id: '',
    name: '',
    policy_name: '',
    enforce_regulatory_graph: false,
    is_system: false,
    is_public: false,
    created_at: '',
    updated_at: '',
  }),
  deleteExistingCollection: async () => {},
  refreshCollections: async () => {},
};

const WorkspaceContext = createContext<WorkspaceContextValue>(defaultWorkspaceValue);

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  return <WorkspaceSession key={user?.id}>{children}</WorkspaceSession>;
}

function WorkspaceSession({ children }: { children: ReactNode }) {
  const { token, isAuthenticated, isLoading: isAuthLoading } = useAuth();
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [activeWorkspaceId, setActiveWorkspaceId] = useState<string | null>(null);
  const [isWorkspacesLoading, setIsWorkspacesLoading] = useState(isAuthenticated);
  const [workspacesError, setWorkspacesError] = useState<string | null>(null);

  const [workspaceCollections, setWorkspaceCollections] = useState<WorkspaceCollection[]>([]);
  const [isCollectionsLoading, setIsCollectionsLoading] = useState(isAuthenticated);
  const [collectionsError, setCollectionsError] = useState<string | null>(null);

  // Request & active workspace tracking refs to prevent race conditions from out-of-order responses
  const collectionRequestIdRef = useRef<number>(0);
  const activeWorkspaceIdRef = useRef<string | null>(activeWorkspaceId);
  const workspaceRequest = useRef<AbortController | null>(null);

  // Fetch workspaces when authenticated
  const refreshWorkspaces = useCallback(async () => {
    if (isAuthLoading) return;
    workspaceRequest.current?.abort();
    if (!token || !isAuthenticated) {
      collectionRequestIdRef.current++;
      activeWorkspaceIdRef.current = null;
      setWorkspaces([]);
      setActiveWorkspaceId(null);
      setWorkspaceCollections([]);
      setCollectionsError(null);
      setIsCollectionsLoading(false);
      setIsWorkspacesLoading(false);
      try {
        localStorage.removeItem(ACTIVE_WS_STORAGE_KEY);
        localStorage.removeItem(LEGACY_ACTIVE_WS_STORAGE_KEY);
      } catch {
        // Storage unavailable
      }
      return;
    }

    const controller = new AbortController();
    workspaceRequest.current = controller;
    setIsWorkspacesLoading(true);
    setWorkspacesError(null);

    try {
      const list = await fetchWorkspaces(token, controller.signal);
      if (controller.signal.aborted) return;
      setWorkspaces(list);

      // Validate or assign active workspace
      if (list.length > 0) {
        let preferredId = activeWorkspaceIdRef.current;
        if (!preferredId) {
          try {
            preferredId = localStorage.getItem(ACTIVE_WS_STORAGE_KEY) || localStorage.getItem(LEGACY_ACTIVE_WS_STORAGE_KEY);
          } catch { /* Storage unavailable */ }
        }
        const nextId = list.find(workspace => workspace.id === preferredId)?.id ?? list[0].id;
        if (nextId !== activeWorkspaceIdRef.current) {
          collectionRequestIdRef.current++;
          activeWorkspaceIdRef.current = nextId;
          setWorkspaceCollections([]);
          setCollectionsError(null);
          setIsCollectionsLoading(true);
        }
        setActiveWorkspaceId(nextId);
        try {
          localStorage.setItem(ACTIVE_WS_STORAGE_KEY, nextId);
        } catch {
          // Storage unavailable
        }
      } else {
        collectionRequestIdRef.current++;
        activeWorkspaceIdRef.current = null;
        setActiveWorkspaceId(null);
        setWorkspaceCollections([]);
        setCollectionsError(null);
        setIsCollectionsLoading(false);
        try {
          localStorage.removeItem(ACTIVE_WS_STORAGE_KEY);
          localStorage.removeItem(LEGACY_ACTIVE_WS_STORAGE_KEY);
        } catch {
          // Storage unavailable
        }
      }
    } catch (err: unknown) {
      if (!controller.signal.aborted) {
        setWorkspacesError(err instanceof Error ? err.message : 'Failed to fetch workspaces.');
        if (!activeWorkspaceIdRef.current) setIsCollectionsLoading(false);
      }
    } finally {
      if (workspaceRequest.current === controller) {
        workspaceRequest.current = null;
        if (!controller.signal.aborted) setIsWorkspacesLoading(false);
      }
    }
  }, [token, isAuthenticated, isAuthLoading]);

  useEffect(() => {
    void refreshWorkspaces();
    return () => workspaceRequest.current?.abort();
  }, [refreshWorkspaces]);

  // Fetch private collections for the active workspace
  const refreshCollections = useCallback(async (showLoading = true) => {
    const targetWsId = activeWorkspaceId;
    if (targetWsId !== activeWorkspaceIdRef.current) return;
    const reqId = ++collectionRequestIdRef.current;

    if (!token || !targetWsId) {
      setWorkspaceCollections([]);
      setIsCollectionsLoading(false);
      setCollectionsError(null);
      return;
    }

    if (showLoading) setIsCollectionsLoading(true);
    setCollectionsError(null);

    try {
      const cols = await fetchWorkspaceCollections(targetWsId, token);
      if (
        reqId !== collectionRequestIdRef.current ||
        targetWsId !== activeWorkspaceIdRef.current
      ) {
        return;
      }
      setWorkspaceCollections(cols);
    } catch (err: unknown) {
      if (
        reqId !== collectionRequestIdRef.current ||
        targetWsId !== activeWorkspaceIdRef.current
      ) {
        return;
      }
      const msg = err instanceof Error ? err.message : 'Failed to load workspace collections.';
      setCollectionsError(msg);
    } finally {
      if (
        reqId === collectionRequestIdRef.current &&
        targetWsId === activeWorkspaceIdRef.current
      ) {
        setIsCollectionsLoading(false);
      }
    }
  }, [token, activeWorkspaceId]);

  useEffect(() => {
    if (activeWorkspaceId) void refreshCollections();
    return () => { collectionRequestIdRef.current++; };
  }, [activeWorkspaceId, refreshCollections]);

  useEffect(() => {
    if (!isAuthenticated) return;
    function refreshOnFocus() {
      if (document.visibilityState !== 'visible') return;
      void refreshWorkspaces();
      if (activeWorkspaceId) void refreshCollections(false);
    }
    window.addEventListener('focus', refreshOnFocus);
    return () => window.removeEventListener('focus', refreshOnFocus);
  }, [activeWorkspaceId, isAuthenticated, refreshWorkspaces, refreshCollections]);

  const selectWorkspace = (id: string) => {
    if (id !== activeWorkspaceIdRef.current) {
      collectionRequestIdRef.current++;
      activeWorkspaceIdRef.current = id;
      setWorkspaceCollections([]);
      setCollectionsError(null);
      setIsCollectionsLoading(true);
    }
    setActiveWorkspaceId(id);
    try {
      localStorage.setItem(ACTIVE_WS_STORAGE_KEY, id);
    } catch {
      // Storage unavailable
    }
  };

  const createNewWorkspace = async (input: WorkspaceCreateInput): Promise<Workspace> => {
    if (!token) throw new Error('Authentication required to create a workspace.');
    const ws = await createWorkspace(input, token);
    await refreshWorkspaces();
    selectWorkspace(ws.id);
    return ws;
  };

  const createNewCollection = async (
    input: Omit<WorkspaceCollectionCreateInput, 'id'>
  ): Promise<WorkspaceCollection> => {
    if (!token) throw new Error('Authentication required to create a collection.');
    if (!activeWorkspaceId) throw new Error('No active workspace selected.');

    const id = `collection_${crypto.randomUUID().replaceAll('-', '')}`;
    const col = await createWorkspaceCollection(activeWorkspaceId, { ...input, id }, token);
    await refreshCollections();
    return col;
  };

  const deleteExistingCollection = async (collectionId: string): Promise<void> => {
    if (!token) throw new Error('Authentication required to delete a collection.');
    if (!activeWorkspaceId) throw new Error('No active workspace selected.');

    await deleteWorkspaceCollection(activeWorkspaceId, collectionId, token);
    await refreshCollections();
  };

  const activeWorkspace = workspaces.find((w) => w.id === activeWorkspaceId) || null;

  return (
    <WorkspaceContext.Provider
      value={{
        workspaces,
        activeWorkspace,
        activeWorkspaceId,
        isWorkspacesLoading,
        workspacesError,
        selectWorkspace,
        createNewWorkspace,
        refreshWorkspaces,
        workspaceCollections,
        isCollectionsLoading,
        collectionsError,
        createNewCollection,
        deleteExistingCollection,
        refreshCollections,
      }}
    >
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace() {
  const context = useContext(WorkspaceContext);
  return context || defaultWorkspaceValue;
}
