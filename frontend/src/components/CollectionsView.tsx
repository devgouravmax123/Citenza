import { useState, useEffect, useLayoutEffect, useRef, type FormEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Icon } from './Icon';
import { keepDialogFocus } from './dialogKeyboard';
import { useAuth } from '../context/AuthContext';
import { useWorkspace } from '../context/WorkspaceContext';
import type {
  WorkspaceRole,
  CollectionIngestionJob,
  CollectionDocument,
} from '../types/workspace';
import type { GuestCollection, GuestDocument, GuestJob } from '../types/guest';
import { useDocumentFormats } from '../hooks/useDocumentFormats';
import {
  uploadCollectionDocument,
  fetchCollectionIngestionJobs,
  retryCollectionIngestion,
  fetchCollectionDocuments,
  downloadCollectionDocumentBlob,
  deleteCollectionDocument,
  fetchCleanupStatus,
  createGuestCollection,
  fetchGuestCollections,
  uploadGuestDocument,
  fetchGuestDocuments,
  fetchGuestJobs,
  updateCollectionMetadata,
} from '../api/client';

function DeletionDialog({ titleId, busy, dismiss, children }: {
  titleId: string;
  busy: boolean;
  dismiss: () => void;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element) return;
    const opener = document.activeElement;
    element.showModal();
    return () => {
      element.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  return (
    <dialog
      ref={dialog}
      aria-labelledby={titleId}
      onKeyDown={keepDialogFocus}
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) dismiss();
      }}
      className="m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-lg overflow-y-auto rounded-2xl border border-slate-800 bg-slate-900 p-6 text-slate-200 shadow-2xl backdrop:bg-black/75"
    >
      <div className="space-y-4">{children}</div>
    </dialog>
  );
}

interface CollectionsViewProps {
  onPrivateDataRevoked?: () => void;
  onGuestCollectionsChanged?: () => void;
  onNavigateToResearch: (collectionId: string) => void;
  onOpenAuthModal?: (mode: 'login' | 'signup') => void;
}

interface UploadItem {
  id: string;
  file: File;
  title: string;
  state: 'waiting' | 'uploading' | 'queued' | 'duplicate' | 'failed';
  documentId?: string;
  percent?: number;
  error?: string;
}

const batchLimit = 6;

export function CollectionsView({
  onNavigateToResearch,
  onPrivateDataRevoked,
  onGuestCollectionsChanged,
  onOpenAuthModal,
}: CollectionsViewProps) {
  const { token, isAuthenticated, isGuest, guestToken, guestSession, refreshGuestStatus } = useAuth();
  const {
    activeWorkspace,
    workspaceCollections,
    createNewCollection,
    deleteExistingCollection,
    refreshCollections,
    isCollectionsLoading: isWsColsLoading,
  } = useWorkspace();

  // Guest Collections State
  const [guestCollections, setGuestCollections] = useState<GuestCollection[]>([]);
  const [isGuestColsLoading, setIsGuestColsLoading] = useState(false);

  // Create Collection Form State
  const [newColName, setNewColName] = useState('');
  const [newColDesc, setNewColDesc] = useState('');
  const [newColPolicy, setNewColPolicy] = useState<'general_static'>('general_static');
  const [isCreatingCol, setIsCreatingCol] = useState(false);
  const [createColError, setCreateColError] = useState<string | null>(null);
  const [createColSuccess, setCreateColSuccess] = useState<string | null>(null);

  // Selected collection for documents / jobs
  const [selectedColId, setSelectedColId] = useState<string>('');
  const [edit, setEdit] = useState<{ id: string; name: string; description: string } | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [editError, setEditError] = useState('');
  const [documentFilter, setDocumentFilter] = useState('');
  const [formatFilter, setFormatFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [documentSort, setDocumentSort] = useState('recent');
  const [documentLimit, setDocumentLimit] = useState(40);

  // Documents & Jobs State
  const [progressRefresh, setProgressRefresh] = useState(0);
  const [jobs, setJobs] = useState<CollectionIngestionJob[]>([]);
  const [isJobsLoading, setIsJobsLoading] = useState(false);
  const [jobsError, setJobsError] = useState<string | null>(null);
  const [retrying, setRetrying] = useState<string | null>(null);
  const [retryNotice, setRetryNotice] = useState<{ message: string; error: boolean } | null>(null);
  const retryRequest = useRef<AbortController | null>(null);

  const [documents, setDocuments] = useState<CollectionDocument[]>([]);
  const [isDocsLoading, setIsDocsLoading] = useState(false);
  const [docsError, setDocsError] = useState<string | null>(null);

  // Upload Form State
  const [uploadItems, setUploadItems] = useState<UploadItem[]>([]);
  const documentFormats = useDocumentFormats();
  const [uploadCircularNumber, setUploadCircularNumber] = useState('');
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null);
  const [downloadingDocId, setDownloadingDocId] = useState<string | null>(null);
  const downloadRequest = useRef<AbortController | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const activeUpload = useRef<AbortController | null>(null);
  useLayoutEffect(() => {
    setDownloadingDocId(null);
    return () => downloadRequest.current?.abort();
  }, [activeWorkspace?.id, selectedColId, token]);
  useLayoutEffect(() => {
    setUploadItems([]);
    setUploadCircularNumber('');
    setIsUploading(false);
    setUploadError(null);
    setUploadSuccess(null);
    setRetryNotice(null);
    setRetrying(null);
    setDocumentLimit(40);
    return () => {
      activeUpload.current?.abort();
      activeUpload.current = null;
      retryRequest.current?.abort();
      retryRequest.current = null;
    };
  }, [activeWorkspace?.id, selectedColId, token, guestToken]);

  // Document Deletion Modal State (Phase 1)
  const [documentToDelete, setDocumentToDelete] = useState<CollectionDocument | null>(null);
  const [isDeletingDoc, setIsDeletingDoc] = useState(false);
  const [deleteDocError, setDeleteDocError] = useState<string | null>(null);
  const [deleteDocSuccess, setDeleteDocSuccess] = useState<string | null>(null);

  // Collection Deletion Modal State (Phase 2)
  const [collectionToDelete, setCollectionToDelete] = useState<{ id: string; name: string } | null>(null);
  const [typedCollectionConfirmName, setTypedCollectionConfirmName] = useState('');
  const [isDeletingCol, setIsDeletingCol] = useState(false);
  const [deleteColError, setDeleteColError] = useState<string | null>(null);
  const [deleteColSuccess, setDeleteColSuccess] = useState<string | null>(null);

  // Available collections list (registered or guest)
  const currentCollections = isGuest
    ? guestCollections.map((c) => ({
        id: c.id,
        name: c.name,
        description: c.description,
        policy_name: c.policy_name,
      }))
    : workspaceCollections;

  const userRole: WorkspaceRole = isGuest
    ? 'admin'
    : activeWorkspace?.current_user_role || 'viewer';
  const canUpload = isGuest ? true : (userRole === 'owner' || userRole === 'admin' || userRole === 'member');
  const canManage = isGuest ? true : (userRole === 'owner' || userRole === 'admin');
  const collectionDocuments = documents.filter(doc => doc.collection_id === selectedColId);
  const selectedJobs = jobs.filter(job => job.collection_id === selectedColId);
  const jobByDocument = new Map(selectedJobs.map(job => [job.document_id, job]));
  const displayStatus = (doc: CollectionDocument) => {
    if (doc.is_published) return 'Ready';
    const state = jobByDocument.get(doc.document_id || doc.id || '')?.status;
    return state === 'failed' ? 'Failed' : state === 'processing' ? 'Processing' : state === 'cancelled' ? 'Canceled' : 'Queued';
  };

  async function retryIndexing(job: CollectionIngestionJob) {
    if (!activeWorkspace || !token || !canUpload || !job.can_retry || retryRequest.current) return;
    const controller = new AbortController();
    retryRequest.current = controller;
    setRetrying(job.job_id);
    setRetryNotice(null);
    try {
      const updated = await retryCollectionIngestion(activeWorkspace.id, selectedColId, job.job_id, token,
        AbortSignal.any([controller.signal, AbortSignal.timeout(30_000)]));
      if (controller.signal.aborted) return;
      setJobs(previous => previous.map(item => item.job_id === updated.job_id ? updated : item));
      setRetryNotice({ message: 'Another indexing attempt was accepted.', error: false });
      setProgressRefresh(version => version + 1);
    } catch (error) {
      if (!controller.signal.aborted) setRetryNotice({ message: error instanceof Error ? error.message : 'Indexing retry could not be confirmed. Refresh the status.', error: true });
    } finally {
      if (retryRequest.current === controller) { retryRequest.current = null; setRetrying(null); }
    }
  }
  const filteredDocuments = collectionDocuments.filter(doc =>
    doc.title.toLocaleLowerCase().includes(documentFilter.trim().toLocaleLowerCase()) &&
    (!formatFilter || (doc.format || 'pdf') === formatFilter) &&
    (!statusFilter || displayStatus(doc) === statusFilter))
    .sort((a, b) => documentSort === 'name' ? a.title.localeCompare(b.title) : (b.created_at || '').localeCompare(a.created_at || ''));
  const pendingUploads = uploadItems.filter(item => item.state === 'waiting' || item.state === 'failed');
  const jobStatusCounts = Object.entries(selectedJobs.reduce<Record<string, number>>((counts, job) => {
    const status = job.status === 'completed' ? 'published'
      : job.status === 'queued' && job.retry_count > 0 ? 'scheduled to retry' : job.status;
    counts[status] = (counts[status] ?? 0) + 1;
    return counts;
  }, {})).sort(([a], [b]) => a.localeCompare(b));
  const jobStatusSummary = jobStatusCounts.map(([status, count]) => `${count} ${status}`).join(', ');

  async function saveCollection(event: FormEvent) {
    event.preventDefault();
    if (!edit || !token || !canManage || edit.name.trim().length < 2) return;
    setIsSaving(true);
    setEditError('');
    try {
      await updateCollectionMetadata(edit.id, { name: edit.name.trim(), description: edit.description.trim() }, token);
      await refreshCollections();
      setEdit(null);
    } catch (error) {
      setEditError(error instanceof Error ? error.message : 'Could not save changes.');
    } finally {
      setIsSaving(false);
    }
  }

  // Load guest collections if in guest mode
  useEffect(() => {
    if (!isGuest || !guestToken) return;

    let ignore = false;
    setIsGuestColsLoading(true);

    fetchGuestCollections(guestToken)
      .then((cols) => {
        if (!ignore) {
          setGuestCollections(cols);
          if (cols.length > 0 && !selectedColId) {
            setSelectedColId(cols[0].id);
          }
        }
      })
      .catch((err) => {
        console.error('Failed to load guest collections:', err);
      })
      .finally(() => {
        if (!ignore) setIsGuestColsLoading(false);
      });

    return () => {
      ignore = true;
    };
  }, [isGuest, guestToken]);

  // Keep selectedColId pointing to an existing collection
  useEffect(() => {
    if (currentCollections.length > 0) {
      if (!selectedColId || !currentCollections.some((c) => c.id === selectedColId)) {
        setSelectedColId(currentCollections[0].id);
      }
    } else {
      setSelectedColId('');
    }
  }, [currentCollections, selectedColId]);

  const workspaceId = activeWorkspace?.id;
  useEffect(() => {
    if (!selectedColId || (isGuest ? !guestToken : !token || !workspaceId)) {
      setJobs([]);
      setDocuments([]);
      return;
    }

    const controller = new AbortController();
    const { signal } = controller;
    let timer: number | undefined;
    let hasPending = true;
    let publicationChecks = 0;

    async function loadProgress(initial: boolean) {
      if (initial) {
        setIsJobsLoading(true);
        setIsDocsLoading(true);
      }
      try {
        let nextJobs: CollectionIngestionJob[];
        let nextDocs: CollectionDocument[];
        if (isGuest && guestToken) {
          const [guestJobs, guestDocs] = await Promise.all([
            fetchGuestJobs(guestToken, signal),
            fetchGuestDocuments(guestToken, signal),
          ]);
          nextJobs = guestJobs.map((job: GuestJob) => ({
            ...job, job_id: job.id, workspace_id: 'guest', retry_count: job.retry_count ?? 0,
            error_message: job.error_message || null,
          }));
          nextDocs = guestDocs.map((doc: GuestDocument) => ({
            ...doc, document_id: doc.id, workspace_id: 'guest',
            source_uri: doc.source_uri || '', file_size_bytes: doc.file_size_bytes || 0,
          }));
        } else if (workspaceId && token) {
          [nextJobs, nextDocs] = await Promise.all([
            fetchCollectionIngestionJobs(workspaceId, selectedColId, token, signal),
            fetchCollectionDocuments(workspaceId, selectedColId, token, signal),
          ]);
        } else {
          return;
        }
        if (signal.aborted) return;
        setJobs(nextJobs);
        setDocuments(nextDocs);
        setJobsError(null);
        setDocsError(null);
        const scopedJobs = nextJobs.filter(job => job.collection_id === selectedColId);
        const publicationPending = nextDocs.some(doc => doc.collection_id === selectedColId && !doc.is_published &&
          scopedJobs.some(job => job.document_id === (doc.document_id || doc.id) && job.status === 'completed'));
        if (publicationPending) publicationChecks += 1;
        hasPending = scopedJobs.some(job => job.status === 'queued' || job.status === 'processing') ||
          (publicationPending && publicationChecks < 4);
      } catch (error) {
        if (!signal.aborted) setJobsError(error instanceof Error ? error.message : 'Could not check indexing progress.');
      } finally {
        if (!signal.aborted) {
          setIsJobsLoading(false);
          setIsDocsLoading(false);
          if (hasPending) {
            const interval = document.visibilityState === 'hidden' ? 28_000 : 8_000;
            timer = window.setTimeout(() => void loadProgress(false), interval);
          }
        }
      }
    }

    void loadProgress(true);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [token, workspaceId, selectedColId, isGuest, guestToken, progressRefresh]);

  // Handler: Preset selection for rapid collection creation
  const handleSelectPreset = (preset: {
    id: string;
    name: string;
    desc: string;
    policy: 'general_static';
  }) => {
    setNewColName(preset.name);
    setNewColDesc(preset.desc);
    setNewColPolicy(preset.policy);
    setCreateColError(null);
    setCreateColSuccess(null);
  };

  // Handler: Create Collection
  const handleCreateCollection = async (e: FormEvent) => {
    e.preventDefault();
    if (!newColName.trim()) {
      setCreateColError('Collection display name is required.');
      return;
    }

    if (!isGuest && isAuthenticated && !activeWorkspace) {
      setCreateColError('No active workspace selected. Please select or create a workspace before creating collections.');
      return;
    }

    // Check guest quota
    if (isGuest && guestSession) {
      if (guestSession.collections_count >= guestSession.quotas.max_collections) {
        setCreateColError(`Guest Mode limit reached: maximum ${guestSession.quotas.max_collections} collection allowed.`);
        return;
      }
    }

    setIsCreatingCol(true);
    setCreateColError(null);
    setCreateColSuccess(null);

    try {
      if (isGuest && guestToken) {
        const guestCol = await createGuestCollection(newColName.trim(), newColDesc.trim() || undefined, guestToken);
        setGuestCollections((prev) => [...prev, guestCol]);
        onGuestCollectionsChanged?.();
        setSelectedColId(guestCol.id);
        setCreateColSuccess(`Guest Collection "${guestCol.name}" created successfully!`);
        refreshGuestStatus();
      } else {
        const collection = await createNewCollection({
          name: newColName.trim(),
          description: newColDesc.trim() || undefined,
          policy_name: newColPolicy,
        });
        setCreateColSuccess(`Collection "${newColName}" created successfully!`);
        setSelectedColId(collection.id);
      }

      setNewColName('');
      setNewColDesc('');
    } catch (err) {
      setCreateColError(err instanceof Error ? err.message : 'Failed to create collection.');
    } finally {
      setIsCreatingCol(false);
    }
  };

  // Handler: File selection & validation
  const selectFiles = (files: File[]) => {
    if (!files.length) return;
    setUploadError(null);
    setUploadSuccess(null);
    const maxSizeBytes = Math.min(10 * 1024 * 1024, guestSession?.quotas.max_upload_bytes ?? Infinity);
    const accepted = files.slice(0, batchLimit).filter(file => documentFormats.allows(file) && file.size > 0 && file.size <= maxSizeBytes);
    if (accepted.length !== files.length)
      setUploadError(`Choose up to ${batchLimit} nonempty ${documentFormats.label} files, each at most ${maxSizeBytes / (1024 * 1024)} MiB. Unsupported or extra files were skipped.`);
    setUploadItems(accepted.map(file => ({ id: crypto.randomUUID(), file, state: 'waiting',
      title: file.name.replace(/\.[^/.]+$/, '').replace(/[-_]/g, ' ').trim().slice(0, 255) || 'Untitled document' })));
  };

  // Handler: Upload Document
  const handleUploadSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (activeUpload.current || !selectedColId || !pendingUploads.length) return;
    if (pendingUploads.some(item => !item.title.trim())) {
      setUploadError('Enter a title for each document.');
      return;
    }
    const controller = new AbortController();
    activeUpload.current = controller;
    setIsUploading(true);
    setUploadError(null);
    setUploadSuccess(null);
    let received = 0;
    let failed = 0;
    let duplicate = 0;
    const updateItem = (id: string, update: Partial<UploadItem>) => {
      if (activeUpload.current === controller)
        setUploadItems(previous => previous.map(item => item.id === id ? { ...item, ...update } : item));
    };
    try {
      for (const item of pendingUploads) {
        if (controller.signal.aborted) break;
        updateItem(item.id, { state: 'uploading', percent: undefined, error: undefined });
        try {
          if (documentFormats.isPdf(item.file) && await item.file.slice(0, 5).text() !== '%PDF-')
            throw new Error('This file does not have a valid PDF header.');
          const transfer = { signal: controller.signal, progress: (loaded: number, total: number) =>
            updateItem(item.id, { percent: Math.min(100, Math.round(100 * loaded / total)) }) };
          let alreadyPresent = false;
          let documentId: string;
          if (isGuest && guestToken) {
            const res = await uploadGuestDocument(selectedColId, item.file, item.title, guestToken, transfer);
            alreadyPresent = res.message.startsWith('Identical document');
            documentId = res.document_id;
          } else if (activeWorkspace && token) {
            const res = await uploadCollectionDocument(activeWorkspace.id, selectedColId, item.file, item.title,
              uploadItems.length === 1 ? uploadCircularNumber.trim() || undefined : undefined, token, transfer);
            alreadyPresent = res.is_duplicate_registration || res.status === 'duplicate';
            documentId = res.document_id;
          } else {
            throw new Error('Choose an active workspace before uploading.');
          }
          if (alreadyPresent) duplicate++;
          else received++;
          updateItem(item.id, { state: alreadyPresent ? 'duplicate' : 'queued', documentId, percent: undefined });
        } catch (err) {
          if (!controller.signal.aborted) failed++;
          updateItem(item.id, { state: controller.signal.aborted ? 'waiting' : 'failed', percent: undefined,
            error: controller.signal.aborted ? undefined : err instanceof Error ? err.message : 'Upload failed.' });
        }
      }
      if (activeUpload.current === controller) {
        setUploadSuccess(controller.signal.aborted ? 'Upload stopped. Check the library for files already received.'
          : [received && `${received} received for indexing`, duplicate && `${duplicate} already in the collection`,
            failed && `${failed} failed`].filter(Boolean).join(' · '));
        setProgressRefresh(version => version + 1);
        if (isGuest && !controller.signal.aborted) void refreshGuestStatus();
      }
    } finally {
      if (activeUpload.current === controller) {
        activeUpload.current = null;
        setIsUploading(false);
      }
    }
  };

  // Handler: Download Document Blob
  const handleDownloadDoc = async (documentId: string, filename: string) => {
    if (!token || !activeWorkspace || !selectedColId || isGuest) return;
    downloadRequest.current?.abort();
    const controller = new AbortController();
    downloadRequest.current = controller;
    setDownloadingDocId(documentId);
    try {
      const blob = await downloadCollectionDocumentBlob(
        activeWorkspace.id,
        selectedColId,
        documentId,
        token,
        controller.signal
      );
      if (controller.signal.aborted) return;
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename || `${documentId}.pdf`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    } catch {
      if (!controller.signal.aborted) setDocsError('This PDF could not be downloaded. It may have been removed or your access may have changed.');
    } finally {
      if (!controller.signal.aborted) setDownloadingDocId(null);
    }
  };

  const handleRefresh = () => setProgressRefresh(version => version + 1);

  // Handler: Execute Document Deletion (Phase 1)
  const [cleanup, setCleanup] = useState<{ cid: string; did?: string } | null>(null);
  useEffect(() => {
    if (!cleanup || !activeWorkspace || !token) return;
    let active = true;
    const timer = window.setInterval(async () => {
      const setMessage = cleanup.did ? setDeleteDocSuccess : setDeleteColSuccess;
      try {
        const state = await fetchCleanupStatus(activeWorkspace.id, cleanup.cid, cleanup.did, token);
        if (!active) return;
        setMessage(state === 'complete' ? 'Cleanup completed.' : state === 'retry'
          ? 'Access revoked. Cleanup failed and will retry.' : state === 'processing'
          ? 'Access revoked. Cleanup in progress.' : 'Access revoked. Cleanup pending.');
        if (state === 'complete') setCleanup(null);
      } catch {
        if (active) setMessage('Access revoked. Cleanup status unavailable.');
      }
    }, 5000);
    return () => { active = false; window.clearInterval(timer); };
  }, [cleanup, activeWorkspace, token]);

  const handleConfirmDeleteDocument = async () => {
    if (!documentToDelete) return;

    setIsDeletingDoc(true);
    setDeleteDocError(null);
    setDeleteDocSuccess(null);

    const docId = documentToDelete.document_id || documentToDelete.id;
    if (!docId) {
      setDeleteDocError('Invalid document ID.');
      setIsDeletingDoc(false);
      return;
    }
    try {
      if (isGuest || !activeWorkspace || !selectedColId || !token) throw new Error('Workspace session required.');
      {
        await deleteCollectionDocument(
          activeWorkspace.id,
          selectedColId,
          docId,
          token
        );
      }
      onPrivateDataRevoked?.();
      setCleanup({cid: selectedColId, did: docId});
      // Optimistically update document catalog & jobs immediately
      setDocuments((prev) => prev.filter((d) => (d.document_id || d.id) !== docId));
      setJobs((prev) => prev.filter((j) => j.document_id !== docId));
      setDeleteDocSuccess(`Document "${documentToDelete.title}" access revoked. Cleanup pending.`);
      setDocumentToDelete(null);
      // Background sync
      handleRefresh();
    } catch (err) {
      setDeleteDocError(err instanceof Error ? err.message : 'Failed to delete document.');
    } finally {
      setIsDeletingDoc(false);
    }
  };

  // Handler: Execute Collection Deletion (Phase 2)
  const handleConfirmDeleteCollection = async () => {
    if (!collectionToDelete) return;

    // Additional protection: require typed confirmation matching name or ID
    const typed = typedCollectionConfirmName.trim().toLowerCase();
    const expectedName = collectionToDelete.name.trim().toLowerCase();
    const expectedId = collectionToDelete.id.trim().toLowerCase();
    if (typed !== expectedName && typed !== expectedId) {
      setDeleteColError('Typed collection name does not match.');
      return;
    }

    setIsDeletingCol(true);
    setDeleteColError(null);
    setDeleteColSuccess(null);

    const targetColId = collectionToDelete.id;
    const targetColName = collectionToDelete.name;

    try {
      if (isGuest || !activeWorkspace || !token) throw new Error('Workspace session required.');
      await deleteExistingCollection(targetColId);
      onPrivateDataRevoked?.();
      setCleanup({cid: targetColId});

      setDeleteColSuccess(`Collection "${targetColName}" access revoked. Cleanup pending.`);
      setCollectionToDelete(null);
      setTypedCollectionConfirmName('');

      // If deleted collection was selected, switch to another or clear
      const remaining = currentCollections.filter((c) => c.id !== targetColId);
      if (selectedColId === targetColId) {
        setSelectedColId(remaining.length > 0 ? remaining[0].id : '');
      }
    } catch (err) {
      setDeleteColError(err instanceof Error ? err.message : 'Failed to delete collection.');
    } finally {
      setIsDeletingCol(false);
    }
  };

  return (
    <div className="management-view space-y-6">
      {/* Header section */}
      <section className="border-b border-slate-800/80 pb-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="page-heading">
              Collections &amp; documents
            </h1>
            <p className="text-sm text-slate-300 mt-1 max-w-3xl leading-relaxed">
              Organize documents into dedicated collections across research papers, financial filings, technical
              manuals, and regulatory policies. Upload {documentFormats.pdfOnly ? 'PDFs' : 'documents'} and track ingestion status.
            </p>
          </div>

          {selectedColId && (
            <button
              onClick={() => onNavigateToResearch(selectedColId)}
              className="px-4 py-2 bg-gradient-to-r from-teal-500 to-cyan-600 hover:from-teal-400 hover:to-cyan-500 text-slate-950 font-semibold text-xs rounded-xl transition shadow-md shadow-teal-500/20 cursor-pointer flex items-center justify-center gap-1.5 self-start sm:self-auto shrink-0"
            >
              <span>🔍</span>
              <span>Ask AI in this Collection</span>
            </button>
          )}
        </div>
      </section>

      {/* Guest Mode Notice Banner */}
      {isGuest && (
        <div className="rounded-xl border border-amber-800/80 bg-amber-950/40 p-4 space-y-1">
          <div className="flex items-center gap-2 text-xs font-semibold text-amber-300">
            <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
            <span>Ephemeral Guest Sandbox</span>
          </div>
          <p className="text-xs text-slate-300 leading-relaxed">
            {guestSession ? `${guestSession.quotas.max_collections} collection, ${guestSession.quotas.max_documents} ${documentFormats.pdfOnly ? 'PDFs' : 'documents'} and ${guestSession.quotas.max_upload_bytes / (1024 * 1024)} MiB total upload capacity.` : 'Guest upload limits apply.'}
            {' '}Access ends when the session expires or you end it. Physical cleanup may follow.
          </p>
        </div>
      )}

      {/* Ingestion Worker Architectural Guidance Notice */}
      <div className="rounded-xl border border-cyan-900/50 bg-gradient-to-r from-cyan-950/30 via-slate-900/40 to-slate-950 p-4 text-xs text-slate-300 space-y-2">
        <div className="flex items-center gap-2 text-cyan-300 font-semibold">
          <Icon name="settings" size={16} />
          <span>Publishing schedule</span>
        </div>
        <p className="leading-relaxed text-slate-300">
          Uploads queue for background indexing. Progress updates automatically while this page is open.
        </p>
        <div className="p-2.5 rounded-lg bg-slate-950/80 border border-slate-800/80 flex items-start gap-2 text-[11px] text-amber-300/90">
          <span className="shrink-0 mt-0.5">⚠️</span>
          <span>
            Search becomes available when the worker publishes the index.
          </span>
        </div>
      </div>

      {/* Unauthenticated Alert if anonymous */}
      {!isAuthenticated && !isGuest && (
        <div className="rounded-xl border border-amber-900/60 bg-amber-950/30 p-5 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
          <div className="space-y-1">
            <h3 className="text-sm font-semibold text-amber-300 flex items-center gap-2">
              <span>🔒</span>
              <span>Sign In or Continue as Guest</span>
            </h3>
            <p className="text-xs text-slate-400">
              Sign in to manage persistent workspaces or try Guest Mode for an instant 24-hour sandbox.
            </p>
          </div>
          {onOpenAuthModal && (
            <div className="flex items-center gap-2 shrink-0">
              <button
                onClick={() => onOpenAuthModal('login')}
                className="px-3.5 py-1.5 text-xs font-semibold text-slate-950 bg-amber-400 hover:bg-amber-300 rounded-lg transition cursor-pointer"
              >
                Sign In
              </button>
              <button
                onClick={() => onOpenAuthModal('signup')}
                className="px-3.5 py-1.5 text-xs font-medium text-slate-300 hover:text-white bg-slate-800 hover:bg-slate-700 rounded-lg transition border border-slate-700 cursor-pointer"
              >
                Sign Up
              </button>
            </div>
          )}
        </div>
      )}

      {/* Main Content Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
        {/* Left Column: Collection Management & Creation (5 cols) */}
        <div className="lg:col-span-5 space-y-6">
          {/* Workspace Collections Card */}
          <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-white flex items-center gap-2">
                <span>📚</span>
                <span>{isGuest ? 'Guest Collections' : 'Workspace Collections'}</span>
              </h2>
              <span className="text-xs font-medium px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                {currentCollections.length} total
              </span>
            </div>

            {deleteColSuccess && (
              <div className="p-3 bg-emerald-950/60 border border-emerald-800/80 rounded-lg text-xs text-emerald-300">
                {deleteColSuccess}
              </div>
            )}

            {deleteColError && (
              <div className="p-3 bg-rose-950/60 border border-rose-800/80 rounded-lg text-xs text-rose-300">
                {deleteColError}
              </div>
            )}

            {isWsColsLoading || isGuestColsLoading ? (
              <div className="p-4 text-center text-xs text-slate-400 animate-pulse">
                Loading collections...
              </div>
            ) : !isGuest && isAuthenticated && !activeWorkspace ? (
              <div className="p-4 text-center rounded-lg border border-dashed border-amber-800/80 bg-amber-950/20 text-xs text-amber-300">
                No active workspace selected. Please select or create a workspace from the header dropdown to view collections.
              </div>
            ) : currentCollections.length === 0 ? (
              <div className="p-4 text-center rounded-lg border border-dashed border-slate-800 text-xs text-slate-400">
                {isGuest
                  ? 'No guest collection yet. Create one below to upload documents.'
                  : 'No private collections yet in this workspace. Create one below to upload documents.'}
              </div>
            ) : (
              <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
                {currentCollections.map((col) => {
                  const isSelected = col.id === selectedColId;
                  return (
                    <div
                      key={col.id}
                      className={`p-3 rounded-lg border transition flex items-center justify-between gap-3 ${
                        isSelected
                          ? 'bg-cyan-950/40 border-cyan-700/80 shadow-sm'
                          : 'bg-slate-950/60 border-slate-800/80 hover:border-slate-700'
                      }`}
                    >
                      <button type="button" className="min-w-0 flex-1 text-left cursor-pointer" onClick={() => setSelectedColId(col.id)} aria-pressed={isSelected}>
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-xs text-white truncate">
                            {col.name}
                          </span>
                          {isSelected && (
                            <span className="w-1.5 h-1.5 rounded-full bg-cyan-400 shrink-0" />
                          )}
                        </div>
                      </button>
                      <div className="flex items-center gap-1.5 shrink-0">
                        {canManage && !isGuest && (
                          <button
                            type="button"
                            onClick={() => {
                              setCollectionToDelete({ id: col.id, name: col.name });
                              setTypedCollectionConfirmName('');
                              setDeleteColError(null);
                            }}
                            className="p-1 rounded text-slate-500 hover:text-rose-400 hover:bg-rose-950/60 transition cursor-pointer border border-transparent hover:border-rose-900/60"
                            title={`Delete collection "${col.name}"`}
                            aria-label={`Delete collection ${col.name}`}
                          >
                            🗑️
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Create Collection Form */}
          <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-5 space-y-4">
            <div>
              <h2 className="text-base font-semibold text-white flex items-center gap-2">
                <span>✨</span>
                <span>{isGuest ? 'Create Temporary Collection' : 'Create New Collection'}</span>
              </h2>
              <p className="text-xs text-slate-400 mt-1">
                {isGuest
                  ? 'Configure your 1 temporary collection for this guest session.'
                  : 'Select a domain preset or configure a custom document collection.'}
              </p>
            </div>

            {/* Domain Presets */}
            {!isGuest && (
              <div className="space-y-1.5">
                <label className="text-[11px] font-medium text-slate-400 uppercase tracking-wider block">
                  Domain Templates
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {[
                    {
                      id: 'research-papers',
                      name: 'Academic & Research Papers',
                      desc: 'Preprints, peer-reviewed journals, and scientific literature.',
                      policy: 'general_static' as const,
                      label: 'Research',
                    },
                    {
                      id: 'financial-reports',
                      name: 'Financial & Quarterly Filings',
                      desc: 'Quarterly statements, audit reports, and investor disclosures.',
                      policy: 'general_static' as const,
                      label: 'Financial',
                    },
                    {
                      id: 'legal-contracts',
                      name: 'Legal Contracts & Agreements',
                      desc: 'Master service agreements, vendor terms, and contractual clauses.',
                      policy: 'general_static' as const,
                      label: 'Legal',
                    },
                    {
                      id: 'tech-manuals',
                      name: 'Technical Architecture & RFCs',
                      desc: 'System architecture specs, API guidelines, and technical runbooks.',
                      policy: 'general_static' as const,
                      label: 'Tech Docs',
                    },
                    {
                      id: 'company-policies',
                      name: 'Company Policies & Operations',
                      desc: 'Standard operating procedures, governance, and organization policies.',
                      policy: 'general_static' as const,
                      label: 'Policies',
                    },
                  ].map((preset) => (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => handleSelectPreset(preset)}
                      className="px-2 py-1 text-[11px] font-medium bg-slate-800/80 hover:bg-slate-700 text-slate-300 hover:text-white border border-slate-700 rounded-md transition cursor-pointer"
                    >
                      + {preset.label}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {createColError && (
              <div className="p-3 bg-rose-950/60 border border-rose-800/80 rounded-lg text-xs text-rose-300">
                {createColError}
              </div>
            )}

            {createColSuccess && (
              <div className="p-3 bg-emerald-950/60 border border-emerald-800/80 rounded-lg text-xs text-emerald-300">
                {createColSuccess}
              </div>
            )}

            <form onSubmit={handleCreateCollection} className="space-y-3">
              <div>
                <label htmlFor="new-collection-name" className="block text-xs font-medium text-slate-300 mb-1">
                  Display Name *
                </label>
                <input
                  id="new-collection-name"
                  type="text"
                  required
                  value={newColName}
                  onChange={(e) => setNewColName(e.target.value)}
                  placeholder="e.g. Q1 2025 Financial Filings"
                  className="w-full px-3 py-1.5 bg-slate-950 border border-slate-700 rounded-lg text-xs text-white focus:border-cyan-500 focus:outline-none"
                />
              </div>

              <div>
                <label htmlFor="new-collection-description" className="block text-xs font-medium text-slate-300 mb-1">
                  Description
                </label>
                <textarea
                  id="new-collection-description"
                  rows={2}
                  value={newColDesc}
                  onChange={(e) => setNewColDesc(e.target.value)}
                  placeholder="Purpose, domain context, or ingestion notes..."
                  className="w-full px-3 py-1.5 bg-slate-950 border border-slate-700 rounded-lg text-xs text-white focus:border-cyan-500 focus:outline-none"
                />
              </div>

              {!isGuest && (
                <div>
                  <label htmlFor="new-collection-policy" className="block text-xs font-medium text-slate-300 mb-1">
                    Grounding Policy
                  </label>
                  <select
                    id="new-collection-policy"
                    value={newColPolicy}
                    onChange={(e) => setNewColPolicy(e.target.value as 'general_static')}
                    className="w-full px-3 py-1.5 bg-slate-950 border border-slate-700 rounded-lg text-xs text-white focus:border-cyan-500 focus:outline-none"
                  >
                    <option value="general_static">General Static (General Documents, Research, Tech)</option>
                  </select>
                </div>
              )}

              {isAuthenticated && activeWorkspace && !canManage && <p className="text-xs text-slate-400">Only workspace owners and admins can create collections.</p>}
              <button
                type={isAuthenticated || isGuest ? 'submit' : 'button'}
                onClick={isAuthenticated || isGuest ? undefined : () => onOpenAuthModal?.('login')}
                disabled={(isAuthenticated || isGuest) && (isCreatingCol || (!isGuest && (!activeWorkspace || !canManage)))}
                title={!isGuest && isAuthenticated && !activeWorkspace ? 'Please select or create an active workspace first' : undefined}
                className="button button-primary w-full"
              >
                {isCreatingCol
                  ? 'Creating Collection...'
                  : isGuest
                  ? 'Create Temporary Collection'
                  : isAuthenticated && !activeWorkspace
                  ? 'Select Workspace to Create Collection'
                  : isAuthenticated
                  ? 'Create Collection'
                  : 'Sign In to Create Collection'}
              </button>
            </form>
          </div>
        </div>

        {/* Right Column: PDF Upload & Ingestion Tracking (7 cols) */}
        <div className="lg:col-span-7 space-y-6">
          {/* Selected Collection Switcher Bar */}
          <div className="bg-slate-900/80 border border-slate-800 rounded-xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <span className="text-xs text-slate-400 block">Target Collection:</span>
              <span className="text-sm font-semibold text-white">
                {currentCollections.find((c) => c.id === selectedColId)?.name ||
                  (currentCollections.length > 0 ? 'Select a collection' : 'No collections available')}
              </span>
            </div>
            <div className="flex items-center gap-2">
              {canManage && selectedColId && !isGuest && <button className="button button-outlined" type="button" aria-label="Edit collection" onClick={() => {
                const collection = currentCollections.find(item => item.id === selectedColId);
                if (collection) { setEditError(''); setEdit({ id: collection.id, name: collection.name, description: collection.description ?? '' }); }
              }}>Edit</button>}
              {canManage && selectedColId && !isGuest && (
                <button
                  type="button"
                  onClick={() => {
                    const col = currentCollections.find((c) => c.id === selectedColId);
                    if (col) {
                      setCollectionToDelete({ id: col.id, name: col.name });
                      setTypedCollectionConfirmName('');
                      setDeleteColError(null);
                    }
                  }}
                  className="px-2.5 py-1 text-xs text-rose-300 hover:text-white bg-rose-950/60 hover:bg-rose-900 border border-rose-800/80 rounded-lg transition cursor-pointer flex items-center gap-1"
                  title="Permanently delete this collection"
                >
                  <span>🗑️</span>
                  <span className="hidden sm:inline">Delete Collection</span>
                </button>
              )}
              <button
                type="button"
                onClick={handleRefresh}
                disabled={isJobsLoading || isDocsLoading}
                className="px-2.5 py-1 text-xs text-slate-300 hover:text-white bg-slate-800 hover:bg-slate-700 border border-slate-700 rounded-lg transition cursor-pointer flex items-center gap-1"
              >
                <Icon name="refresh" size={15} />
                <span>Refresh</span>
              </button>
              {selectedColId && (
                <button
                  type="button"
                  onClick={() => onNavigateToResearch(selectedColId)}
                  className="px-3 py-1 text-xs font-semibold text-cyan-300 hover:text-white bg-cyan-950/80 border border-cyan-800/80 rounded-lg transition cursor-pointer"
                >
                  Ask AI &rarr;
                </button>
              )}
            </div>
          </div>

          {/* PDF Upload Box */}
          {canUpload ? (
            <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-5 space-y-4">
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <span>📄</span>
                <span>Upload documents</span>
              </h3>

              <div role="alert" className={uploadError ? 'p-3 bg-rose-950/60 border border-rose-800/80 rounded-lg text-xs text-rose-300' : 'sr-only'}>
                {uploadError}
              </div>
              <div role="status" className={uploadSuccess ? 'p-3 bg-emerald-950/60 border border-emerald-800/80 rounded-lg text-xs text-emerald-300' : 'sr-only'}>
                {uploadSuccess}
              </div>

              <form onSubmit={handleUploadSubmit} className="space-y-4">
                {/* Drag-drop zone */}
                <div
                  onDragOver={event => event.preventDefault()}
                  onDrop={event => { event.preventDefault(); if (!isUploading) selectFiles(Array.from(event.dataTransfer.files)); }}
                  className="document-drop"
                >
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept={documentFormats.accept}
                    multiple
                    onChange={event => { selectFiles(Array.from(event.target.files || [])); event.target.value = ''; }}
                    hidden
                  />
                  <button className="button button-outlined" type="button" disabled={isUploading}
                    onClick={() => fileInputRef.current?.click()}>Choose files</button>
                  <p>Drop files here or select up to {batchLimit} at a time.</p>
                  <p>{documentFormats.label} · Up to 10 MiB per file</p>
                </div>

                {uploadItems.length > 0 && <ul className="upload-list">
                  {uploadItems.map(item => {
                    const indexed = item.documentId && collectionDocuments.find(doc => (doc.document_id || doc.id) === item.documentId);
                    const label = item.state === 'queued' && indexed ? displayStatus(indexed)
                      : { waiting: 'Waiting', uploading: 'Uploading', queued: 'Queued', duplicate: 'Already uploaded', failed: 'Failed' }[item.state];
                    return <li key={item.id}>
                    <div className="upload-item-heading"><span>{item.file.name}</span>
                      <strong>{label}</strong>
                    </div>
                    {(item.state === 'waiting' || item.state === 'failed') && <label className="field-label">
                      Document title
                      <input required maxLength={255} value={item.title} disabled={isUploading}
                        onChange={event => setUploadItems(previous => previous.map(value => value.id === item.id
                          ? { ...value, title: event.target.value } : value))} />
                    </label>}
                    {item.state === 'uploading' && <progress max={100} value={item.percent} aria-label={`Upload progress for ${item.title}`} />}
                    {item.error && <p className="inline-error">{item.error}</p>}
                    </li>;
                  })}
                </ul>}
                {!isGuest && uploadItems.length === 1 && pendingUploads.length > 0 && <label className="field-label">
                  Document reference <input value={uploadCircularNumber} maxLength={128} disabled={isUploading}
                    onChange={event => setUploadCircularNumber(event.target.value)} />
                </label>}
                <div className="phase8-actions">
                  <button className="button button-primary" type="submit" disabled={isUploading || !pendingUploads.length || !selectedColId}>
                    {isUploading ? 'Uploading…' : pendingUploads.length > 0 && pendingUploads.every(item => item.state === 'failed')
                      ? 'Retry failed uploads' : pendingUploads.length > 1 ? `Upload ${pendingUploads.length} documents` : 'Upload document'}
                  </button>
                  {isUploading && <button className="button button-outlined" type="button"
                    onClick={() => activeUpload.current?.abort()}>Stop upload</button>}
                </div>
              </form>
            </div>
          ) : (
            <div className="bg-slate-900/40 border border-slate-800 rounded-xl p-5 text-center text-xs text-slate-400">
              Your role ({userRole}) has read-only access. Only workspace Admins and Members can upload documents.
            </div>
          )}

          {/* Ingestion Jobs List */}
          <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <span>⚡</span>
                <span>Ingestion Pipeline Jobs</span>
              </h3>
              <span className="text-xs text-slate-400">{selectedJobs.length} {selectedJobs.length === 1 ? 'job' : 'jobs'}</span>
            </div>

            <div role="status" aria-atomic="true" className="sr-only">
              {jobStatusSummary ? `Ingestion jobs. ${jobStatusSummary}.` : ''}
            </div>
            <div role="alert" className={jobsError ? 'p-3 bg-rose-950/60 border border-rose-800/80 rounded-lg text-xs text-rose-300' : 'sr-only'}>
              {jobsError}
            </div>
            {retryNotice && <p role={retryNotice.error ? 'alert' : 'status'} className="text-xs text-slate-300">{retryNotice.message}</p>}

            {isJobsLoading ? (
              <div className="p-4 text-center text-xs text-slate-400 animate-pulse">
                Loading ingestion jobs...
              </div>
            ) : selectedJobs.length === 0 ? (
              <div className="p-4 text-center rounded-lg border border-dashed border-slate-800 text-xs text-slate-400">
                No ingestion jobs for this collection yet.
              </div>
            ) : (
              <div className="space-y-2">
                {selectedJobs.map((job) => {
                  const statusColors: Record<string, string> = {
                    queued: 'bg-amber-950/80 text-amber-300 border-amber-800/60',
                    processing: 'bg-cyan-950/80 text-cyan-300 border-cyan-800/60',
                    completed: 'bg-emerald-950/80 text-emerald-300 border-emerald-800/60',
                    failed: 'bg-rose-950/80 text-rose-300 border-rose-800/60',
                  };
                  const canRetry = !isGuest && canUpload && job.can_retry;
                  return (
                    <div
                      key={job.job_id || job.id || job.document_id}
                      className="p-3 bg-slate-950/60 border border-slate-800/80 rounded-lg flex items-center justify-between gap-3 text-xs"
                    >
                      <div className="min-w-0">
                        <p className="text-slate-200 truncate font-medium">
                          {collectionDocuments.find(doc => (doc.document_id || doc.id) === job.document_id)?.title || 'Uploaded document'}
                        </p>
                        <div className="text-[11px] text-slate-400 mt-0.5">
                          {job.status === 'failed' && (
                            <span className="text-rose-400 block text-[10px] mt-0.5">
                              {job.failure_message || 'Indexing failed. Check that the document opens and contains readable content.'}
                              {!canRetry && ' Upload a corrected or readable copy to try again.'}
                            </span>
                          )}
                        </div>
                        {canRetry && <button type="button" className="button button-outlined mt-2" disabled={!!retrying}
                          onClick={() => void retryIndexing(job)}>{retrying === job.job_id ? 'Scheduling retry…' : 'Retry indexing'}</button>}
                      </div>
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] font-semibold uppercase tracking-wider border shrink-0 ${
                          statusColors[job.status] || 'bg-slate-800 text-slate-300 border-slate-700'
                        }`}
                      >
                        {job.status === 'completed' ? 'Ready' : job.status === 'queued' && (job.attempt_count ?? job.retry_count) > 0 ? 'Retry scheduled'
                          : { queued: 'Queued', processing: 'Processing', failed: 'Failed', cancelled: 'Canceled', duplicate: 'Duplicate' }[job.status]}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Collection Documents Catalog */}
          <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <span>📄</span>
                <span>Documents</span>
              </h3>
              <span className="text-xs text-slate-400">{collectionDocuments.length} {collectionDocuments.length === 1 ? 'document' : 'documents'}</span>
            </div>
            {collectionDocuments.length > 0 && <div className="document-filters">
              <label className="field-label">Search documents
                <input type="search" value={documentFilter} onChange={event => { setDocumentFilter(event.target.value); setDocumentLimit(40); }} placeholder="Search by title" />
              </label>
              <label className="field-label">Format<select value={formatFilter} onChange={event => { setFormatFilter(event.target.value); setDocumentLimit(40); }}>
                <option value="">All formats</option>{[...new Set(collectionDocuments.map(doc => doc.format || 'pdf'))].sort()
                  .map(format => <option key={format} value={format}>{format.toUpperCase()}</option>)}
              </select></label>
              <label className="field-label">Status<select value={statusFilter} onChange={event => { setStatusFilter(event.target.value); setDocumentLimit(40); }}>
                <option value="">All statuses</option>{['Ready','Processing','Queued','Failed','Canceled'].map(value => <option key={value}>{value}</option>)}
              </select></label>
              <label className="field-label">Sort<select value={documentSort} onChange={event => setDocumentSort(event.target.value)}>
                <option value="recent">Newest first</option><option value="name">Name A–Z</option>
              </select></label>
            </div>}

            {deleteDocSuccess && (
              <div className="p-3 bg-emerald-950/60 border border-emerald-800/80 rounded-lg text-xs text-emerald-300">
                {deleteDocSuccess}
              </div>
            )}

            {deleteDocError && (
              <div className="p-3 bg-rose-950/60 border border-rose-800/80 rounded-lg text-xs text-rose-300">
                {deleteDocError}
              </div>
            )}

            {docsError && (
              <div className="p-3 bg-rose-950/60 border border-rose-800/80 rounded-lg text-xs text-rose-300">
                {docsError}
              </div>
            )}

            {isDocsLoading ? (
              <div className="p-4 text-center text-xs text-slate-400 animate-pulse">
                Loading documents catalog...
              </div>
            ) : collectionDocuments.length === 0 ? (
              <div className="p-4 text-center rounded-lg border border-dashed border-slate-800 text-xs text-slate-400">
                No documents uploaded yet in this collection.
              </div>
            ) : !filteredDocuments.length ? <p className="text-sm text-slate-400">No documents matching this filter.</p> : (
              <div className="space-y-2">
                {filteredDocuments.slice(0, documentLimit).map((doc) => {
                  const docKey = doc.document_id || doc.id || doc.title;
                  const formattedDate = doc.created_at
                    ? new Date(doc.created_at).toLocaleDateString(undefined, {
                        year: 'numeric',
                        month: 'short',
                        day: 'numeric',
                      })
                    : null;
                  const bytes = doc.file_size_bytes;
                  const fileSize = !bytes ? null : bytes >= 1024 * 1024
                    ? `${(bytes / (1024 * 1024)).toFixed(1)} MiB`
                    : `${Math.max(1, Math.round(bytes / 1024))} KiB`;

                  return (
                    <div
                      key={docKey}
                      className="document-row p-3 bg-slate-950/60 border border-slate-800/80 rounded-lg flex items-center justify-between gap-3 text-xs"
                    >
                      <div className="min-w-0">
                        <span className="font-semibold text-white">{doc.title}</span>
                        <div className="text-[11px] text-slate-400 mt-1 flex flex-wrap items-center gap-x-2">
                          <span>{(doc.format || 'pdf').toUpperCase()}</span>
                          {fileSize && <span>{fileSize}</span>}
                          {formattedDate && <span>{formattedDate}</span>}
                        </div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <span
                          className={`px-2 py-0.5 rounded text-[10px] font-semibold uppercase tracking-wider border ${
                            doc.is_published
                              ? 'bg-emerald-950/80 text-emerald-300 border-emerald-800/60'
                              : 'bg-amber-950/80 text-amber-300 border-amber-800/60'
                          }`}
                        >
                          {displayStatus(doc)}
                        </span>
                        {!isGuest && (
                          <button
                            onClick={() => handleDownloadDoc(doc.document_id || doc.id || '', `${doc.title}.${doc.format || 'pdf'}`)}
                            disabled={downloadingDocId === (doc.document_id || doc.id)}
                            className="px-2 py-1 bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white rounded text-[11px] transition cursor-pointer border border-slate-700"
                            title="Download original document"
                            aria-label={`Download ${doc.title}`}
                          >
                            {downloadingDocId === (doc.document_id || doc.id) ? '…' : <Icon name="download" size={16} />}
                          </button>
                        )}
                        {!isGuest && (canManage || canUpload) && (
                          <button
                            onClick={() => {
                              setDocumentToDelete(doc);
                              setDeleteDocError(null);
                            }}
                            className="px-2 py-1 bg-rose-950/40 hover:bg-rose-900/60 text-rose-300 hover:text-rose-100 rounded text-[11px] transition cursor-pointer border border-rose-800/60"
                            title="Delete this document permanently"
                            aria-label={`Delete ${doc.title}`}
                          >
                            <Icon name="trash" size={16} />
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
                {filteredDocuments.length > documentLimit && <button type="button" className="button button-outlined"
                  onClick={() => setDocumentLimit(documentLimit + 40)}>Show more documents</button>}
              </div>
            )}
          </div>
        </div>
      </div>

      {edit && <DeletionDialog titleId="edit-collection-heading" busy={isSaving} dismiss={() => setEdit(null)}>
        <h2 id="edit-collection-heading" className="page-heading">Edit collection</h2>
        <form className="space-y-3" onSubmit={saveCollection}>
          <label className="field-label">Collection name<input autoFocus value={edit.name} required minLength={2} maxLength={255}
            onChange={event => setEdit({ ...edit, name: event.target.value })} /></label>
          <label className="field-label">Description<textarea value={edit.description} rows={3} maxLength={2000}
            onChange={event => setEdit({ ...edit, description: event.target.value })} /></label>
          {editError && <p role="alert" className="inline-error">{editError}</p>}
          <div className="flex flex-wrap gap-2 justify-end"><button type="button" className="button button-outlined" disabled={isSaving} onClick={() => setEdit(null)}>Cancel</button>
            <button type="submit" className="button button-primary" disabled={isSaving || edit.name.trim().length < 2}>{isSaving ? 'Saving…' : 'Save changes'}</button></div>
        </form>
      </DeletionDialog>}
      {/* Document Deletion Confirmation Modal */}
      {documentToDelete && typeof document !== 'undefined' && createPortal(
        <DeletionDialog titleId="delete-document-heading" busy={isDeletingDoc} dismiss={() => { setDocumentToDelete(null); setDeleteDocError(null); }}>
            <div className="flex items-center gap-3 text-rose-400">
              <span className="text-2xl">⚠️</span>
              <h3 id="delete-document-heading" className="text-lg font-bold text-white">Delete Document</h3>
            </div>
            <p className="text-xs text-slate-300">
              Are you sure you want to permanently delete this document?
            </p>
            <div className="bg-slate-950 p-3 rounded-lg border border-slate-800 space-y-1">
              <div className="text-xs font-semibold text-white truncate">
                {documentToDelete.title}
              </div>
            </div>
            <div className="p-3 bg-amber-950/40 border border-amber-800/60 rounded-lg text-xs text-amber-300">
              This action permanently removes the stored document, extracted text, chunks, embeddings, and indices. The document will be immediately excluded from Ask AI retrieval.
            </div>
            {deleteDocError && (
              <div className="p-3 bg-rose-950/60 border border-rose-800/80 rounded-lg text-xs text-rose-300">
                {deleteDocError}
              </div>
            )}
            <div className="flex justify-end gap-3 pt-2">
              <button
                type="button"
                onClick={() => {
                  setDocumentToDelete(null);
                  setDeleteDocError(null);
                }}
                disabled={isDeletingDoc}
                className="px-4 py-2 text-xs font-medium text-slate-300 hover:text-white bg-slate-800 hover:bg-slate-700 rounded-lg transition cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmDeleteDocument}
                disabled={isDeletingDoc}
                className="px-4 py-2 text-xs font-bold text-white bg-rose-600 hover:bg-rose-500 disabled:opacity-50 rounded-lg transition shadow-md shadow-rose-900/30 cursor-pointer flex items-center gap-2"
              >
                {isDeletingDoc ? (
                  <>
                    <span className="animate-spin">⏳</span>
                    <span>Deleting...</span>
                  </>
                ) : (
                  <span>Delete Document</span>
                )}
              </button>
            </div>
        </DeletionDialog>,
        document.body
      )}

      {/* Collection Deletion Confirmation Modal */}
      {collectionToDelete && typeof document !== 'undefined' && createPortal(
        <DeletionDialog titleId="delete-collection-heading" busy={isDeletingCol} dismiss={() => { setCollectionToDelete(null); setTypedCollectionConfirmName(''); setDeleteColError(null); }}>
            <div className="flex items-center gap-3 text-rose-400">
              <span className="text-2xl">🚨</span>
              <h3 id="delete-collection-heading" className="text-lg font-bold text-white">Permanently Delete Collection</h3>
            </div>
            <p className="text-xs text-slate-300">
              Are you sure you want to delete the collection{' '}
              <strong className="text-white font-semibold">"{collectionToDelete.name}"</strong>?
            </p>
            <div className="p-3 bg-rose-950/40 border border-rose-800/60 rounded-lg text-xs text-rose-300">
              <strong>Warning:</strong> This action cannot be undone. All documents, ingestion records, indices, and query histories within this collection will be permanently deleted.
            </div>
            <div>
              <label htmlFor="confirm-collection-name" className="block text-xs font-medium text-slate-300 mb-1">
                To confirm, type <span className="font-mono text-cyan-400 select-all">{collectionToDelete.name}</span> below:
              </label>
              <input
                type="text"
                id="confirm-collection-name"
                value={typedCollectionConfirmName}
                onChange={(e) => setTypedCollectionConfirmName(e.target.value)}
                placeholder="Enter collection name to confirm"
                className="w-full px-3 py-2 bg-slate-950 border border-slate-700 rounded-lg text-xs text-white focus:border-rose-500 focus:outline-none"
              />
            </div>
            {deleteColError && (
              <div className="p-3 bg-rose-950/60 border border-rose-800/80 rounded-lg text-xs text-rose-300">
                {deleteColError}
              </div>
            )}
            <div className="flex justify-end gap-3 pt-2">
              <button
                type="button"
                onClick={() => {
                  setCollectionToDelete(null);
                  setTypedCollectionConfirmName('');
                  setDeleteColError(null);
                }}
                disabled={isDeletingCol}
                className="px-4 py-2 text-xs font-medium text-slate-300 hover:text-white bg-slate-800 hover:bg-slate-700 rounded-lg transition cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleConfirmDeleteCollection}
                disabled={
                  isDeletingCol ||
                  (typedCollectionConfirmName.trim().toLowerCase() !== collectionToDelete.name.trim().toLowerCase() &&
                   typedCollectionConfirmName.trim().toLowerCase() !== collectionToDelete.id.trim().toLowerCase())
                }
                className="px-4 py-2 text-xs font-bold text-white bg-rose-600 hover:bg-rose-500 disabled:opacity-50 rounded-lg transition shadow-md shadow-rose-900/30 cursor-pointer flex items-center gap-2"
              >
                {isDeletingCol ? (
                  <>
                    <span className="animate-spin">⏳</span>
                    <span>Deleting Collection...</span>
                  </>
                ) : (
                  <span>Permanently Delete Collection</span>
                )}
              </button>
            </div>
        </DeletionDialog>,
        document.body
      )}
    </div>
  );
}
