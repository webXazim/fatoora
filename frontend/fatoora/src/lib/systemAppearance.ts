/** Read-only system appearance. This repository owns its implementation. */
export type SystemAppearance = 'light' | 'dark';

export function getSystemAppearance(): SystemAppearance {
  return window.matchMedia?.('(prefers-color-scheme: dark)')?.matches ? 'dark' : 'light';
}

export function subscribeSystemAppearance(listener: () => void): () => void {
  const query = window.matchMedia?.('(prefers-color-scheme: dark)');
  query?.addEventListener?.('change', listener);
  return () => query?.removeEventListener?.('change', listener);
}

function applySystemAppearance() {
  // The attribute is for non-CSS consumers only; media queries own the palette.
  const root = document.documentElement;
  const next = getSystemAppearance();
  if (root.dataset.theme && root.dataset.theme !== next && typeof window.requestAnimationFrame === 'function') {
    // Change surface and foreground together, without a mixed-palette transition.
    root.dataset.appearanceChanging = 'true';
    window.requestAnimationFrame(() => window.requestAnimationFrame(() => {
      delete root.dataset.appearanceChanging;
    }));
  }
  root.dataset.theme = next;
}

applySystemAppearance();
subscribeSystemAppearance(applySystemAppearance);
