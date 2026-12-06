import { Ellipsis } from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router";
import { cn } from "@/lib/cn";
import { NAV } from "./nav";

// Four tabs fit a phone with room to tap; the rest go behind "More".
const TAB_COUNT = 4;
const TABS = NAV.slice(0, TAB_COUNT);
const OVERFLOW = NAV.slice(TAB_COUNT);

const tabClass = (active: boolean) =>
  cn(
    "flex flex-col items-center gap-1 py-2.5 text-[11px] font-medium",
    active ? "text-accent" : "text-muted",
  );

/** The phone's bottom bar: the main pages as tabs and the others in a menu opened by "More". */
export function MobileTabBar() {
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const inOverflow = OVERFLOW.some(({ to }) => pathname.startsWith(to));

  // biome-ignore lint/correctness/useExhaustiveDependencies: close the menu whenever the page changes
  useEffect(() => setOpen(false), [pathname]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <>
      {open && (
        <button
          type="button"
          aria-label="Close menu"
          className="fixed inset-0 z-20 cursor-default md:hidden"
          onClick={() => setOpen(false)}
        />
      )}
      <nav
        aria-label="Main"
        className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-line bg-surface/90 pb-[env(safe-area-inset-bottom)] backdrop-blur md:hidden"
      >
        {open && (
          <ul
            id="more-menu"
            className="absolute right-2 bottom-full mb-2 min-w-44 rounded-xl border border-line bg-surface p-1 shadow-lg"
          >
            {OVERFLOW.map(({ to, label, icon: Icon }) => (
              <li key={to}>
                <NavLink
                  to={to}
                  className={({ isActive }) =>
                    cn(
                      "flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium",
                      isActive ? "bg-accent-soft text-accent" : "text-fg hover:bg-surface-2",
                    )
                  }
                >
                  <Icon className="size-4" />
                  {label}
                </NavLink>
              </li>
            ))}
          </ul>
        )}
        {TABS.map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => tabClass(isActive)}>
            <Icon className="size-5" />
            {label}
          </NavLink>
        ))}
        <button
          type="button"
          aria-expanded={open}
          aria-controls="more-menu"
          onClick={() => setOpen(!open)}
          className={cn(tabClass(open || inOverflow), "cursor-pointer")}
        >
          <Ellipsis className="size-5" />
          More
        </button>
      </nav>
    </>
  );
}
