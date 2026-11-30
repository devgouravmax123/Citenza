import { Icon } from './Icon';
import { useId } from 'react';
import { setTheme, useThemeSettings, type ThemePreference } from '../theme';

export function ThemeToggle() {
  const { theme } = useThemeSettings();
  const label = theme === 'dark' ? 'Use light theme' : 'Use dark theme';
  return <button type="button" className="icon-button theme-toggle" title={label} aria-label={label}
    onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}><Icon name={theme === 'dark' ? 'sun' : 'moon'} /></button>;
}

export function ThemePreferenceField() {
  const { mode } = useThemeSettings();
  const id = useId();
  return <div className="field-label"><label htmlFor={id}>Theme</label>
    <select id={id} value={mode} onChange={event => setTheme(event.target.value as ThemePreference)}>
      <option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option>
    </select>
  </div>;
}
