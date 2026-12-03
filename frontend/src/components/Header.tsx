import { useEffect, useRef, useState } from 'react';
import type { CollectionSummary } from '../types/query';
import { WorkspaceSelector } from './WorkspaceSelector';
import { UserNav } from './UserNav';
import { useAuth } from '../context/AuthContext';
import { Icon, type IconName } from './Icon';
import { ThemeToggle } from './ThemeToggle';
import { keepDialogFocus } from './dialogKeyboard';

export type NavTab = 'dashboard' | 'collections' | 'research' | 'history' | 'workspace' | 'session';

interface HeaderProps {
  apiStatus: 'checking' | 'connected' | 'disconnected';
  selectedCollection?: CollectionSummary | null;
  activeTab?: NavTab;
  onSelectTab?: (tab: NavTab) => void;
  onRetryHealth?: () => void;
  onNewResearch?: () => void;
  onCreateWorkspace?: () => void;
}

export const Header = ({ apiStatus, selectedCollection, activeTab = 'dashboard', onSelectTab,
  onRetryHealth, onNewResearch, onCreateWorkspace }: HeaderProps) => {
  const { isGuest, isAuthenticated } = useAuth();
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem('citenza-sidebar') === 'collapsed'; } catch { return false; }
  });
  const [isMenuOpen, setMenuOpen] = useState(false);
  const menu = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  function closeMenu() {
    menu.current?.close();
    setMenuOpen(false);
    if (isMenuOpen && !matchMedia('(min-width: 901px)').matches) opener.current?.focus();
  }
  const items: { id: NavTab; label: string; icon: IconName }[] = [
    { id: 'dashboard', label: 'Dashboard', icon: 'home' },
    { id: 'research', label: 'AI Research', icon: 'search' },
    { id: 'collections', label: 'Collections & Documents', icon: 'folder' },
    { id: 'history', label: 'Research History', icon: 'history' },
    ...(isGuest ? [] : [{ id: 'workspace' as const, label: 'Workspace Settings', icon: 'settings' as const }]),
    { id: 'session', label: isGuest ? 'Guest Session' : 'Account Settings', icon: 'user' },
  ];

  useEffect(() => {
    const dialog = menu.current;
    if (!isMenuOpen || !dialog) return;
    dialog.showModal();
    const desktop = matchMedia('(min-width: 901px)');
    const closeOnDesktop = () => { if (desktop.matches) setMenuOpen(false); };
    desktop.addEventListener('change', closeOnDesktop);
    return () => { desktop.removeEventListener('change', closeOnDesktop); if (dialog.open) dialog.close(); };
  }, [isMenuOpen]);

  function navigate(tab: NavTab) {
    closeMenu();
    onSelectTab?.(tab);
  }
  function navigation() {
    return <>
      <nav aria-label="Workspace navigation" className="shell-navigation">
        <button className="button button-primary sidebar-new" type="button" title="New research" aria-label="New research" onClick={() => {
          closeMenu();
          if (onNewResearch) onNewResearch(); else onSelectTab?.('research');
        }}><Icon name="plus" /><span>New research</span></button>
        <ul>
          {items.map(item => <li key={item.id}><button type="button" className="nav-link" onClick={() => navigate(item.id)}
            title={item.label} aria-label={item.label} aria-current={activeTab === item.id ? 'page' : undefined}>
            <Icon name={item.icon} /><span>{item.label}</span></button></li>)}
        </ul>
      </nav>
    </>;
  }
  const current = items.find(item => item.id === activeTab)?.label;
  return <>
    <a href="#main-content" className="skip-link">Skip to content</a>
    <aside className={'shell-sidebar' + (collapsed ? ' shell-sidebar-collapsed' : '')} aria-label="Desktop sidebar">
      <div className="sidebar-brand">
        <button type="button" className="brand" aria-label="Citenza dashboard" onClick={() => navigate('dashboard')}><span className="brand-mark"><Icon name="logo" /></span><span>Citenza</span></button>
        <button type="button" className="icon-button sidebar-collapse" aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} aria-expanded={!collapsed} onClick={() => {
            setCollapsed(!collapsed);
            try { localStorage.setItem('citenza-sidebar', collapsed ? 'expanded' : 'collapsed'); } catch { /* Session preference still applies. */ }
          }}><Icon name="panel" /></button>
      </div>
      {navigation()}
      <div className="sidebar-footer"><Icon name="lock" size={15} /><span>{isGuest ? 'Temporary guest workspace' : 'Private workspace'}</span></div>
    </aside>
    <header className="shell-header">
      <button type="button" ref={opener} className="icon-button mobile-menu-button" aria-label="Open navigation" aria-expanded={isMenuOpen} onClick={() => setMenuOpen(true)}><Icon name="menu" /></button>
      <div className="shell-breadcrumb"><span>{current}</span>{selectedCollection && <><span aria-hidden="true">/</span><strong>{selectedCollection.name}</strong></>}</div>
      <div className="shell-controls">
        {apiStatus === 'checking' && <span role="status" className="shell-connection">Connecting…</span>}
        {apiStatus === 'disconnected' && <button type="button" className="button button-quiet shell-connection" onClick={onRetryHealth}>Reconnect</button>}
        {!isGuest && isAuthenticated && <WorkspaceSelector onNavigate={tab => {
          navigate(tab);
          document.getElementById('main-content')?.focus({ preventScroll: true });
          window.scrollTo(0, 0);
        }} onCreateWorkspace={onCreateWorkspace} />}
        <ThemeToggle />
        {(!isGuest || activeTab !== 'session') && <UserNav onNavigateToSession={() => navigate('session')} />}
      </div>
    </header>
    {isMenuOpen && <dialog ref={menu} className="mobile-navigation" aria-labelledby="navigation-title" onKeyDown={keepDialogFocus} onCancel={event => { event.preventDefault(); closeMenu(); }}
      onClick={event => { if (event.target === event.currentTarget) closeMenu(); }}>
      <div className="mobile-navigation-inner">
        <div className="sidebar-brand"><span className="brand" id="navigation-title"><span className="brand-mark"><Icon name="logo" /></span>Citenza</span>
          <button type="button" className="icon-button" aria-label="Close navigation" onClick={closeMenu}><Icon name="close" /></button></div>
        {navigation()}
      </div>
    </dialog>}
  </>;
};
