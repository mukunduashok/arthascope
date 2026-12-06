import {
  ArrowLeftRight,
  ChartPie,
  CreditCard,
  Database,
  LayoutDashboard,
  type LucideIcon,
  Wallet,
} from "lucide-react";

export const NAV: { to: string; label: string; icon: LucideIcon }[] = [
  { to: "/", label: "Overview", icon: LayoutDashboard },
  { to: "/transactions", label: "Transactions", icon: ArrowLeftRight },
  { to: "/cards", label: "Cards", icon: CreditCard },
  { to: "/spending", label: "Spending", icon: ChartPie },
  { to: "/networth", label: "Net worth", icon: Wallet },
  { to: "/data", label: "Data", icon: Database },
];
