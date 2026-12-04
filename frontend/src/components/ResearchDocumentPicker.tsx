import { useEffect, useState } from 'react';
import { fetchCollectionDocuments, fetchGuestDocuments } from '../api/client';

interface Props {
  collectionId: string;
  workspaceId: string | null;
  token: string;
  selected: string[];
  onChange: (ids: string[]) => void;
  disabled: boolean;
}

export function ResearchDocumentPicker({ collectionId, workspaceId, token, selected, onChange, disabled }: Props) {
  const [open, setOpen] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [documents, setDocuments] = useState<{ id: string; title: string; created_at: string }[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [filter, setFilter] = useState('');

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    const { signal } = controller;
    const request = workspaceId
      ? fetchCollectionDocuments(workspaceId, collectionId, token, signal)
          .then(items => items.filter(item => item.is_published).map(item => ({ ...item, id: item.document_id })))
      : fetchGuestDocuments(token, signal)
          .then(items => items.filter(item => item.collection_id === collectionId && item.is_published));
    request.then(items => {
      if (!signal.aborted) { setDocuments(items); setFailed(false); }
    }).catch(() => {
      if (!signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [open, attempt, collectionId, workspaceId, token]);

  const titleCounts = new Map<string, number>();
  for (const doc of documents ?? []) titleCounts.set(doc.title, (titleCounts.get(doc.title) ?? 0) + 1);
  const visible = documents?.filter(doc => doc.title.toLocaleLowerCase().includes(filter.trim().toLocaleLowerCase()));
  return (
    <details className="research-file-picker" onToggle={event => setOpen(event.currentTarget.open)}>
      <summary>{selected.length ? `${selected.length} selected ${selected.length === 1 ? 'file' : 'files'}` : 'Whole collection'}</summary>
      <fieldset disabled={disabled} className="research-file-options">
        <legend className="sr-only">Files to search</legend>
        <div className="research-file-actions">
          <span>Choose files</span>
          {selected.length > 0 && <button className="text-action" type="button" onClick={() => onChange([])}>Use whole collection</button>}
        </div>
        {failed && <p role="alert">Couldn’t load indexed files. <button className="text-action" type="button"
          onClick={() => { setFailed(false); setAttempt(value => value + 1); }}>Try again</button></p>}
        {!documents && !failed && <p role="status">Loading indexed files…</p>}
        {documents?.length === 0 && <p>No files are ready to search yet.</p>}
        {documents && documents.length > 8 && <input type="search" aria-label="Filter files" placeholder="Filter files"
          value={filter} onChange={event => setFilter(event.target.value)} />}
        {selected.length >= 100 && <p>Choose up to 100 files, or use the whole collection.</p>}
        {visible && visible.length > 0 && <div className="research-file-checks">
          {visible.map(doc => {
            const checked = selected.includes(doc.id);
            return <label key={doc.id}><input type="checkbox" checked={checked} disabled={!checked && selected.length >= 100}
              onChange={() => onChange(checked ? selected.filter(id => id !== doc.id) : [...selected, doc.id])} />
              <span>{doc.title}{(titleCounts.get(doc.title) ?? 0) > 1 ? ` · ${new Date(doc.created_at).toLocaleString()}` : ''}</span>
            </label>;
          })}
        </div>}
        {visible?.length === 0 && !!documents?.length && <p>No files match your search.</p>}
      </fieldset>
    </details>
  );
}
