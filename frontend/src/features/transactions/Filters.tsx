import { Search, SlidersHorizontal, X } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import type { Schemas } from "@/api/client";
import { Button } from "@/components/ui/Button";
import { accountLabel } from "@/lib/account";
import { cn } from "@/lib/cn";
import { label } from "@/lib/labels";
import {
  activeFilters,
  type FilterValues,
  groupByKind,
  isFiltered,
  PERIODS,
  type Period,
  periodOf,
  withPeriod,
} from "./model";

const SEARCH_DELAY_MS = 300;

/** Types freely, updates the URL filter once typing pauses; follows the URL when it changes elsewhere. */
function SearchBox({ value, onChange }: { value: string; onChange: (q: string) => void }) {
  const [text, setText] = useState(value);
  const applied = useRef(value);
  const latest = useRef(onChange);
  latest.current = onChange;

  useEffect(() => {
    if (value !== applied.current) {
      applied.current = value;
      setText(value);
    }
  }, [value]);

  useEffect(() => {
    const timer = setTimeout(() => {
      if (text !== applied.current) {
        applied.current = text;
        latest.current(text);
      }
    }, SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [text]);

  return (
    <div className="relative min-w-0 flex-1 sm:w-64 sm:flex-none">
      <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted" />
      <input
        type="search"
        className="field w-full pl-8"
        placeholder="Search transactions"
        title="Searches description, merchant, category, tags, notes and amounts; every word must match"
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-label="Search transactions"
      />
    </div>
  );
}

type Props = {
  values: FilterValues;
  onChange: (next: Partial<FilterValues>) => void;
  onClear: () => void;
  categories: Schemas["CategoryOut"][];
  accounts: Schemas["LedgerAccountOut"][];
  tags: Schemas["TagOut"][];
  /** Shown at the end of the bar (beside the search box on a phone), e.g. the export button. */
  actions?: ReactNode;
};

/** On a phone only the search box shows until "Filters" unfolds the rest; wider screens show them all. */
export function Filters({ values, onChange, onClear, categories, accounts, tags, actions }: Props) {
  const [open, setOpen] = useState(false);
  const period = periodOf(values);
  const active = activeFilters(values);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <SearchBox value={values.q} onChange={(q) => onChange({ q })} />
      <Button
        className="sm:hidden"
        icon={<SlidersHorizontal className="size-4" />}
        aria-expanded={open}
        aria-controls="transaction-filters"
        onClick={() => setOpen(!open)}
      >
        Filters
        {active > 0 && (
          <span className="rounded-full bg-accent px-1.5 text-[11px] text-white dark:text-[#0b0c10]">
            {active}
          </span>
        )}
      </Button>
      <div
        id="transaction-filters"
        className={cn(
          "order-last w-full flex-wrap items-center gap-2 sm:order-none sm:contents",
          open ? "flex" : "hidden",
        )}
      >
        <select
          className="field w-full sm:w-auto"
          value={values.category}
          onChange={(e) => onChange({ category: e.target.value })}
          aria-label="Category"
        >
          <option value="">All categories</option>
          <option value="uncategorised">Uncategorised only</option>
          {groupByKind(categories).map(([kind, cs]) => (
            <optgroup key={kind} label={label(kind)}>
              {cs.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.transactions})
                </option>
              ))}
            </optgroup>
          ))}
        </select>
        <select
          className="field w-full sm:w-auto sm:max-w-60"
          value={values.account}
          onChange={(e) => onChange({ account: e.target.value })}
          aria-label="Account"
        >
          <option value="">All accounts</option>
          {accounts.map((a) => (
            <option key={a.id} value={a.id}>
              {accountLabel(a)}
            </option>
          ))}
        </select>
        <select
          className="field w-full sm:w-auto sm:max-w-52"
          value={values.tag}
          onChange={(e) => onChange({ tag: e.target.value })}
          aria-label="Tag"
        >
          <option value="">All tags</option>
          <option value="untagged">Untagged only</option>
          {tags.map((t) => (
            <option key={t.id} value={t.id}>
              #{t.name} ({t.transactions})
            </option>
          ))}
        </select>
        <select
          className="field w-full sm:w-auto"
          value={period}
          onChange={(e) => onChange(withPeriod(values, e.target.value as Period))}
          aria-label="Period"
        >
          {Object.entries(PERIODS).map(([value, name]) => (
            <option key={value} value={value}>
              {name}
            </option>
          ))}
        </select>
        {period === "custom" && (
          <div className="flex w-full items-center gap-1.5 text-xs text-muted sm:w-auto">
            <input
              type="date"
              className="field min-w-0 flex-1"
              value={values.since}
              max={values.until || undefined}
              onChange={(e) => onChange({ since: e.target.value })}
              aria-label="From date"
            />
            to
            <input
              type="date"
              className="field min-w-0 flex-1"
              value={values.until}
              min={values.since || undefined}
              onChange={(e) => onChange({ until: e.target.value })}
              aria-label="To date"
            />
          </div>
        )}
        {isFiltered(values) && (
          <Button variant="ghost" size="sm" icon={<X className="size-3.5" />} onClick={onClear}>
            Clear
          </Button>
        )}
      </div>
      {actions && <div className="sm:ml-auto">{actions}</div>}
    </div>
  );
}
