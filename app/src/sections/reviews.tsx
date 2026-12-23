import aspectQuery from '@/queries/review-aspects.dax?raw';
import heatQuery from '@/queries/review-heatmap.dax?raw';
import ratingQuery from '@/queries/review-ratings.dax?raw';
import { Chart, Panel, SectionTitle, chartConfig } from '@/components/ui';
import { usePalette } from '@/hooks/use-palette';
import { num, useDax } from '@/lib/dax';

const LANG: Record<string, string> = { en: 'English', es: 'Spanish', fr: 'French', de: 'German' };

export function Reviews() {
  const p = usePalette();
  const aspects = useDax(aspectQuery);
  const heat = useDax(heatQuery);
  const ratings = useDax(ratingQuery);
  const mentions = aspects.rows.flatMap((r) => [
    { aspect: r.aspect, kind: 'positive', n: num(r.positive) },
    { aspect: r.aspect, kind: 'negative', n: num(r.negative) },
  ]);
  return (
    <section id="reviews" className="scroll-mt-[96px]">
      <SectionTitle n="03" kicker="Snowflake Cortex · grounded extraction" title="Review intelligence" />
      <div className="grid gap-m lg:grid-cols-2">
        <Panel title="Aspect mentions, positive vs negative"
          caption="Each aspect is kept only when the LLM's evidence is found word for word in the review."
          loading={aspects.isLoading} error={aspects.error} empty={!mentions.length}>
          <Chart height={260} spec={{
            data: { values: mentions },
            mark: { type: 'bar', cornerRadiusEnd: 3 },
            encoding: {
              y: { field: 'aspect', type: 'nominal', title: null },
              x: { field: 'n', type: 'quantitative', stack: 'zero', title: null, axis: { tickCount: 4 } },
              color: { field: 'kind', type: 'nominal', title: null,
                scale: { domain: ['positive', 'negative'], range: [p.volume, p.negative] } },
              order: { field: 'kind', sort: 'descending' },
              tooltip: [{ field: 'aspect' }, { field: 'kind', title: 'Sentiment' }, { field: 'n', title: 'Mentions' }],
            },
            config: chartConfig(p),
          }} />
        </Panel>
        <Panel title="Net sentiment by aspect and language"
          caption="(positive − negative) / mentions; pink below zero, cyan above."
          loading={heat.isLoading} error={heat.error} empty={!heat.rows.length}>
          <Chart height={260} spec={{
            data: { values: heat.rows.map((r) => ({ aspect: r.aspect, language: LANG[String(r.language)] ?? r.language, net: num(r.net) })) },
            encoding: {
              x: { field: 'language', type: 'nominal', title: null, axis: { labelAngle: 0, orient: 'top' } },
              y: { field: 'aspect', type: 'nominal', title: null },
            },
            layer: [
              { mark: { type: 'rect', cornerRadius: 6 },
                encoding: {
                  color: { field: 'net', type: 'quantitative', legend: null,
                    scale: { domain: [-0.5, 0, 0.5], range: [p.negative, p.grid, p.volume] } },
                  tooltip: [{ field: 'aspect' }, { field: 'language' }, { field: 'net', format: '+.2f', title: 'Net sentiment' }],
                } },
              { mark: { type: 'text', fontSize: 12, fontWeight: 500, color: p.ink },
                encoding: { text: { field: 'net', format: '+.2f' } } },
            ],
            config: chartConfig(p),
          }} />
        </Panel>
        <Panel className="lg:col-span-2" title="Rating distribution" caption="Stars given with the 2,750 reviews."
          loading={ratings.isLoading} error={ratings.error} empty={!ratings.rows.length}>
          <Chart height={200} spec={{
            data: { values: ratings.rows.map((r) => ({ rating: `${num(r.rating)} ★`, n: num(r.reviews) })) },
            encoding: {
              x: { field: 'rating', type: 'ordinal', title: null, axis: { labelAngle: 0 } },
              y: { field: 'n', type: 'quantitative', title: null, axis: { tickCount: 3 } },
            },
            layer: [
              { mark: { type: 'bar', color: p.volume, cornerRadiusEnd: 4, width: { band: 0.5 } },
                encoding: { tooltip: [{ field: 'rating' }, { field: 'n', title: 'Reviews' }] } },
              { mark: { type: 'text', dy: -8, color: p.muted, fontSize: 12 }, encoding: { text: { field: 'n' } } },
            ],
            config: chartConfig(p),
          }} />
        </Panel>
      </div>
    </section>
  );
}
