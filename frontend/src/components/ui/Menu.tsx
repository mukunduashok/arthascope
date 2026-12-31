import { type ReactNode, useEffect, useRef, useState } from "react";
import { cn } from "@/lib/cn";

export type MenuItem = { label: string; icon?: ReactNode; onSelect: () => void; danger?: boolean };

type Props = {
  /** What the button opens, for screen readers and the tooltip (e.g. "Actions for Tea stall"). */
  label: string;
  items: MenuItem[];
  /** The button's content: an icon, or an icon with text. */
  children: ReactNode;
  className?: string;
  disabled?: boolean;
};

// Room an open menu needs under its button before it opens upwards instead.
const ITEM_HEIGHT_PX = 40;

/** A button that opens a short list of actions; a click outside or Escape closes it. */
export function Menu({ label, items, children, className, disabled }: Props) {
  const [open, setOpen] = useState(false);
  const [upwards, setUpwards] = useState(false);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const toggle = () => {
    const bottom = button.current?.getBoundingClientRect().bottom ?? 0;
    setUpwards(bottom + (items.length + 1) * ITEM_HEIGHT_PX > window.innerHeight);
    setOpen(!open);
  };

  return (
    <div className="relative shrink-0">
      <button
        ref={button}
        type="button"
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        title={label}
        disabled={disabled}
        onClick={toggle}
        className={cn("cursor-pointer disabled:cursor-not-allowed disabled:opacity-50", className)}
      >
        {children}
      </button>
      {open && (
        <>
          <button
            type="button"
            aria-label="Close menu"
            className="fixed inset-0 z-30 cursor-default"
            onClick={() => setOpen(false)}
          />
          <div
            role="menu"
            className={cn(
              "absolute right-0 z-40 min-w-52 rounded-xl border border-line bg-surface p-1 shadow-lg",
              upwards ? "bottom-full mb-1" : "top-full mt-1",
            )}
          >
            {items.map((item) => (
              <button
                key={item.label}
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false);
                  item.onSelect();
                }}
                className={cn(
                  "flex w-full cursor-pointer items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sm whitespace-nowrap",
                  item.danger ? "text-neg hover:bg-neg/10" : "text-fg hover:bg-surface-2",
                )}
              >
                {item.icon}
                {item.label}
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
