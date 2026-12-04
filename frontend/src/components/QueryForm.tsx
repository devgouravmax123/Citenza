import { useState, type FormEvent } from 'react';
import type { QueryRequest, CollectionSummary } from '../types/query';
import { Icon } from './Icon';
import { ResearchDocumentPicker } from './ResearchDocumentPicker';

interface QueryFormProps {
  isLoading: boolean;
  onSubmit: (params: QueryRequest) => void;
  collections?: CollectionSummary[];
  selectedCollectionId?: string;
  onSelectCollection?: (id: string) => void;
  isCollectionsLoading?: boolean;
  collectionsError?: string | null;
  onCancel?: () => void;
  onBrowseCollections?: () => void;
  onRetryCollections?: () => void;
  initialQuery?: string;
  initialTopK?: number;
  initialIncludeSuperseded?: boolean;
  initialDocumentIds?: string[];
  researchToken?: string | null;
  workspaceId?: string | null;
}

const GENERAL_EXAMPLE_QUERIES = [
  {
    label: 'Key Findings & Conclusions',
    query: 'What are the key findings and conclusions?',
    top_k: 5,
    include_superseded: false,
  },
  {
    label: 'Obligations & Timelines',
    query: 'What obligations and timelines are established?',
    top_k: 5,
    include_superseded: false,
  },
  {
    label: 'Compliance & Reporting',
    query: 'Summarize the compliance and reporting requirements.',
    top_k: 5,
    include_superseded: false,
  },
  {
    label: 'Architecture & Principles',
    query: 'What are the core principles and data domain ownership model in the Data Mesh architecture?',
    top_k: 5,
    include_superseded: false,
  },
];

export const QueryForm = ({
  isLoading,
  onSubmit,
  collections = [],
  selectedCollectionId = '',
  onSelectCollection,
  isCollectionsLoading = false,
  collectionsError = null,
  onCancel, onBrowseCollections, onRetryCollections,
  initialQuery = '',
  initialTopK = 5,
  initialIncludeSuperseded = false,
  initialDocumentIds = [],
  researchToken = null,
  workspaceId = null,
}: QueryFormProps) => {
  const [query, setQuery] = useState(initialQuery);
  const [topK, setTopK] = useState<number>(initialTopK);
  const [includeSuperseded, setIncludeSuperseded] = useState<boolean>(initialIncludeSuperseded);
  const [clientError, setClientError] = useState<string | null>(null);
  const [scope, setScope] = useState({ collectionId: selectedCollectionId, ids: initialDocumentIds });
  const selectedDocuments = scope.collectionId === selectedCollectionId ? scope.ids : [];

  const charCount = query.length;
  const trimmedLength = query.trim().length;

  const isTooLong = charCount > 500;
  const isValid = trimmedLength >= 2 && charCount <= 500;

  const currentCollection = collections.find((c) => c.collection_id === selectedCollectionId);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (isLoading || isCollectionsLoading || !currentCollection || currentCollection.status !== 'active') return;
    if (!isValid) {
      if (trimmedLength < 2) {
        setClientError('Query must contain at least 2 non-whitespace characters.');
      } else if (isTooLong) {
        setClientError('Query cannot exceed 500 characters.');
      }
      return;
    }

    setClientError(null);
    onSubmit({
      query: query.trim(),
      top_k: topK,
      include_superseded: includeSuperseded,
      collection_id: selectedCollectionId,
      ...(selectedDocuments.length > 0 && { document_ids: selectedDocuments }),
    });
  };

  const handleApplyExample = (example: { query: string; top_k: number; include_superseded: boolean }) => {
    setQuery(example.query);
    setTopK(example.top_k);
    setIncludeSuperseded(example.include_superseded);
    setClientError(null);
  };

  const canAsk = !isLoading && !isCollectionsLoading && currentCollection?.status === 'active';
  return (
    <div className="composer">
      <form onSubmit={handleSubmit}>
        <div className="composer-top">
          <label htmlFor="collection-select"><Icon name="folder" size={16} /> Collection</label>
          <select id="collection-select" value={selectedCollectionId}
            onChange={event => {
              setScope({ collectionId: event.target.value, ids: [] });
              onSelectCollection?.(event.target.value);
            }}
            disabled={isCollectionsLoading || !collections.length}>
            {collections.length ? collections.map(collection => <option key={collection.collection_id} value={collection.collection_id}>{collection.name}</option>)
              : <option value="">{isCollectionsLoading ? 'Loading collections…' : 'No collections available'}</option>}
          </select>
          {researchToken && currentCollection?.status === 'active' && <ResearchDocumentPicker
            key={JSON.stringify([workspaceId, selectedCollectionId])} collectionId={selectedCollectionId}
            workspaceId={workspaceId} token={researchToken} selected={selectedDocuments} disabled={isLoading}
            onChange={ids => setScope({ collectionId: selectedCollectionId, ids })} />}
        </div>
        {collectionsError && <div className="composer-notice" role="status">{collectionsError} {onRetryCollections && <button className="text-action" type="button" onClick={onRetryCollections}>Retry catalog</button>}</div>}
        {!collectionsError && !isCollectionsLoading && !collections.length && <div className="composer-notice">Create a collection and add documents to start researching. {onBrowseCollections && <button className="text-action" type="button" onClick={onBrowseCollections}>Open collections</button>}</div>}
        {currentCollection && currentCollection.status !== 'active' && <div className="composer-notice">This collection is unavailable for research.</div>}
        <label htmlFor="query-input" className="sr-only">Research question</label>
        <textarea id="query-input" name="query" rows={3} value={query} disabled={isLoading}
          placeholder="What would you like to find in your documents?"
          aria-invalid={Boolean(clientError || isTooLong)}
          aria-describedby={clientError ? 'query-error' : undefined}
          onChange={event => { setQuery(event.target.value); setClientError(null); }} />
        {clientError && <p className="inline-error" id="query-error" role="alert">{clientError}</p>}
        <div className="composer-bottom">
          <details className="research-options">
            <summary>Options</summary>
            <div>
              <label htmlFor="top-k-select">Passage depth</label>
              <select id="top-k-select" value={topK} onChange={event => setTopK(Number(event.target.value))} disabled={isLoading}>
                {Array.from({ length: 10 }, (_, index) => index + 1).map(number => <option key={number} value={number}>{number} passages</option>)}
              </select>
              <label className="include-archive"><input id="include-superseded-toggle" type="checkbox" checked={includeSuperseded}
                onChange={event => setIncludeSuperseded(event.target.checked)} disabled={isLoading} /> Include archived versions</label>
            </div>
          </details>
          <div className="composer-submit">
            <span className={isTooLong ? 'inline-error' : ''}>{charCount}/500</span>
            {isLoading && onCancel ? <button type="button" className="button button-outlined" onClick={onCancel}>Cancel request</button>
              : <button type="submit" className="button button-primary" disabled={!canAsk || !isValid}>Ask question <Icon name="arrow" size={17} /></button>}
          </div>
        </div>
      </form>
      {!initialQuery && canAsk && <div className="starter-questions" aria-label="Question starters">
        {GENERAL_EXAMPLE_QUERIES.slice(0, 3).map(example => <button key={example.label} type="button"
          onClick={() => { handleApplyExample(example); document.getElementById('query-input')?.focus(); }}>{example.label}<Icon name="arrow" size={14} /></button>)}
      </div>}
    </div>
  );
};
