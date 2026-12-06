import { cn } from "@/lib/cn";
import { toNumber } from "@/lib/format";
import { useFormat } from "@/lib/useFormat";

/** An amount; credits are green and signed, debits keep the normal text colour. */
export function Money({
  value,
  paise,
  className,
}: {
  value: string | number;
  paise?: boolean;
  className?: string;
}) {
  const { money } = useFormat();
  const credit = toNumber(value) > 0;
  return (
    <span className={cn("num whitespace-nowrap", credit && "text-pos", className)}>
      {money(value, { paise, signed: credit })}
    </span>
  );
}

/** An amount with no sign or colour, for totals that are always "how much", e.g. money out or an amount due. */
export function Amount({
  value,
  paise,
  className,
}: {
  value: string | number;
  paise?: boolean;
  className?: string;
}) {
  const { money } = useFormat();
  return <span className={cn("num whitespace-nowrap", className)}>{money(value, { paise })}</span>;
}
