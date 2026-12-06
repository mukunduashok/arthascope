import { Suspense } from "react";
import { NavLink, Outlet } from "react-router";
import { Skeleton } from "@/components/ui/Skeleton";
import { cn } from "@/lib/cn";
import { MobileTabBar } from "./MobileTabBar";
import { NAV } from "./nav";
import { PrivacyToggle } from "./PrivacyToggle";
import { ProfileSelect } from "./ProfileSelect";
import { ThemeToggle } from "./ThemeToggle";

function Logo() {
  return (
    <div className="flex items-center gap-2.5">
      <img src="/icon.svg" alt="" className="size-7" />
      <span className="text-[15px] font-semibold tracking-tight">ArthaScope</span>
    </div>
  );
}

function PageFallback() {
  return (
    <div className="space-y-4">
      <Skeleton className="h-8 w-48" />
      <Skeleton className="h-40" />
      <Skeleton className="h-64" />
    </div>
  );
}

export function AppShell() {
  return (
    <div className="min-h-dvh md:pl-60">
      {/* Desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 hidden w-60 flex-col border-r border-line bg-surface px-3 py-5 md:flex">
        <div className="px-2">
          <Logo />
        </div>
        <div className="mt-6 flex flex-col gap-2 px-1">
          <ProfileSelect />
          <PrivacyToggle />
        </div>
        <nav className="mt-6 flex flex-col gap-0.5" aria-label="Main">
          {NAV.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition",
                  isActive ? "bg-accent-soft text-accent" : "text-muted hover:bg-surface-2 hover:text-fg",
                )
              }
            >
              <Icon className="size-4" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto flex items-center justify-between px-2 text-xs text-muted">
          <span>Home server · private</span>
          <ThemeToggle />
        </div>
      </aside>

      {/* Phone top bar */}
      <header className="sticky top-0 z-20 flex items-center justify-between border-b border-line bg-bg/80 px-4 py-2.5 backdrop-blur md:hidden">
        <Logo />
        <div className="flex items-center gap-2">
          <ProfileSelect className="w-36" />
          <PrivacyToggle compact />
          <ThemeToggle />
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 pt-5 pb-28 sm:px-6 md:px-8 md:pt-8 md:pb-12">
        <Suspense fallback={<PageFallback />}>
          <Outlet />
        </Suspense>
      </main>

      <MobileTabBar />
    </div>
  );
}
