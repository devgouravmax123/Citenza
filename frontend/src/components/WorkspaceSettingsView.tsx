import { useEffect, useState, type FormEvent } from 'react';
import { useAuth } from '../context/AuthContext';
import { useWorkspace } from '../context/WorkspaceContext';
import type { Workspace, WorkspaceMember, WorkspaceRole } from '../types/workspace';
import { addWorkspaceMember, fetchWorkspaceMembers, removeWorkspaceMember } from '../api/client';
import { Icon } from './Icon';

interface WorkspaceSettingsViewProps {
  onOpenAuthModal?: (mode: 'login' | 'signup') => void;
  onCreateWorkspace?: () => void;
}

const assignableRoles = [
  { value: 'admin', label: 'Admin' },
  { value: 'member', label: 'Member' },
  { value: 'viewer', label: 'Viewer' },
] as const;
type AssignableRole = typeof assignableRoles[number]['value'];

function WorkspaceMembers({ workspace, token, userId }: { workspace: Workspace; token: string; userId?: string }) {
  const { id: workspaceId, current_user_role: role } = workspace;
  const canManage = role === 'owner' || role === 'admin';
  const [members, setMembers] = useState<WorkspaceMember[] | null>(null);
  const [loadError, setLoadError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [showAdd, setShowAdd] = useState(false);
  const [email, setEmail] = useState('');
  const [newRole, setNewRole] = useState<AssignableRole>('member');
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState<{ text: string; error?: boolean } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchWorkspaceMembers(workspaceId, token, controller.signal).then(list => {
      if (!controller.signal.aborted) setMembers(list);
    }).catch(err => {
      if (!controller.signal.aborted) setLoadError(err instanceof Error ? err.message : 'Could not load members.');
    });
    return () => controller.abort();
  }, [workspaceId, token, attempt]);

  async function addMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canManage || pending || !email.trim()) return;
    setPending(true);
    setNotice(null);
    try {
      const member = await addWorkspaceMember(workspaceId, { email: email.trim(), role: newRole }, token);
      setMembers(list => [...(list || []), member]);
      setNotice({ text: `Added ${member.user_full_name || member.user_email || email.trim()}.` });
      setEmail('');
      setNewRole('member');
      setShowAdd(false);
    } catch (err) {
      setNotice({ text: err instanceof Error ? err.message : 'Could not add the member.', error: true });
    } finally {
      setPending(false);
    }
  }

  function canRemove(member: WorkspaceMember) {
    return canManage && member.user_id !== userId && member.role !== 'owner'
      && (role === 'owner' || member.role !== 'admin');
  }

  async function removeMember(member: WorkspaceMember) {
    const name = member.user_full_name || member.user_email || 'this member';
    if (pending || !canRemove(member) || !window.confirm(`Remove ${name} from this workspace?`)) return;
    setPending(true);
    setNotice(null);
    try {
      await removeWorkspaceMember(workspaceId, member.user_id, token);
      setMembers(list => list?.filter(item => item.user_id !== member.user_id) ?? []);
      setNotice({ text: `Removed ${name}.` });
    } catch (err) {
      setNotice({ text: err instanceof Error ? err.message : 'Could not remove the member.', error: true });
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="library-panel workspace-members" aria-labelledby="workspace-members-title">
      <div className="workspace-panel-heading">
        <div>
          <h2 id="workspace-members-title" className="library-section-title"><Icon name="user" size={17} /> Members</h2>
          {members && <p className="form-note">{members.length} {members.length === 1 ? 'member' : 'members'}</p>}
        </div>
        {canManage && members && <button type="button" className="button button-outlined" aria-expanded={showAdd}
          aria-controls={showAdd ? 'add-workspace-member' : undefined}
          disabled={pending} onClick={() => { setShowAdd(open => !open); setNotice(null); }}>
          {showAdd ? 'Cancel' : <><Icon name="plus" size={17} /> Add member</>}
        </button>}
      </div>
      {showAdd && canManage && <form id="add-workspace-member" className="workspace-add-member" onSubmit={addMember}>
        <label className="field-label">Account email
          <input type="email" required placeholder="colleague@example.com" value={email}
            onChange={event => setEmail(event.target.value)} disabled={pending} />
        </label>
        <div className="field-label">
          <label htmlFor="workspace-new-role">Role</label>
          <select id="workspace-new-role" value={newRole} disabled={pending}
            onChange={event => setNewRole(event.target.value as AssignableRole)}>
            {assignableRoles.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
        </div>
        <button type="submit" className="button button-primary" disabled={pending || !email.trim()}>
          {pending ? 'Adding…' : 'Add to workspace'}
        </button>
      </form>}
      {notice && <p className={notice.error ? 'workspace-error' : 'form-note'} role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
      {loadError ? <div className="workspace-list-error">
        <p className="workspace-error" role="alert">{loadError}</p>
        <button type="button" className="button button-outlined" onClick={() => { setLoadError(''); setAttempt(value => value + 1); }}>Retry</button>
      </div> : members === null ? <p className="form-note" role="status">Loading members…</p>
        : members.length ? <ul className="workspace-member-list">
          {members.map(member => {
            const name = member.user_full_name || member.user_email || 'Member';
            return <li className="workspace-member" key={member.user_id}>
              <div className="workspace-member-info">
                <span className="workspace-member-avatar" aria-hidden="true">{name.slice(0, 1).toUpperCase()}</span>
                <div>
                  <strong>{name}</strong>{member.user_id === userId && <span className="form-note"> (you)</span>}
                  {member.user_email && member.user_email !== name && <p className="form-note">{member.user_email}</p>}
                </div>
              </div>
              <div className="workspace-member-actions">
                <span className="workspace-role-label">{member.role}</span>
                {canRemove(member) && <button type="button" className="button button-quiet workspace-error" disabled={pending}
                  aria-label={`Remove ${name}`} onClick={() => void removeMember(member)}>Remove</button>}
              </div>
            </li>;
          })}
        </ul> : <p className="form-note">No members to display.</p>}
    </section>
  );
}

const workspaceRoles: { role: WorkspaceRole; description: string }[] = [
  { role: 'owner', description: 'Manage workspace settings, members, collections, and documents.' },
  { role: 'admin', description: 'Manage collections and documents, and add members.' },
  { role: 'member', description: 'Upload documents and run research.' },
  { role: 'viewer', description: 'Run research and read sources.' },
];

export function WorkspaceSettingsView({ onOpenAuthModal, onCreateWorkspace }: WorkspaceSettingsViewProps) {
  const { user, token, isAuthenticated } = useAuth();
  const { workspaces, activeWorkspace, selectWorkspace, isWorkspacesLoading, workspacesError } = useWorkspace();

  return (
    <div className="management-view workspace-settings-view">
      <header className="view-heading">
        <div>
          <h1 className="page-heading">Workspace settings</h1>
          <p className="page-description">Manage your workspace and who has access.</p>
        </div>
        {isAuthenticated && onCreateWorkspace && <button type="button" className="button button-primary" onClick={onCreateWorkspace}>
          <Icon name="plus" size={17} /> New workspace
        </button>}
      </header>
      {!isAuthenticated ? <div className="library-empty">
        <Icon name="lock" size={22} />
        <p>Sign in to manage workspaces.</p>
        {onOpenAuthModal && <button type="button" className="button button-primary" onClick={() => onOpenAuthModal('login')}>Sign in</button>}
      </div> : <>
        {workspacesError && <p className="workspace-error" role="alert">{workspacesError}</p>}
        {isWorkspacesLoading && !activeWorkspace ? <p className="form-note" role="status">Loading workspaces…</p>
          : workspaces.length > 0 && <div className="workspace-settings-picker">
            <div className="field-label">
              <label htmlFor="settings-workspace">Workspace</label>
              <select id="settings-workspace" value={activeWorkspace?.id || ''} onChange={event => selectWorkspace(event.target.value)}>
                {!activeWorkspace && <option value="" disabled>Choose a workspace</option>}
                {workspaces.map(workspace => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}
              </select>
            </div>
            {activeWorkspace?.current_user_role && <span className="workspace-role-label">{activeWorkspace.current_user_role}</span>}
          </div>}
        {activeWorkspace && token ? <>
          <WorkspaceMembers key={activeWorkspace.id}
            workspace={activeWorkspace} token={token} userId={user?.id} />
          <details className="workspace-disclosure">
            <summary>Workspace details</summary>
            <dl>
              <dt>Slug</dt><dd>{activeWorkspace.slug}</dd>
              <dt>Workspace ID</dt><dd>{activeWorkspace.id}</dd>
              {activeWorkspace.description && <><dt>Description</dt><dd>{activeWorkspace.description}</dd></>}
            </dl>
          </details>
          <details className="workspace-disclosure">
            <summary>Role permissions</summary>
            <dl>{workspaceRoles.map(({ role, description }) => <div key={role}>
              <dt>{role}</dt><dd>{description}</dd>
            </div>)}</dl>
          </details>
        </> : !isWorkspacesLoading && <div className="library-empty">
          <Icon name="folder" size={26} />
          <h2>{workspaces.length ? 'Choose a workspace' : 'No workspaces yet'}</h2>
          <p>{workspaces.length ? 'Select a workspace to see its members.' : 'Create a workspace to organize collections and share access.'}</p>
        </div>}
      </>}
    </div>
  );
}
