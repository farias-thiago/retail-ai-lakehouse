import kpiQuery from '@/queries/loyalty-kpis.dax?raw';
import monthQuery from '@/queries/loyalty.dax?raw';
import { Chart, Kpi, Panel, SectionTitle, chartConfig } from '@/components/ui';
import { usePalette } from '@/hooks/use-palette';
import { num, useDax } from '@/lib/dax';
import { count, money, pct } from '@/lib/format';

export function Loyalty() {
  const p = usePalette();
  const kpis = useDax(kpiQuery);
  const months = useDax(monthQuery);
  const k = kpis.rows[0] ?? {};
  return (
    <section id="loyalty" className="scroll-mt-[96px]">
      <SectionTitle n="02" kicker="Snowflake Cortex · entity resolution" title="Customers & loyalty" />
      <div className="grid gap-m lg:grid-cols-5">
        <div className="grid gap-m sm:grid-cols-2 lg:col-span-2 lg:grid-cols-1">
          <Kpi label="Loyalty members" tone="volume" value={count(num(k.members))} loading={kpis.isLoading}
            sub={`${count(num(k.golden))} of them new people, matched to no existing customer`} />
          <Kpi label="Member share of 2024 sales" tone="rate" value={pct(num(k.share_2024))} loading={kpis.isLoading}
            sub="membership taken from the customer version valid on each order date" />
          <Kpi label="Member net sales, 2024" tone="money" value={money(num(k.member_sales_2024))} loading={kpis.isLoading}
            sub="sales made after enrollment" />
        </div>
        <Panel className="lg:col-span-3" title="Member share of net sales by month, 2024"
          caption="Sign-ups are resolved to customers as they arrive; enrollment opens a new SCD2 version, so earlier orders stay non-member."
          loading={months.isLoading} error={months.error} empty={!months.rows.length}>
          <Chart height={300} spec={{
            data: { values: months.rows.map((r) => ({ month: r.month, order: num(r.month_number), share: num(r.member_share) })) },
            encoding: {
              x: { field: 'month', type: 'ordinal', sort: { field: 'order' }, title: null, axis: { labelAngle: 0 } },
              y: { field: 'share', type: 'quantitative', title: null, axis: { format: '.0%', tickCount: 4 } },
            },
            layer: [
              { mark: { type: 'bar', color: p.rate, cornerRadiusEnd: 4, width: { band: 0.55 } },
                encoding: { tooltip: [{ field: 'month' }, { field: 'share', format: '.1%', title: 'Member share' }] } },
              { mark: { type: 'text', dy: -8, color: p.muted, fontSize: 12 }, encoding: { text: { field: 'share', format: '.1%' } } },
            ],
            config: chartConfig(p),
          }} />
        </Panel>
      </div>
    </section>
  );
}
