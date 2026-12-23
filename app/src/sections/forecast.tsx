import backtestQuery from '@/queries/forecast-backtest.dax?raw';
import nextQuery from '@/queries/forecast-next.dax?raw';
import regionQuery from '@/queries/forecast-regions.dax?raw';
import { Chart, Panel, SectionTitle, chartConfig } from '@/components/ui';
import { usePalette } from '@/hooks/use-palette';
import { num, useDax } from '@/lib/dax';

export function Forecast() {
  const p = usePalette();
  const backtest = useDax(backtestQuery);
  const regions = useDax(regionQuery);
  const next = useDax(nextQuery);
  const lines = backtest.rows.flatMap((r) => [
    { week: r.week, series: 'Actual', units: num(r.actual) },
    { week: r.week, series: 'LightGBM', units: num(r.lightgbm) },
    { week: r.week, series: 'Seasonal naive', units: num(r.seasonal_naive) },
  ]);
  const wape = regions.rows.flatMap((r) => [
    { region: r.region, model: 'LightGBM', wape: num(r.lightgbm) },
    { region: r.region, model: 'Seasonal naive', wape: num(r.seasonal_naive) },
  ]);
  return (
    <section id="forecast" className="scroll-mt-[96px]">
      <SectionTitle n="04" kicker="Fabric notebook · LightGBM" title="Demand forecast" />
      <div className="grid gap-m lg:grid-cols-5">
        <Panel className="lg:col-span-5" title="Holdout weeks: actual units vs forecasts made eight weeks earlier"
          caption="26 weeks the model never saw. Every feature is known eight weeks before the week it predicts."
          loading={backtest.isLoading} error={backtest.error} empty={!lines.length}>
          <Chart height={280} spec={{
            data: { values: lines },
            mark: { type: 'line', strokeWidth: 2, interpolate: 'monotone' },
            encoding: {
              x: { field: 'week', type: 'temporal', title: null, axis: { format: '%b %d', tickCount: 8 } },
              y: { field: 'units', type: 'quantitative', title: null, axis: { format: '.2s', tickCount: 4 } },
              color: { field: 'series', type: 'nominal', title: null,
                scale: { domain: ['Actual', 'LightGBM', 'Seasonal naive'], range: [p.actual, p.volume, p.baseline] } },
              tooltip: [{ field: 'week', type: 'temporal', format: '%b %d, %Y' }, { field: 'series' }, { field: 'units', format: ',.0f' }],
            },
            config: chartConfig(p),
          }} />
        </Panel>
        <Panel className="lg:col-span-2" title="Forecast error by store region" caption="WAPE on the holdout; lower is better."
          loading={regions.isLoading} error={regions.error} empty={!wape.length}>
          <Chart height={240} spec={{
            data: { values: wape },
            encoding: {
              y: { field: 'region', type: 'nominal', title: null },
              yOffset: { field: 'model', sort: ['LightGBM', 'Seasonal naive'] },
              x: { field: 'wape', type: 'quantitative', title: null, axis: { format: '.0%', tickCount: 3 },
                scale: { domainMax: Math.max(0, ...wape.map((w) => w.wape)) * 1.2 } },
            },
            layer: [
              { mark: { type: 'bar', cornerRadiusEnd: 3 },
                encoding: {
                  color: { field: 'model', type: 'nominal', title: null,
                    scale: { domain: ['LightGBM', 'Seasonal naive'], range: [p.negative, p.baseline] } },
                  tooltip: [{ field: 'region' }, { field: 'model' }, { field: 'wape', format: '.1%', title: 'WAPE' }],
                } },
              { mark: { type: 'text', align: 'left', dx: 4, fontSize: 10, color: p.muted },
                encoding: { text: { field: 'wape', format: '.1%' } } },
            ],
            config: chartConfig(p),
          }} />
        </Panel>
        <Panel className="lg:col-span-3" title="Units forecast for the next eight weeks"
          caption="All regions; gray marks the same weeks one year earlier."
          loading={next.isLoading} error={next.error} empty={!next.rows.length}>
          <Chart height={240} spec={{
            data: { values: next.rows.map((r) => ({ week: r.week, forecast: num(r.forecast), last_year: num(r.last_year) })) },
            encoding: { x: { field: 'week', type: 'ordinal', timeUnit: 'yearmonthdate', title: null, axis: { format: '%b %d', labelAngle: 0 } } },
            layer: [
              { mark: { type: 'bar', color: p.volume, cornerRadiusEnd: 4, width: { band: 0.6 } },
                encoding: { y: { field: 'forecast', type: 'quantitative', title: null, axis: { format: '.2s', tickCount: 4 } },
                  tooltip: [{ field: 'week', type: 'temporal', format: '%b %d' }, { field: 'forecast', format: ',.0f', title: 'Forecast units' },
                    { field: 'last_year', format: ',.0f', title: 'Same week last year' }] } },
              { mark: { type: 'tick', color: p.baseline, thickness: 2, size: 26 },
                encoding: { y: { field: 'last_year', type: 'quantitative' } } },
            ],
            config: chartConfig(p),
          }} />
        </Panel>
      </div>
    </section>
  );
}
