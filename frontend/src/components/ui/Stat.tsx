import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

type StatProps = {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  icon?: ReactNode;
  tone?: "pos" | "neg" | "default";
};

export function Stat({ label, value, hint, icon, tone = "default" }: StatProps) {
  return (
    <div className="rounded-2xl border border-line bg-surface p-4">
      <div className="flex items-center justify-between text-xs font-medium text-muted">
        {label}
        {icon && <span className="text-muted/70 [&_svg]:size-4">{icon}</span>}
      </div>
      <div
        className={cn(
          "num mt-1.5 text-2xl font-semibold tracking-tight",
          tone === "pos" && "text-pos",
          tone === "neg" && "text-neg",
        )}
      >
        {value}
      </div>
      {hint && <div className="mt-1 text-xs text-muted">{hint}</div>}
    </div>
  );
}
