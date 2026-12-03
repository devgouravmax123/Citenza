import { useLayoutEffect, useRef, useState, type FormEvent } from 'react';
import { useWorkspace } from '../context/WorkspaceContext';
import { Icon } from './Icon';
import { keepDialogFocus } from './dialogKeyboard';

interface CreateWorkspaceDialogProps {
  onClose: () => void;
  onCreated: () => void;
}

export function CreateWorkspaceDialog({ onClose, onCreated }: CreateWorkspaceDialogProps) {
  const { createNewWorkspace } = useWorkspace();
  const dialog = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState('');
  const [slug, setSlug] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');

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

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || name.trim().length < 2) return;
    const slugBase = name.toLowerCase().replace(/[^a-z0-9]+/g, '-').slice(0, 90).replace(/^-|-$/g, '');
    setPending(true);
    setError('');
    try {
      await createNewWorkspace({
        name: name.trim(),
        slug: slug.trim() || `${slugBase || 'workspace'}-${crypto.randomUUID().slice(0, 8)}`,
      });
      onCreated();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create the workspace.');
    } finally {
      setPending(false);
    }
  }

  return (
    <dialog className="auth-dialog" ref={dialog} aria-labelledby="create-workspace-title" onKeyDown={keepDialogFocus}
      onCancel={event => { event.preventDefault(); if (!pending) onClose(); }}>
      <div className="workspace-dialog-content">
        <div className="workspace-panel-heading">
          <h2 id="create-workspace-title" className="library-section-title">New workspace</h2>
          <button type="button" className="icon-button" aria-label="Close" onClick={onClose} disabled={pending}><Icon name="close" /></button>
        </div>
        <form className="workspace-dialog-form" onSubmit={submit}>
          <label className="field-label">Workspace name
            <input required autoFocus minLength={2} maxLength={100} placeholder="e.g. Research team"
              value={name} onChange={event => setName(event.target.value)} disabled={pending} />
          </label>
          <details className="workspace-disclosure">
            <summary>Custom workspace slug</summary>
            <label className="field-label">Slug (optional)
              <input maxLength={100} minLength={2} pattern="[a-z0-9]+(?:-[a-z0-9]+)*"
                placeholder="research-team" value={slug} onChange={event => setSlug(event.target.value.toLowerCase())}
                onInvalid={event => event.currentTarget.closest('details')?.setAttribute('open', '')} disabled={pending} />
            </label>
          </details>
          {error && <p className="workspace-error" role="alert">{error}</p>}
          <div className="workspace-dialog-actions">
            <button type="button" className="button button-outlined" disabled={pending} onClick={onClose}>Cancel</button>
            <button type="submit" className="button button-primary" disabled={pending || name.trim().length < 2}>
              {pending ? 'Creating…' : 'Create workspace'}
            </button>
          </div>
        </form>
      </div>
    </dialog>
  );
}
