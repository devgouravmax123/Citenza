import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import type { GuestSessionStatusResponse } from '../types/guest';
import { DeleteAccountSection } from './DeleteAccountSection';
import { keepDialogFocus } from './dialogKeyboard';
import { ThemePreferenceField } from './ThemeToggle';

interface SessionSettingsViewProps {
  onOpenAuthModal?: (mode: 'login' | 'signup') => void;
  onSessionEnded?: () => void;
}

export function SessionSettingsView({ onOpenAuthModal, onSessionEnded }: SessionSettingsViewProps) {
  const { isAuthenticated, user, logout, guestSession, endGuestSession, refreshGuestStatus } = useAuth();

  if (isAuthenticated && user) {
    return (
      <div className="workspace-settings-view max-w-4xl mx-auto">
        <header className="view-heading"><h1 className="page-heading">Account settings</h1></header>
        <section className="library-panel space-y-4" aria-labelledby="account-profile-heading">
          <h2 id="account-profile-heading" className="library-section-title">Profile</h2>
          <dl className="account-details">
            <div>
              <dt>Name</dt>
              <dd>{user.full_name || 'Not provided'}</dd>
            </div>
            <div>
              <dt>Email</dt>
              <dd>{user.email}</dd>
            </div>
            <div>
              <dt>Account role</dt>
              <dd className="capitalize">{user.role || 'Member'}</dd>
            </div>
            <div>
              <dt>Account status</dt>
              <dd>{user.is_active ? 'Active' : 'Inactive'}</dd>
            </div>
          </dl>
        </section>

        <section className="library-panel settings-appearance"><ThemePreferenceField /></section>
        <div className="account-signout">
          <p className="form-note">Your workspace data stays available when you sign back in.</p>
          <button type="button" className="button button-outlined" onClick={() => logout()}>Sign out</button>
        </div>
        <DeleteAccountSection onDeleted={onSessionEnded} />
      </div>
    );
  }

  if (!guestSession) return null;

  return (
    <GuestSessionSettings
      session={guestSession}
      onOpenAuthModal={onOpenAuthModal}
      onSessionEnded={onSessionEnded}
      endSession={endGuestSession}
      refreshStatus={refreshGuestStatus}
    />
  );
}

interface GuestSessionSettingsProps extends SessionSettingsViewProps {
  session: GuestSessionStatusResponse;
  endSession: () => Promise<unknown>;
  refreshStatus: () => Promise<void>;
}

const expiryFormatter = new Intl.DateTimeFormat(undefined, {
  month: 'short',
  day: 'numeric',
  hour: 'numeric',
  minute: '2-digit',
});

const storageFormatter = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });

function formatStorage(bytes: number) {
  if (bytes === 0) return '0 MiB';
  if (bytes < 1024) return storageFormatter.format(bytes) + ' B';
  if (bytes < 1024 ** 2) return storageFormatter.format(bytes / 1024) + ' KiB';
  return storageFormatter.format(bytes / 1024 ** 2) + ' MiB';
}

function formatTimeLeft(milliseconds: number) {
  if (milliseconds <= 0) return 'Expired';
  const minutes = Math.floor(milliseconds / 60_000);
  if (minutes === 0) return 'Less than a minute';
  const hours = Math.floor(minutes / 60);
  return hours ? hours + 'h ' + (minutes % 60) + 'm' : minutes + ' min';
}

export function GuestSessionSettings({
  session,
  endSession,
  refreshStatus,
  onOpenAuthModal,
  onSessionEnded,
}: GuestSessionSettingsProps) {
  const [millisecondsLeft, setMillisecondsLeft] = useState(() => session.time_remaining_seconds * 1000);
  const [refreshing, setRefreshing] = useState(false);
  const [showConfirmation, setShowConfirmation] = useState(false);
  const [ending, setEnding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const confirmDialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const deadline = performance.now() + session.time_remaining_seconds * 1000;
    const interval = window.setInterval(() => setMillisecondsLeft(deadline - performance.now()), 1000);
    return () => window.clearInterval(interval);
  }, [session]);

  useLayoutEffect(() => {
    const dialog = confirmDialog.current;
    if (!showConfirmation || !dialog) return;
    dialog.showModal();
    return () => { if (dialog.open) dialog.close(); };
  }, [showConfirmation]);

  const expiry = new Date(session.expires_at);
  const { quotas } = session;
  const usage = [
    ['Collections', session.collections_count + ' of ' + quotas.max_collections],
    ['Documents', session.documents_count + ' of ' + quotas.max_documents],
    ['Upload storage', formatStorage(session.bytes_uploaded) + ' of ' + formatStorage(quotas.max_upload_bytes)],
    ['Research queries', session.queries_count + ' of ' + quotas.max_queries],
  ];

  async function refresh() {
    setRefreshing(true);
    try {
      await refreshStatus();
    } finally {
      setRefreshing(false);
    }
  }

  function closeConfirmation() {
    setShowConfirmation(false);
    setError(null);
  }

  async function confirmEnd() {
    setEnding(true);
    setError(null);
    try {
      await endSession();
      closeConfirmation();
      onSessionEnded?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not end the guest session. Try again.');
    } finally {
      setEnding(false);
    }
  }

  return (
    <div className="workspace-settings-view max-w-4xl mx-auto">
      <header className="view-heading">
        <h1 className="page-heading">Guest session</h1>
      </header>

      <section className="library-panel guest-session-summary" aria-labelledby="guest-expiry-heading">
        <div className="guest-session-row">
          <div>
            <h2 id="guest-expiry-heading" className="library-section-title">Time remaining</h2>
            <p className="guest-session-countdown">{formatTimeLeft(millisecondsLeft)}</p>
            <p className="form-note">Expires <time dateTime={session.expires_at}>{expiryFormatter.format(expiry)}</time></p>
          </div>
          <button type="button" className="button button-quiet" disabled={refreshing} onClick={refresh}>
            {refreshing ? 'Refreshing…' : 'Refresh status'}
          </button>
        </div>
        <div className="guest-session-usage">
          <h3 className="library-section-title">Session usage</h3>
          <dl className="guest-usage-list">
            {usage.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </div>
      </section>

      <section className="guest-session-options" aria-label="Guest session options">
        <div className="guest-session-theme">
          <ThemePreferenceField />
        </div>
        {onOpenAuthModal && (
          <div className="guest-session-row">
            <p className="form-note">Upload your documents again after signing up.</p>
            <button type="button" className="button button-outlined" onClick={() => onOpenAuthModal('signup')}>
              Create account
            </button>
          </div>
        )}
        <div className="guest-session-row">
          <p className="form-note">Ending this session removes access to its documents and research history.</p>
          <button type="button" className="button button-quiet guest-session-end" onClick={() => setShowConfirmation(true)}>
            End guest session
          </button>
        </div>
      </section>

      {showConfirmation && (
        <dialog ref={confirmDialog} className="auth-dialog" role="alertdialog"
          aria-labelledby="guest-end-title" aria-describedby="guest-end-summary" onKeyDown={keepDialogFocus}
          onCancel={event => { event.preventDefault(); if (!ending) closeConfirmation(); }}
          onClick={event => { if (event.target === event.currentTarget && !ending) closeConfirmation(); }}>
          <div className="workspace-dialog-content space-y-4">
            <h2 id="guest-end-title" className="library-section-title">End this guest session?</h2>
            <p id="guest-end-summary" className="form-note">
              You’ll lose access to your guest documents and research history immediately. File cleanup may continue afterward.
            </p>
            {error && <p className="workspace-error" role="alert">{error}</p>}
            <div className="workspace-dialog-actions">
              <button type="button" className="button button-outlined" autoFocus disabled={ending} onClick={closeConfirmation}>
                Cancel
              </button>
              <button type="button" className="button button-outlined guest-session-end" disabled={ending} onClick={confirmEnd}>
                {ending ? 'Ending session…' : 'End session'}
              </button>
            </div>
          </div>
        </dialog>
      )}
    </div>
  );
}
