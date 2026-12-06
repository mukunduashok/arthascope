import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

/** A card title with a small icon in front. */
export function CardTitle({
  icon: Icon,
  iconClassName = "text-muted",
  children,
}: {
  icon: LucideIcon;
  iconClassName?: string;
  children: ReactNode;
}) {
  return (
    <span className="flex items-center gap-2">
      <Icon className={cn("size-4", iconClassName)} />
      {children}
    </span>
  );
}
