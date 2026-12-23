import { useState } from 'react';

import categoryQuery from '@/queries/sales-by-category.dax?raw';
import monthQuery from '@/queries/sales-by-month.dax?raw';
import kpiQuery from '@/queries/sales-kpis.dax?raw';
import yearsQuery from '@/queries/sales-years.dax?raw';
import { Chart, Delta, Kpi, Panel, SectionTitle, chartConfig } from '@/components/ui';
import { usePalette } from '@/hooks/use-palette';
import { num, useDax } from '@/lib/dax';
import { change, count, money, pct, pointsChange } from '@/lib/format';
import { cn } from '@/lib/utils';

const withYear = (q: string, y: number) => q.replaceAll('{{YEAR}}', String(y));

export function Sales() {
  const [year, setYear] = useState(2023);
  const p = usePalette();
  const years = useDax(yearsQuery).rows.map((r) => num(r.year)).filter((y) => y >= 2016);
  const kpis = useDax(withYear(kpiQuery, year));
  const months = useDax(withYear(monthQuery, year));
  const cats = useDax(withYear(categoryQuery, year));
  const k = kpis.rows[0] ?? {};

  const monthly = months.rows.flatMap((r) => [
    { month: r.month, order: num(r.month_number), series: `${year}`, value: num(r.net_sales) },
    { month: r.month, order: num(r.month_number), series: `${year - 1}`, value: num(r.net_sales_py) },
  ]);

  return (
    <section id="sales" className="scroll-mt-[96px]">
      <SectionTitle n="01" kicker="dbt · SCD Type 2 · point in time" title="Sales">
        <div role="tablist" aria-label="Year" className="flex flex-wrap gap-xs rounded-full border border-border bg-card p-xs">
          {years.map((y) => (
            <button
              key={y}
              role="tab"
              aria-selected={y === year}
              onClick={() => setYear(y)}
              className={cn(
                'rounded-full px-m py-xs font-monospace text-200 transition-colors focus-visible:outline-2 focus-visible:outline-ring',
                y === year ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground',
              )}
            >
              {y}
            </button>
          ))}
        </div>
      </SectionTitle>
      <div className="grid gap-m sm:grid-cols-2 lg:grid-cols-4">
        <Kpi label="Net sales" tone="money" value={money(num(k.net_sales))} loading={kpis.isLoading}
          sub={<Delta d={change(num(k.net_sales), num(k.net_sales_py))} />} />
        <Kpi label="Gross margin" tone="rate" value={pct(num(k.margin))} loading={kpis.isLoading}
          sub={<Delta d={pointsChange(num(k.margin), num(k.margin_py))} />} />
        <Kpi label="Orders" tone="volume" value={count(num(k.orders))} loading={kpis.isLoading}
          sub={<Delta d={change(num(k.orders), num(k.orders_py))} />} />
        <Kpi label="Average order value" tone="money" value={money(num(k.aov))} loading={kpis.isLoading}
          sub={<Delta d={change(num(k.aov), num(k.aov_py))} />} />
      </div>
      <div className="mt-m grid gap-m lg:grid-cols-5">
        <Panel className="lg:col-span-3" title={`Net sales by month, ${year} vs ${year - 1}`}
          caption={year === 2024 ? 'Sales run through April 20, 2024; the prior year stops on the same day.' : 'Prior year in gray.'}
          loading={months.isLoading} error={months.error} empty={!monthly.length}>
          <Chart height={260} spec={{
            data: { values: monthly },
            mark: { type: 'bar', cornerRadiusEnd: 4 },
            encoding: {
              x: { field: 'month', type: 'ordinal', sort: { field: 'order' }, title: null, axis: { labelAngle: 0 } },
              xOffset: { field: 'series', sort: [`${year}`, `${year - 1}`] },
              y: { field: 'value', type: 'quantitative', title: null, axis: { format: '$.2s', tickCount: 4 } },
              color: { field: 'series', type: 'nominal', title: null,
                scale: { domain: [`${year}`, `${year - 1}`], range: [p.money, p.baseline] } },
              tooltip: [{ field: 'month' }, { field: 'series', title: 'Year' }, { field: 'value', format: '$,.0f', title: 'Net sales' }],
            },
            config: chartConfig(p),
          }} />
        </Panel>
        <Panel className="lg:col-span-2" title="Net sales by category" caption={`${year}`}
          loading={cats.isLoading} error={cats.error} empty={!cats.rows.length}>
          <Chart height={260} spec={{
            data: { values: cats.rows.map((r) => ({ category: r.category, value: num(r.net_sales) })) },
            encoding: {
              y: { field: 'category', type: 'nominal', sort: '-x', title: null },
              x: { field: 'value', type: 'quantitative', title: null, axis: { format: '$.2s', tickCount: 3 },
                scale: { domainMax: Math.max(0, ...cats.rows.map((r) => num(r.net_sales))) * 1.2 } },
            },
            layer: [
              { mark: { type: 'bar', color: p.money, cornerRadiusEnd: 4 },
                encoding: { tooltip: [{ field: 'category' }, { field: 'value', format: '$,.0f', title: 'Net sales' }] } },
              { mark: { type: 'text', align: 'left', dx: 4, color: p.muted, fontSize: 11 },
                encoding: { text: { field: 'value', format: '$.3s' } } },
            ],
            config: chartConfig(p),
          }} />
        </Panel>
      </div>
    </section>
  );
}
