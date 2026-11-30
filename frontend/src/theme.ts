import { useSyncExternalStore } from 'react';

export type ThemePreference = 'system' | 'light' | 'dark';
const key = 'citenza-theme';
const change = 'citenza-theme-change';
let sessionPreference: ThemePreference | undefined;

function preference(): ThemePreference {
  if (sessionPreference) return sessionPreference;
  try {
    const saved = localStorage.getItem(key);
    return saved === 'light' || saved === 'dark' ? saved : 'system';
  } catch { return 'system'; }
}

export function appliedTheme() {
  const selected = preference();
  return selected === 'system' ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : selected;
}

export function applyTheme() {
  document.documentElement.dataset.theme = appliedTheme();
}

export function setTheme(next: ThemePreference) {
  try { localStorage.setItem(key, next); sessionPreference = undefined; }
  catch { sessionPreference = next; }
  applyTheme();
  window.dispatchEvent(new Event(change));
}

function subscribe(update: () => void) {
  const system = matchMedia('(prefers-color-scheme: dark)');
  const sync = () => { applyTheme(); update(); };
  window.addEventListener(change, sync);
  window.addEventListener('storage', sync);
  system.addEventListener('change', sync);
  return () => {
    window.removeEventListener(change, sync);
    window.removeEventListener('storage', sync);
    system.removeEventListener('change', sync);
  };
}

export function useThemeSettings() {
  const mode = useSyncExternalStore(subscribe, preference, () => 'system' as ThemePreference);
  const theme = useSyncExternalStore(subscribe, appliedTheme, () => 'light');
  return { mode, theme };
}
