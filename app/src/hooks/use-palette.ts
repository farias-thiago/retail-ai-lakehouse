import { useSyncExternalStore } from 'react';

export type Meaning = 'money' | 'volume' | 'rate' | 'negative' | 'baseline' | 'actual';
type Palette = Record<Meaning, string> & { ink: string; muted: string; grid: string };

const read = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

let snapshot: Palette | undefined;
let key = '';

function current(): Palette {
  // Re-read only when the theme class or host appearance changed (keeps the snapshot stable for React).
  const k = `${document.documentElement.className}|${document.documentElement.getAttribute('data-appearance')}`;
  if (!snapshot || k !== key) {
    key = k;
    snapshot = {
      money: read('--color-money'),
      volume: read('--color-volume'),
      rate: read('--color-rate'),
      negative: read('--color-negative'),
      baseline: read('--color-baseline'),
      actual: read('--color-actual'),
      ink: read('--color-foreground'),
      muted: read('--color-muted-foreground'),
      grid: read('--color-border'),
    };
  }
  return snapshot;
}

function subscribe(onChange: () => void) {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'data-appearance'] });
  return () => observer.disconnect();
}

/**
 * The semantic chart colors from global.css (one color per meaning, the same as the Power BI report).
 * Vega renders SVG and cannot resolve var(), so the values are read from the DOM, and read again whenever the
 * theme class on <html> changes (the toggle flips it in an effect, after the render that asked for the colors).
 */
export function usePalette(): Palette {
  return useSyncExternalStore(subscribe, current);
}
