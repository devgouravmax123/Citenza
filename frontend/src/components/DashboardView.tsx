import type { CollectionSummary } from '../types/query';
import type { NavTab } from './Header';
import { useAuth } from '../context/AuthContext';
import { useWorkspace } from '../context/WorkspaceContext';
import { Icon } from './Icon';

interface DashboardViewProps {
  collections: CollectionSummary[];
  onNavigate: (tab: NavTab) => void;
  onSelectCollectionAndResearch: (collectionId: string) => void;
  onOpenAuthModal?: (mode: 'login' | 'signup') => void;
}

export function DashboardView({ collections, onNavigate, onSelectCollectionAndResearch }: DashboardViewProps) {
  const { isGuest, isAuthenticated } = useAuth();
  const { activeWorkspace, isCollectionsLoading } = useWorkspace();
  return <div className="workspace-overview">
    <section className="overview-heading">
      <span className="research-mark"><Icon name="folder" size={22} /></span>
      <h1 className="page-heading">{activeWorkspace?.name || (isGuest ? 'Guest workspace' : 'Your workspace')}</h1>
      <p className="page-description">Start a question, manage source documents or revisit research from this workspace.</p>
      <div className="landing-actions">
        <button className="button button-primary" type="button" onClick={() => onNavigate('research')}><Icon name="plus" /> New research</button>
        <button className="button button-outlined" type="button" onClick={() => onNavigate('collections')}>Manage documents</button>
      </div>
      {!isGuest && !isAuthenticated && <p className="source-note">Public access</p>}
    </section>
    <section className="overview-collections" aria-labelledby="overview-collections">
      <header><h2 id="overview-collections">Collections</h2>
        <button className="button button-quiet" type="button" onClick={() => onNavigate('collections')}>View collections <Icon name="arrow" size={16} /></button></header>
      {isCollectionsLoading ? <p role="status">Loading workspace collections…</p>
        : collections.length ? <ul>{collections.map(collection => <li key={collection.collection_id}>
          <Icon name="folder" /><div><strong>{collection.name}</strong>{collection.description && <p>{collection.description}</p>}</div>
          <button className="button button-outlined" type="button" onClick={() => onSelectCollectionAndResearch(collection.collection_id)}>Research</button>
        </li>)}</ul> : <p>No collections yet. Create one to organize and research your PDFs.</p>}
    </section>
  </div>;
}
