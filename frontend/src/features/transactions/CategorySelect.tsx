import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import { useSetCategory } from "@/api/queries/transactions";
import { cn } from "@/lib/cn";
import { label } from "@/lib/format";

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
  applyToMerchant: boolean;
};

/** Saves on change; the list updates optimistically (see useSetCategory). */
export function CategorySelect({ txn, groups, applyToMerchant }: Props) {
  const save = useSetCategory();
  const all: Category[] = groups.flatMap(([, cs]) => cs);
  const currentId = all.find((c) => c.name === txn.category)?.id;

  const onChange = (value: string) => {
    const categoryId = value === "" ? null : Number(value);
    const categoryName = all.find((c) => c.id === categoryId)?.name ?? null;
    save.mutate(
      { id: txn.id, categoryId, categoryName, applyToMerchant },
      {
        onSuccess: ({ other_transactions_updated: others = 0 }) =>
          toast.success(
            others > 0
              ? `Saved · ${others} more from ${txn.merchant ?? "this merchant"} updated`
              : "Category saved",
          ),
      },
    );
  };

  return (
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
  );
}
