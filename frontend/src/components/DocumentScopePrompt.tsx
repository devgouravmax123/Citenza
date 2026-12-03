import { useEffect, useState } from 'react';
import { fetchCollectionDocuments, fetchGuestDocuments } from '../api/client';

interface DocumentScopePromptProps {
  collectionId: string;
  workspaceId: string | null;
  token: string;
  onSelect: (documentId: string) => void;
}

interface SourceOption {
  id: string;
  title: string;
  created_at: string;
}

export function DocumentScopePrompt({ collectionId, workspaceId, token, onSelect }: DocumentScopePromptProps) {
  const [documents, setDocuments] = useState<SourceOption[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [selectedId, setSelectedId] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const load = async () => {
      try {
        const sources = workspaceId
          ? (await fetchCollectionDocuments(workspaceId, collectionId, token, signal))
            .filter(doc => doc.is_published)
            .map(doc => ({ ...doc, id: doc.document_id }))
          : (await fetchGuestDocuments(token, signal))
            .filter(doc => doc.collection_id === collectionId && doc.is_published);
        if (!signal.aborted) {
          setDocuments(sources);
          if (sources.length === 1) setSelectedId(sources[0].id);
        }
      } catch {
        if (!signal.aborted) setLoadFailed(true);
      }
    };
    void load();
    return () => controller.abort();
  }, [attempt, collectionId, workspaceId, token]);

  const titleCounts = new Map<string, number>();
  for (const doc of documents ?? []) titleCounts.set(doc.title, (titleCounts.get(doc.title) ?? 0) + 1);

  return <section className="state-panel document-scope" aria-labelledby="document-scope-title">
    <h2 id="document-scope-title">Which document did you mean?</h2>
    {loadFailed && <div className="document-scope-controls">
      <p role="alert">Couldn’t load the documents in this collection.</p>
      <button type="button" className="button button-outlined" onClick={() => {
        setLoadFailed(false);
        setAttempt(value => value + 1);
      }}>Try again</button>
    </div>}
    {!loadFailed && !documents && <p role="status">Loading documents…</p>}
    {documents?.length === 0 && <p role="status">No documents are ready to search in this collection.</p>}
    {documents && documents.length > 0 && <form className="document-scope-controls" onSubmit={event => {
      event.preventDefault();
      if (documents.some(doc => doc.id === selectedId)) onSelect(selectedId);
    }}>
      <select className="source-selector" aria-label="Document" value={selectedId}
        onChange={event => setSelectedId(event.target.value)} required>
        <option value="" disabled>Choose a document</option>
        {documents.map(doc => <option key={doc.id} value={doc.id}>
          {doc.title}{(titleCounts.get(doc.title) ?? 0) > 1 ? ` · ${new Date(doc.created_at).toLocaleString()}` : ''}
        </option>)}
      </select>
      <button type="submit" className="button button-primary" disabled={!selectedId}>Ask about this document</button>
    </form>}
  </section>;
}
