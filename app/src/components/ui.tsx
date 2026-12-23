import type { VegaLiteConfig, VisualizationSpec } from '@microsoft/fabric-visuals';
import { VegaVisual, useCssTheme } from '@microsoft/fabric-visuals';
import type { CSSProperties, ReactNode } from 'react';

import type { Meaning } from '@/hooks/use-palette';
import { cn } from '@/lib/utils';

export function LiveBadge({ className }: { className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-s font-monospace text-100 uppercase tracking-wider text-muted-foreground', className)}>
      <span className="relative flex icon-size-100 items-center justify-center">
        <span className="absolute inline-flex size-2 animate-ping rounded-full bg-[var(--color-volume)] opacity-60" />
        <span className="relative inline-flex size-2 rounded-full bg-[var(--color-volume)]" />
      </span>
      live · Direct Lake
    </span>
  );
}

export function SectionTitle({ n, title, kicker, children }: { n: string; title: string; kicker: string; children?: ReactNode }) {
  return (
    <div className="mb-xxl flex flex-wrap items-end justify-between gap-l">
      <div>
        <p className="font-monospace text-200 text-muted-foreground">
          {n} · {kicker}
        </p>
        <h2 className="mt-s font-heading text-hero-800 leading-hero-800 font-semibold tracking-tight">{title}</h2>
      </div>
      {children}
    </div>
  );
}

const TONE: Record<Meaning, string> = {
  money: 'var(--color-money)',
  volume: 'var(--color-volume)',
  rate: 'var(--color-rate)',
  negative: 'var(--color-negative)',
  baseline: 'var(--color-baseline)',
  actual: 'var(--color-actual)',
};

export function Kpi({
  label,
  value,
  sub,
  tone,
  loading,
}: {
  label: string;
  value: string;
  sub?: ReactNode;
  tone: Meaning;
  loading?: boolean;
}) {
  return (
    <div
      className="relative overflow-hidden rounded-3xl border border-border bg-card p-xl"
      style={{ '--tone': TONE[tone] } as CSSProperties}
    >
      <span className="absolute inset-y-0 left-0 w-1 bg-[var(--tone)]" aria-hidden />
      <p className="font-monospace text-100 uppercase tracking-wider text-muted-foreground">{label}</p>
      {loading ? (
        <div className="mt-s h-9 w-28 animate-pulse rounded-lg bg-border" />
      ) : (
        <p className="mt-s font-numeric text-hero-800 leading-hero-800 font-semibold tracking-tight">{value}</p>
      )}
      {sub && <div className="mt-xs text-200 text-muted-foreground">{sub}</div>}
    </div>
  );
}

export function Delta({ d, label = 'vs prior year', goodWhenUp = true }: { d: { text: string; up: boolean } | null; label?: string; goodWhenUp?: boolean }) {
  if (!d) return <span>no prior-year data</span>;
  const good = d.up === goodWhenUp;
  return (
    <span>
      <span className={cn('font-medium', good ? 'text-foreground' : 'text-[var(--color-negative)]')}>{d.text}</span> {label}
    </span>
  );
}

export function Panel({
  title,
  caption,
  className,
  loading,
  error,
  empty,
  children,
}: {
  title: string;
  caption?: string;
  className?: string;
  loading?: boolean;
  error?: string;
  empty?: boolean;
  children: ReactNode;
}) {
  return (
    <section className={cn('flex flex-col rounded-3xl border border-border bg-card p-xl', className)}>
      <h3 className="font-heading text-400 font-semibold">{title}</h3>
      {caption && <p className="mt-xs text-200 text-muted-foreground">{caption}</p>}
      <div className="mt-l min-h-[220px] flex-1">
        {loading ? (
          <div className="h-full min-h-[220px] animate-pulse rounded-2xl bg-border/60" />
        ) : error ? (
          <div className="rounded-xl border border-destructive/40 bg-destructive/10 p-l text-300 text-destructive">{error}</div>
        ) : empty ? (
          <div className="flex h-full items-center justify-center text-300 text-muted-foreground">No data</div>
        ) : (
          children
        )}
      </div>
    </section>
  );
}

export function Chart({ spec, height = 240 }: { spec: VisualizationSpec; height?: number }) {
  const theme = useCssTheme();
  return <VegaVisual spec={spec} theme={theme} style={{ height, width: '100%' }} />;
}

/** Shared Vega-Lite config: Inter, recessive axes and grid. */
export function chartConfig(p: { ink: string; muted: string; grid: string }): VegaLiteConfig {
  return {
    font: 'Inter, -apple-system, sans-serif',
    background: 'transparent',
    view: { stroke: null },
    axis: {
      labelColor: p.muted,
      titleColor: p.muted,
      labelFontSize: 11,
      titleFontSize: 11,
      titleFontWeight: 500,
      gridColor: p.grid,
      gridDash: [2, 3],
      domainColor: p.grid,
      tickColor: p.grid,
    },
    legend: { labelColor: p.muted, titleColor: p.muted, labelFontSize: 11, orient: 'top', symbolType: 'circle' },
    bar: { cornerRadiusEnd: 4 },
    line: { strokeWidth: 2 },
  };
}
