import { useSemanticModelQuery } from '@/hooks/use-semantic-model-query';

/** One result row, keyed by a clean column name: `Date[Month]` -> `month`, `[net_sales]` -> `net_sales`. */
export type Row = Record<string, string | number | boolean | null>;

export function columnKey(name: string): string {
  const inner = name.match(/\[([^\]]+)\]$/)?.[1] ?? name;
  return inner.trim().toLowerCase().replace(/\s+/g, '_');
}

/** Runs a DAX query against the "retail" semantic model (Direct Lake) and returns plain rows. */
export function useDax(query: string): { rows: Row[]; isLoading: boolean; error?: string } {
  const { data, isLoading, error } = useSemanticModelQuery({ connection: 'retail', query });
  if (error) return { rows: [], isLoading: false, error: error.message };
  if (!data) return { rows: [], isLoading };
  if (data.status !== 'success') return { rows: [], isLoading: false, error: data.error.message };
  const keys = data.table.columns.map((c) => columnKey(c.name));
  const rows = data.table.rows.map((r) => Object.fromEntries(keys.map((k, i) => [k, r[i] as Row[string]])));
  return { rows, isLoading: false };
}

export const num = (v: unknown): number => (typeof v === 'number' ? v : Number(v ?? 0));
