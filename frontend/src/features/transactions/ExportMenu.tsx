import { Download, FileSpreadsheet, FileText, LoaderCircle } from "lucide-react";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import type { TransactionFilters } from "@/api/keys";
import { useExportTransactions } from "@/api/queries/transactions";
import { Menu } from "@/components/ui/Menu";
import { saveFile } from "@/lib/download";
import { fileNameIn } from "./model";

/** Downloads everything the filters match (not only the rows loaded) as an Excel or PDF file. */
export function ExportMenu({ filters }: { filters: TransactionFilters }) {
  const exporting = useExportTransactions();

  const download = (format: Schemas["Format"]) =>
    exporting.mutate(
      { filters, format },
      {
        onSuccess: ({ file, disposition }) => {
          saveFile(file, fileNameIn(disposition) ?? `arthascope-transactions.${format}`);
          toast.success("Export downloaded");
        },
      },
    );

  return (
    <Menu
      label="Export these transactions"
      disabled={exporting.isPending}
      className="inline-flex h-9 items-center justify-center gap-2 rounded-lg border border-line bg-surface px-3 text-sm font-medium text-fg hover:bg-surface-2"
      items={[
        {
          label: "Excel (.xlsx)",
          icon: <FileSpreadsheet className="size-4" />,
          onSelect: () => download("xlsx"),
        },
        { label: "PDF", icon: <FileText className="size-4" />, onSelect: () => download("pdf") },
      ]}
    >
      {exporting.isPending ? (
        <LoaderCircle className="size-4 animate-spin" />
      ) : (
        <Download className="size-4" />
      )}
      <span className="hidden sm:inline">Export</span>
    </Menu>
  );
}
