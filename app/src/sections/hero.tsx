import query from '@/queries/overview.dax?raw';
import { Kpi, LiveBadge } from '@/components/ui';
import { num, useDax } from '@/lib/dax';
import { count, money, pct } from '@/lib/format';

export function Hero() {
  const { rows, isLoading } = useDax(query);
  const r = rows[0] ?? {};
  return (
    <header id="top" className="pt-xxxl">
      <LiveBadge />
      <h1 className="mt-l font-heading text-hero-900 leading-hero-900 font-semibold tracking-tight md:text-hero-1000 md:leading-hero-1000">
        Retail AI Lakehouse
      </h1>
      <p className="mt-l text-500 leading-500 text-muted-foreground" style={{ maxWidth: '46rem' }}>
        Contoso orders land in Snowflake, dbt keeps their history right, Snowflake Cortex reads loyalty sign-ups and
        reviews inside the pipeline, and Microsoft Fabric mirrors the governed tables. Every number on this page is
        queried live from the Direct Lake semantic model.
      </p>
      <div className="mt-xxxl grid gap-m sm:grid-cols-2 lg:grid-cols-4">
        <Kpi label="Net sales, all years" value={money(num(r.net_sales))} tone="money" loading={isLoading}
          sub={`${count(num(r.orders))} orders · ${count(num(r.customers))} customers`} />
        <Kpi label="Loyalty members" value={count(num(r.members))} tone="volume" loading={isLoading}
          sub={`${count(num(r.golden))} found as new people by entity resolution`} />
        <Kpi label="Reviews tied to one product" value={pct(num(r.product_match))} tone="rate" loading={isLoading}
          sub={`${count(num(r.reviews))} reviews in 4 languages, read by an LLM`} />
        <Kpi label="Forecast error, 8 weeks ahead" value={pct(num(r.wape_lgbm))} tone="negative" loading={isLoading}
          sub={`seasonal naive: ${pct(num(r.wape_sn))}`} />
      </div>
    </header>
  );
}
