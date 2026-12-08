import { useEffect, useRef, useState } from "react";
import type { Schemas } from "@/api/client";
import { Button } from "@/components/ui/Button";

export type Scope = Schemas["CategoryScope"];

const OPTIONS: { value: Scope; title: string; hint: string }[] = [
  { value: "this", title: "Only this transaction", hint: "Nothing else changes" },
  { value: "past", title: "Past transactions", hint: "Earlier ones from this merchant" },
  { value: "future", title: "Future transactions", hint: "Later and new ones from this merchant" },
  { value: "all", title: "All transactions", hint: "Earlier, later and new ones from this merchant" },
];

type Props = {
  merchant: string;
  categoryName: string | null;
  onConfirm: (scope: Scope) => void;
  onCancel: () => void;
};

/** Asks which of a merchant's transactions a changed category applies to. Shown as soon as it is mounted. */
export function CategoryScopeDialog({ merchant, categoryName, onConfirm, onCancel }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [scope, setScope] = useState<Scope>("this");

  useEffect(() => {
    ref.current?.showModal();
  }, []);

  return (
    <dialog
      ref={ref}
      onCancel={onCancel}
      aria-label="Apply category"
      className="m-auto w-[min(26rem,calc(100vw-2rem))] rounded-xl border border-line bg-surface p-5 text-fg shadow-xl backdrop:bg-black/40"
    >
      <form
        method="dialog"
        onSubmit={(e) => {
          e.preventDefault();
          onConfirm(scope);
        }}
        className="space-y-4"
      >
        <div>
          <h2 className="text-sm font-semibold">Apply {categoryName ?? "Uncategorised"} to…</h2>
          <p className="mt-0.5 text-xs text-muted">
            Transactions with {merchant} you set yourself stay as they are.
          </p>
        </div>
        <fieldset className="space-y-1">
          <legend className="sr-only">Transactions to change</legend>
          {OPTIONS.map((o) => (
            <label
              key={o.value}
              className="flex cursor-pointer items-start gap-3 rounded-lg p-2 hover:bg-surface-2"
            >
              <input
                type="radio"
                name="scope"
                className="mt-0.5 size-4 accent-[var(--accent)]"
                checked={scope === o.value}
                onChange={() => setScope(o.value)}
              />
              <span>
                <span className="block text-sm font-medium">{o.title}</span>
                <span className="block text-xs text-muted">{o.hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
          <Button variant="primary" type="submit">
            Apply
          </Button>
        </div>
      </form>
    </dialog>
  );
}
