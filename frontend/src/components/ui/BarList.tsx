import { Link } from "react-router";
import { cn } from "@/lib/cn";
import { formatPercent } from "@/lib/format";
import { useFormat } from "@/lib/useFormat";

export type BarItem = {
  key: string;
  label: string;
  value: number;
  color: string;
  hint?: string;
  href?: string;
};

/** Ranked horizontal bars with amount and share of the total; rows link somewhere when `href` is set. */
export function BarList({ items, total }: { items: BarItem[]; total?: number }) {
  const { money } = useFormat();
  const sum = total ?? items.reduce((s, i) => s + i.value, 0);
  const max = Math.max(...items.map((i) => i.value), 1);
  return (
    <ul className="space-y-1">
      {items.map((item) => {
        const body = (
          <>
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <span className="flex min-w-0 items-center gap-2">
                <span className="size-2 shrink-0 rounded-full" style={{ backgroundColor: item.color }} />
                <span className="truncate" title={item.label}>
                  {item.label}
                </span>
                {item.hint && <span className="shrink-0 text-xs text-muted">{item.hint}</span>}
              </span>
              <span className="num shrink-0 text-xs text-muted">
                {sum > 0 ? formatPercent((item.value / sum) * 100) : "—"}
              </span>
            </div>
            <div className="mt-1.5 flex items-center gap-3">
              <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-2">
                <div
                  className="h-full rounded-full transition-[width] duration-500"
                  style={{ width: `${(item.value / max) * 100}%`, backgroundColor: item.color }}
                />
              </div>
              <span className="num min-w-20 shrink-0 text-right text-sm font-medium">
                {money(item.value)}
              </span>
            </div>
          </>
        );
        const cls = cn("block rounded-lg px-2 py-2", item.href && "transition hover:bg-surface-2");
        return (
          <li key={item.key}>
            {item.href ? (
              <Link to={item.href} className={cls}>
                {body}
              </Link>
            ) : (
              <div className={cls}>{body}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}
