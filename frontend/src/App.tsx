import { lazy } from "react";
import { createBrowserRouter, Navigate, RouterProvider } from "react-router";
import { Toaster } from "sonner";
import { AppShell } from "@/components/layout/AppShell";
import { AuthGate } from "@/features/auth/AuthGate";
import { useTheme } from "@/lib/theme";

// One chunk per page: charts and forms load only when needed.
const OverviewPage = lazy(() => import("@/features/overview/OverviewPage"));
const NetWorthPage = lazy(() => import("@/features/networth/NetWorthPage"));
const SpendingPage = lazy(() => import("@/features/spending/SpendingPage"));
const TransactionsPage = lazy(() => import("@/features/transactions/TransactionsPage"));
const CardsPage = lazy(() => import("@/features/cards/CardsPage"));
const DataPage = lazy(() => import("@/features/data/DataPage"));

const router = createBrowserRouter([
  {
    element: <AppShell />,
    children: [
      { index: true, element: <OverviewPage /> },
      { path: "transactions", element: <TransactionsPage /> },
      { path: "cards", element: <CardsPage /> },
      { path: "spending", element: <SpendingPage /> },
      { path: "networth", element: <NetWorthPage /> },
      { path: "data", element: <DataPage /> },
      { path: "*", element: <Navigate to="/" replace /> },
    ],
  },
]);

export function App() {
  const theme = useTheme();
  return (
    <>
      <AuthGate>
        <RouterProvider router={router} />
      </AuthGate>
      <Toaster position="top-right" richColors closeButton theme={theme} />
    </>
  );
}
