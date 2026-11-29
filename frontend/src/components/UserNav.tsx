import { useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { AuthModal } from './AuthModal';
import { Icon } from './Icon';

interface UserNavProps {
  onNavigateToSession?: () => void;
}

export function UserNav({ onNavigateToSession }: UserNavProps) {
  const { user, isAuthenticated, isGuest, endGuestSession, logout } = useAuth();
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authMode, setAuthMode] = useState<'login' | 'signup'>('login');

  const handleOpenAuth = (mode: 'login' | 'signup') => {
    setAuthMode(mode);
    setIsAuthModalOpen(true);
  };

  // If Guest Mode
  if (isGuest) {
    return (
      <div className="account-controls">
        <button
          onClick={onNavigateToSession}
          className="icon-button"
          aria-label="Guest session settings"
          title="Inspect guest session quotas and data deletion"
        >
          <Icon name="user" />
        </button>

        <button
          onClick={() => { if (window.confirm('End this guest session? Access to its documents and history will be revoked.')) void endGuestSession(); }}
          className="button button-quiet session-exit"
          title="End guest session"
        >
          End Session
        </button>

      </div>
    );
  }

  // If Registered User
  if (isAuthenticated && user) {
    const initial = (user.full_name || user.email || 'U').charAt(0).toUpperCase();
    return (
      <div className="account-controls">
        <button type="button"
          onClick={onNavigateToSession}
          className="button button-quiet"
          title="Account settings"
          aria-label="Account settings"
        >
          <span className="account-avatar" aria-hidden="true">
            {initial}
          </span>
          <span className="account-name">{user.full_name || user.email}</span>
        </button>
        <button
          onClick={() => logout()}
          className="button button-quiet session-exit"
          title="Sign out of your session"
        >
          Sign Out
        </button>
      </div>
    );
  }

  // If Unauthenticated
  return (
    <>
      <div className="flex items-center gap-2">
        <button
          onClick={() => handleOpenAuth('login')}
          className="px-3 py-1.5 text-xs font-medium text-slate-300 hover:text-white bg-slate-800 hover:bg-slate-700 rounded-lg transition border border-slate-700 cursor-pointer"
        >
          Sign In
        </button>
        <button
          onClick={() => handleOpenAuth('signup')}
          className="hidden sm:inline-flex px-3 py-1.5 text-xs font-semibold text-slate-950 bg-gradient-to-r from-teal-400 to-cyan-500 hover:from-teal-300 hover:to-cyan-400 rounded-lg transition shadow-sm cursor-pointer"
        >
          Sign Up
        </button>
      </div>
      <AuthModal
        isOpen={isAuthModalOpen}
        onClose={() => setIsAuthModalOpen(false)}
        defaultMode={authMode}
      />
    </>
  );
}
