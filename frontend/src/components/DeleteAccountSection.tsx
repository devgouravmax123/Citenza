import { useLayoutEffect, useRef, useState, type FormEvent } from 'react';
import { useAuth } from '../context/AuthContext';
import { keepDialogFocus } from './dialogKeyboard';

export function DeleteAccountSection({ onDeleted }: { onDeleted?: () => void }) {
  const { deleteAccount, user } = useAuth();
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const dialogRef = useRef<HTMLDialogElement>(null);

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!open || !dialog) return;
    dialog.showModal();
    return () => { if (dialog.open) dialog.close(); };
  }, [open]);

  function close() {
    setOpen(false);
    setPassword('');
    setError('');
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!password || pending) return;
    setPending(true);
    setError('');
    try {
      await deleteAccount(password);
      close();
      onDeleted?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete your account.');
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="library-panel account-deletion" aria-labelledby="delete-account-heading">
      <div className="space-y-1">
        <h2 id="delete-account-heading" className="library-section-title">Delete account</h2>
        <p className="form-note">Permanently remove your account, research history, and workspaces you own.</p>
      </div>
      <button type="button" className="button button-outlined account-delete-button" onClick={() => setOpen(true)}>
        Delete account
      </button>
      {open && (
        <dialog ref={dialogRef} role="alertdialog" className="auth-dialog"
          aria-labelledby="delete-account-title" aria-describedby="delete-account-summary"
          onKeyDown={keepDialogFocus}
          onCancel={event => { event.preventDefault(); if (!pending) close(); }}>
          <div className="workspace-dialog-content space-y-4">
            <h2 id="delete-account-title" className="library-section-title">Permanently delete your account?</h2>
            <p id="delete-account-summary" className="form-note">
              This deletes your research history and every workspace you own, including their shared documents.
              Workspaces owned by others keep their documents. You’ll need to sign up again to use Citenza.
            </p>
            <form className="workspace-dialog-form" onSubmit={submit}>
              <input type="hidden" name="username" autoComplete="username" value={user?.email || ''} />
              <label className="field-label">Confirm your password
                <input type="password" name="password" autoComplete="current-password" required maxLength={128}
                  value={password} onChange={event => setPassword(event.target.value)} disabled={pending} />
              </label>
              {error && <p className="workspace-error" role="alert">{error}</p>}
              <div className="workspace-dialog-actions">
                <button type="button" className="button button-outlined" onClick={close} autoFocus disabled={pending}>
                  Cancel
                </button>
                <button type="submit" className="button button-outlined account-delete-button" disabled={pending || !password}>
                  {pending ? 'Deleting account…' : 'Permanently delete account'}
                </button>
              </div>
            </form>
          </div>
        </dialog>
      )}
    </section>
  );
}
