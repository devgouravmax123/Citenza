import type { KeyboardEvent } from 'react';

export function keepDialogFocus(event: KeyboardEvent<HTMLDialogElement>) {
  if (event.key !== 'Tab' || !event.currentTarget.open) return;
  const targets = Array.from(event.currentTarget.querySelectorAll<HTMLElement>(
    'button, [href], input, select, textarea, [tabindex], iframe',
  )).filter(element => element.tabIndex >= 0 && !element.matches(':disabled') &&
    element.getClientRects().length > 0 && getComputedStyle(element).visibility !== 'hidden');
  const edge = event.shiftKey ? targets[0] : targets.at(-1);
  if (document.activeElement !== edge) return;
  event.preventDefault();
  (event.shiftKey ? targets.at(-1) : targets[0])?.focus();
}
