import { formatCompact, formatMoney, formatNumber } from "./format";
import { useAmountsHidden } from "./privacy";

export const MASK = "₹ ••••••";

type Amount = Parameters<typeof formatMoney>[0];

/** The money formatters, returning a mask while amounts are hidden. Use these instead of `lib/format`. */
export function useFormat() {
  const hidden = useAmountsHidden();
  return {
    hidden,
    money: (value: Amount, options?: Parameters<typeof formatMoney>[1]) =>
      hidden ? MASK : formatMoney(value, options),
    compact: (value: Amount) => (hidden ? MASK : formatCompact(value)),
    number: (value: Amount) => (hidden ? "••••" : formatNumber(value)),
  };
}
