import { useState } from "react";
import { toast } from "sonner";
import { useRenameMerchant } from "@/api/queries/transactions";
import { Button } from "@/components/ui/Button";

type Props = { id: number; current: string; onDone: () => void };

/** Gives a transaction's merchant a readable name, e.g. instead of "UPI to ******0000@ybl". */
export function MerchantNameEditor({ id, current, onDone }: Props) {
  const rename = useRenameMerchant();
  const [name, setName] = useState(current);
  const trimmed = name.trim();

  const submit = () => {
    if (!trimmed) return;
    if (trimmed === current) return onDone();
    rename.mutate(
      { id, name: trimmed },
      {
        onSuccess: ({ transactions }) => {
          toast.success(transactions > 1 ? `Renamed · applies to ${transactions} transactions` : "Renamed");
          onDone();
        },
      },
    );
  };

  return (
    <form
      className="flex items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <input
        className="field h-8 min-w-0 flex-1"
        value={name}
        maxLength={200}
        // biome-ignore lint/a11y/noAutofocus: opened by a click on the rename button
        autoFocus
        aria-label="Merchant name"
        onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && onDone()}
      />
      <Button type="submit" size="sm" variant="primary" loading={rename.isPending} disabled={!trimmed}>
        Save
      </Button>
      <Button size="sm" variant="ghost" onClick={onDone}>
        Cancel
      </Button>
    </form>
  );
}
