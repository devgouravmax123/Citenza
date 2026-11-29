import { useEffect, useState } from 'react';
import { Icon } from './Icon';

export function ThemeToggle() {
  const [theme, setTheme] = useState<'light' | 'dark'>(() =>
    typeof document !== 'undefined' && document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light');
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const label = theme === 'dark' ? 'Use light theme' : 'Use dark theme';
  return <button type="button" className="icon-button theme-toggle" title={label} aria-label={label}
    onClick={() => {
      const next = theme === 'dark' ? 'light' : 'dark';
      setTheme(next);
      try { localStorage.setItem('citenza-theme', next); } catch { /* Theme still applies for this session. */ }
    }}><Icon name={theme === 'dark' ? 'sun' : 'moon'} /></button>;
}
