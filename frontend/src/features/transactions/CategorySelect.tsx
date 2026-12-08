import { useState } from "react";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import { useSetCategory } from "@/api/queries/transactions";
import { cn } from "@/lib/cn";
import { label } from "@/lib/format";
import { CategoryScopeDialog, type Scope } from "./CategoryScopeDialog";

type Category = Schemas["CategoryOut"];

const SOURCE: Record<Schemas["CategorySource"], string> = {
  rule: "Set by a rule",
  merchant: "Remembered for this merchant",
  match: "Matched as a transfer or investment",
  ai: "Suggested by AI",
  user: "Set by you",
  import: "Imported from financial-coach",
};

type Props = {
  txn: Schemas["TransactionOut"];
  groups: [Schemas["CategoryKind"], Category[]][];
};

/** Saves on change; a transaction with a merchant first asks which of its transactions to change.
 * The list updates optimistically (see useSetCategory). */
export function CategorySelect({ txn, groups }: Props) {
  const save = useSetCategory();
  const [choice, setChoice] = useState<{ categoryId: number | null; categoryName: string | null } | null>(
    null,
  );
  const all: Category[] = groups.flatMap(([, cs]) => cs);
  const currentId = all.find((c) => c.name === txn.category)?.id;

  const persist = (categoryId: number | null, categoryName: string | null, scope: Scope) =>
    save.mutate(
      { id: txn.id, categoryId, categoryName, scope },
      {
        onSuccess: ({ other_transactions_updated: others = 0 }) =>
          toast.success(
            others > 0
              ? `Saved · ${others} more from ${txn.merchant ?? "this merchant"} updated`
              : "Category saved",
          ),
      },
    );

  const onChange = (value: string) => {
    const categoryId = value === "" ? null : Number(value);
    const categoryName = all.find((c) => c.id === categoryId)?.name ?? null;
    if (txn.merchant) setChoice({ categoryId, categoryName });
    else persist(categoryId, categoryName, "this");
  };

  return (
    <>
      {choice && txn.merchant && (
        <CategoryScopeDialog
          merchant={txn.merchant}
          categoryName={choice.categoryName}
          onCancel={() => setChoice(null)}
          onConfirm={(scope) => {
            persist(choice.categoryId, choice.categoryName, scope);
            setChoice(null);
          }}
        />
      )}
      <select
        className={cn("field h-8 w-full text-xs xl:max-w-48", currentId === undefined && "text-warn")}
        value={currentId ?? ""}
        onChange={(e) => onChange(e.target.value)}
        aria-label={`Category for ${txn.description}`}
        aria-busy={save.isPending}
        title={txn.category_source ? SOURCE[txn.category_source] : "Not categorised yet"}
      >
        <option value="">Uncategorised</option>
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
    </>
  );
}
