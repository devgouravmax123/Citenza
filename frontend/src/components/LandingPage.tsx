import { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { AuthModal } from './AuthModal';
import { Icon } from './Icon';
import { ThemeToggle } from './ThemeToggle';
import { SourceCodeLink } from './SourceCodeLink';
import { useDocumentFormats } from '../hooks/useDocumentFormats';

interface LandingPageProps {
  onStartGuest?: () => void;
  onOpenAuth?: (mode: 'login' | 'signup') => void;
}

export function LandingPage({ onStartGuest, onOpenAuth }: LandingPageProps) {
  const { startGuestSession, isLoading: isAuthLoading, guestNotice } = useAuth();
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authMode, setAuthMode] = useState<'login' | 'signup'>('login');
  const [isStartingGuest, setIsStartingGuest] = useState(false);
  const [guestError, setGuestError] = useState<string | null>(null);
  const [advanced, setAdvanced] = useState(false);
  const documentFormats = useDocumentFormats();
  useEffect(() => {
    const controller = new AbortController();
    import('../api/research').then(api => api.fetchResearchStatus(controller.signal))
      .then(status => { if (!controller.signal.aborted) setAdvanced(status.enabled); }).catch(() => undefined);
    return () => controller.abort();
  }, []);

  const handleOpenAuth = (mode: 'login' | 'signup') => {
    if (onOpenAuth) {
      onOpenAuth(mode);
    } else {
      setAuthMode(mode);
      setIsAuthModalOpen(true);
    }
  };

  const handleStartGuest = async () => {
    setIsStartingGuest(true);
    setGuestError(null);
    try {
      if (onStartGuest) {
        onStartGuest();
      } else {
        await startGuestSession();
      }
    } catch (err) {
      setGuestError(err instanceof Error ? err.message : 'Failed to initialize guest session.');
    } finally {
      setIsStartingGuest(false);
    }
  };

  return (
    <div className="landing">
      <a href="#main-content" className="skip-link">Skip to content</a>
      <header className="landing-header">
        <a href="#" className="brand" aria-label="Citenza home"><span className="brand-mark"><Icon name="logo" /></span>Citenza</a>
        <div className="landing-auth"><ThemeToggle /><button type="button" className="button button-quiet" onClick={() => handleOpenAuth('login')}>Sign In</button>
          <button type="button" className="button button-outlined" onClick={() => handleOpenAuth('signup')}>Sign Up</button></div>
      </header>
      <main id="main-content" tabIndex={-1} className="landing-main">
        <section className="landing-hero">
          <div>
            <h1>Research you can<br className="landing-break" /> trace to the source.</h1>
            <p>Build a private collection, ask questions across your documents, and inspect the exact passages behind cited answers.</p>
            <div className="landing-actions">
              <button type="button" className="button button-primary" onClick={handleStartGuest} disabled={isStartingGuest || isAuthLoading}>
                {isStartingGuest ? 'Starting guest session…' : 'Continue as Guest'}<Icon name="arrow" />
              </button>
              <button type="button" className="button button-outlined" onClick={() => handleOpenAuth('signup')}>Create an account</button>
            </div>
            <p className="landing-note"><Icon name="lock" size={15} /> Temporary guest access with upload and query limits.</p>
            {guestNotice && <p role="status" className="landing-note">{guestNotice}</p>}
            {guestError && <p role="alert" className="inline-error">{guestError}</p>}
          </div>
          <aside className="getting-started" aria-label="First research workflow">
            <h2>From documents to evidence</h2>
            <ol><li><strong>Create a collection</strong><span>Start with an empty account or guest workspace.</span></li>
              <li><strong>Upload your sources</strong><span>{documentFormats.label}. Research begins after indexing.</span></li>
              <li><strong>Ask and inspect</strong><span>{advanced
                ? 'Ask a quick question, compare documents, or verify an explicit claim.'
                : 'Open cited excerpts and follow them to their source locations.'}</span></li></ol>
          </aside>
        </section>
        <section className="landing-features" aria-label="How Citenza works">
          <div><Icon name="folder" /><h2>Organize collections</h2><p>Keep related reports, technical manuals and policies together in a workspace.</p></div>
          <div><Icon name="search" /><h2>Research across sources</h2><p>Compare what documents say, with gaps and partial answers made explicit.</p></div>
          <div><Icon name="source" /><h2>Inspect the evidence</h2><p>Read cited excerpts and open authorized documents at the referenced page.</p></div>
        </section>
      </main>
      <footer className="landing-footer"><span>Citenza</span><SourceCodeLink /></footer>
      <AuthModal isOpen={isAuthModalOpen} onClose={() => setIsAuthModalOpen(false)} defaultMode={authMode} />
    </div>
  );
}
