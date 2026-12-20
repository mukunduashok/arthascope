import { type ReactNode, useId, useMemo, useState } from "react";
import { toast } from "sonner";
import { useSaveRecurring } from "@/api/queries/recurring";
import { useCategories } from "@/api/queries/transactions";
import { Button } from "@/components/ui/Button";
import { groupByKind } from "@/features/transactions/model";
import { label } from "@/lib/labels";
import { type EntryForm, FREQUENCIES, type Frequency, nextDueAfter, toBody } from "./model";

type Props = {
  initial: EntryForm;
  /** The entry being changed; a new one is added without it. */
  id?: number;
  /** Date of the payment it was made from: the due date follows it until the date is picked by hand. */
  paidOn?: string;
  onDone: () => void;
};

function Field({ id, label, children }: { id: string; label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-xs text-muted">
        {label}
      </label>
      {children}
    </div>
  );
}

/** Add or change (and name) a regular payment or income, with its next due date not yet paid. */
export function RecurringForm({ initial, id, paidOn, onDone }: Props) {
  const save = useSaveRecurring();
  const uid = useId();
  const categories = useCategories();
  const groups = useMemo(() => groupByKind(categories.data ?? []), [categories.data]);
  const [form, setForm] = useState(initial);
  const [problem, setProblem] = useState<string | null>(null);
  const [datePicked, setDatePicked] = useState(false);
  const set = <K extends keyof EntryForm>(key: K, value: EntryForm[K]) =>
    setForm((f) => ({ ...f, [key]: value }));

  const submit = () => {
    const body = toBody(form);
    if (typeof body === "string") {
      setProblem(body);
      return;
    }
    save.mutate(
      { id, body },
      {
        onSuccess: () => {
          toast.success(id === undefined ? "Added to regular payments" : "Regular payment saved");
          onDone();
        },
      },
    );
  };

  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") onDone();
      }}
    >
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-[minmax(0,2fr)_auto_minmax(0,1fr)_minmax(0,1.2fr)_auto_auto]">
        <Field id={`${uid}-name`} label="Name">
          <input
            id={`${uid}-name`}
            className="field w-full"
            value={form.name}
            maxLength={200}
            // biome-ignore lint/a11y/noAutofocus: opened by a click on add, change or repeat
            autoFocus
            onFocus={(e) => e.target.select()}
            placeholder="e.g. Rent, or the fund of a SIP"
            onChange={(e) => set("name", e.target.value)}
          />
        </Field>
        <Field id={`${uid}-type`} label="Type">
          <select
            id={`${uid}-type`}
            className="field w-full"
            value={form.direction}
            onChange={(e) => set("direction", e.target.value as EntryForm["direction"])}
          >
            <option value="payment">Payment</option>
            <option value="income">Income</option>
          </select>
        </Field>
        <Field id={`${uid}-amount`} label="Amount">
          <input
            id={`${uid}-amount`}
            className="field num w-full"
            value={form.amount}
            inputMode="decimal"
            onChange={(e) => set("amount", e.target.value)}
          />
        </Field>
        <Field id={`${uid}-category`} label="Category">
          <select
            id={`${uid}-category`}
            className="field w-full"
            value={form.category_id}
            onChange={(e) => set("category_id", e.target.value)}
          >
            <option value="">None</option>
            {groups.map(([kind, cs]) => (
              <optgroup key={kind} label={label(kind)}>
                {cs.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </Field>
        <Field id={`${uid}-often`} label="How often">
          <select
            id={`${uid}-often`}
            className="field w-full"
            value={form.frequency}
            onChange={(e) => {
              const frequency = e.target.value as Frequency;
              set("frequency", frequency);
              if (paidOn && !datePicked) set("due_on", nextDueAfter(paidOn, frequency));
            }}
          >
            {FREQUENCIES.map(([value, text]) => (
              <option key={value} value={value}>
                {text}
              </option>
            ))}
          </select>
        </Field>
        <Field id={`${uid}-due`} label="Next due date">
          <input
            id={`${uid}-due`}
            className="field w-full"
            type="date"
            value={form.due_on}
            title="The next payment not made yet; a past date shows as overdue until marked done"
            onChange={(e) => {
              setDatePicked(true);
              set("due_on", e.target.value);
            }}
          />
        </Field>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" variant="primary" loading={save.isPending}>
          {id === undefined ? "Add" : "Save"}
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
        {problem && <span className="text-xs text-neg">{problem}</span>}
      </div>
    </form>
  );
}
