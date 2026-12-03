import { useEffect, useId, useRef, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useWorkspace } from '../context/WorkspaceContext';
import { Icon } from './Icon';

interface WorkspaceSelectorProps {
  onNavigate?: (tab: 'collections' | 'workspace') => void;
  onCreateWorkspace?: () => void;
}

export function WorkspaceSelector({ onNavigate, onCreateWorkspace }: WorkspaceSelectorProps) {
  const { isAuthenticated } = useAuth();
  const { workspaces, activeWorkspace, selectWorkspace, isWorkspacesLoading, workspacesError, refreshWorkspaces } = useWorkspace();
  const [isOpen, setIsOpen] = useState(false);
  const menuId = useId();
  const selector = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!isOpen) return;
    function closeOutside(event: PointerEvent) {
      if (event.target instanceof Node && !selector.current?.contains(event.target)) setIsOpen(false);
    }
    document.addEventListener('pointerdown', closeOutside);
    return () => document.removeEventListener('pointerdown', closeOutside);
  }, [isOpen]);

  if (!isAuthenticated) return <span className="form-note">Public Demo Mode</span>;

  function closeMenu() {
    trigger.current?.focus();
    setIsOpen(false);
  }

  return (
    <div className="workspace-selector" ref={selector}
      onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setIsOpen(false); }}
      onKeyDown={event => {
        if (event.key === 'Escape' && isOpen) {
          event.stopPropagation();
          closeMenu();
        }
      }}>
      <button ref={trigger} type="button" className="button button-outlined workspace-trigger"
        aria-expanded={isOpen} aria-controls={isOpen ? menuId : undefined}
        title="Select active workspace" onClick={() => {
          if (!isOpen) void refreshWorkspaces();
          setIsOpen(!isOpen);
        }}>
        <Icon name="folder" size={16} />
        <span className="workspace-trigger-name">{activeWorkspace?.name || 'Workspaces'}</span>
        {activeWorkspace?.current_user_role && <span className="workspace-role-label">{activeWorkspace.current_user_role}</span>}
        <Icon name="down" size={15} />
      </button>

      {isOpen && <div id={menuId} className="workspace-popover">
        <p className="workspace-popover-label">Switch workspace</p>
        {workspacesError && <p className="form-note workspace-popover-label" role="alert">{workspacesError}</p>}
        {workspaces.length ? <ul className="workspace-choices" aria-label="Your workspaces" aria-busy={isWorkspacesLoading}>
            {workspaces.map(workspace => {
              const selected = workspace.id === activeWorkspace?.id;
              return <li key={workspace.id}>
                <button type="button" className="workspace-menu-item" aria-current={selected || undefined}
                  onClick={() => { closeMenu(); selectWorkspace(workspace.id); }}>
                  <span>{workspace.name}</span>
                  <span className="workspace-role-label workspace-choice-role">{workspace.current_user_role}</span>
                  {selected && <Icon name="check" size={16} />}
                </button>
              </li>;
            })}
          </ul> : isWorkspacesLoading ? <p className="form-note workspace-popover-label" role="status">Loading workspaces…</p>
            : !workspacesError && <p className="form-note workspace-popover-label">No workspaces yet.</p>}
        <nav className="workspace-shortcuts" aria-label="Workspace shortcuts">
          {activeWorkspace && onNavigate && <button type="button" className="workspace-menu-item"
            onClick={() => { closeMenu(); onNavigate('collections'); }}>
            <Icon name="source" size={17} /><span>Collections &amp; Documents</span>
          </button>}
          {onNavigate && <button type="button" className="workspace-menu-item"
            onClick={() => { closeMenu(); onNavigate('workspace'); }}>
            <Icon name="settings" size={17} /><span>Workspace Settings</span>
          </button>}
          {onCreateWorkspace && <button type="button" className="workspace-menu-item workspace-create-action"
            onClick={() => { closeMenu(); onCreateWorkspace(); }}>
            <Icon name="plus" size={17} /><span>New workspace</span>
          </button>}
        </nav>
      </div>}
    </div>
  );
}
