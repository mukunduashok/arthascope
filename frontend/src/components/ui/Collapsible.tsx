import { ChevronDown } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { cn } from "@/lib/cn";

type Props = {
  title: string;
  subtitle?: ReactNode;
  defaultOpen?: boolean;
  /** Receives the open state, so a collapsed section can skip loading its data. */
  children: (open: boolean) => ReactNode;
  actions?: ReactNode;
};

/** A section whose body can be folded away. The body is not rendered while collapsed. */
export function Collapsible({ title, subtitle, defaultOpen = false, children, actions }: Props) {
  const [open, setOpen] = useState(defaultOpen);
  const bodyId = useId();
  return (
    <section>
      <div className="flex items-center justify-between gap-3">
        <button
          type="button"
          onClick={() => setOpen(!open)}
          aria-expanded={open}
          aria-controls={bodyId}
          className="group flex min-w-0 items-center gap-2 rounded-lg py-1 text-left"
        >
          <ChevronDown
            className={cn("size-4 shrink-0 text-muted transition-transform", !open && "-rotate-90")}
          />
          <h2 className="text-base font-semibold tracking-tight">{title}</h2>
          {subtitle && <span className="truncate text-xs text-muted">{subtitle}</span>}
        </button>
        {open && actions}
      </div>
      <div id={bodyId} hidden={!open} className="mt-3">
        {open && children(open)}
      </div>
    </section>
  );
}
