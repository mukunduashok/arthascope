import { ChevronDown, ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";
import { useCardOpen } from "@/lib/openCards";

type CardProps = {
  title?: ReactNode;
  subtitle?: ReactNode;
  action?: ReactNode;
  className?: string;
  bodyClassName?: string;
  /** Lets the user fold the card to its title. Closed until opened; the choice is remembered under this id. */
  collapseId?: string;
  children: ReactNode;
};

function Heading({ title, subtitle }: Pick<CardProps, "title" | "subtitle">) {
  return (
    <>
      {title && <h2 className="text-sm font-semibold tracking-tight">{title}</h2>}
      {subtitle && <p className="mt-0.5 text-xs text-muted">{subtitle}</p>}
    </>
  );
}

function CollapsibleHeading({ id, title, subtitle }: Pick<CardProps, "title" | "subtitle"> & { id: string }) {
  const [open, toggle] = useCardOpen(id);
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <>
      <h2 className="text-sm font-semibold tracking-tight">
        <button
          type="button"
          aria-expanded={open}
          onClick={toggle}
          className="-m-1 flex min-w-0 cursor-pointer items-start gap-1.5 rounded-lg p-1 text-left hover:bg-surface-2"
        >
          <Chevron className="mt-0.5 size-4 shrink-0 text-muted" />
          <span className="min-w-0">{title}</span>
        </button>
      </h2>
      {/* Outside the button: a subtitle can hold a link */}
      {open && subtitle && <p className="mt-0.5 pl-5.5 text-xs text-muted">{subtitle}</p>}
    </>
  );
}

export function Card({ title, subtitle, action, className, bodyClassName, collapseId, children }: CardProps) {
  const [open] = useCardOpen(collapseId ?? "");
  const folded = collapseId !== undefined && !open;
  return (
    <section
      className={cn(
        "rounded-2xl border border-line bg-surface shadow-[0_1px_2px_rgb(0_0_0/0.04)] dark:shadow-none",
        className,
      )}
    >
      {(title || action) && (
        <header className="flex items-start justify-between gap-3 px-5 pt-4">
          <div className="min-w-0">
            {collapseId ? (
              <CollapsibleHeading id={collapseId} title={title} subtitle={subtitle} />
            ) : (
              <Heading title={title} subtitle={subtitle} />
            )}
          </div>
          {action && <div className="shrink-0">{action}</div>}
        </header>
      )}
      {folded ? (
        <div className="pb-4" />
      ) : (
        <div className={cn("p-5", title && "pt-3", bodyClassName)}>{children}</div>
      )}
    </section>
  );
}
