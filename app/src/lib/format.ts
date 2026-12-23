const compact = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 });
const whole = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });

export const money = (v: number) => (Math.abs(v) >= 10_000 ? `$${compact.format(v)}` : `$${whole.format(v)}`);
export const count = (v: number) => (Math.abs(v) >= 10_000 ? compact.format(v) : whole.format(v));
export const pct = (v: number, digits = 1) => `${(v * 100).toFixed(digits)}%`;

/** "▲ 12.3% vs prior year" style change; returns null when there is nothing to compare with. */
export function change(current: number, previous: number): { text: string; up: boolean } | null {
  if (!previous) return null;
  const d = (current - previous) / previous;
  return { text: `${d >= 0 ? '▲' : '▼'} ${pct(Math.abs(d))}`, up: d >= 0 };
}

export function pointsChange(current: number, previous: number): { text: string; up: boolean } | null {
  if (!previous) return null;
  const d = (current - previous) * 100;
  return { text: `${d >= 0 ? '▲' : '▼'} ${Math.abs(d).toFixed(1)} pts`, up: d >= 0 };
}
