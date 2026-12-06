import { FileUp, Sparkles, Upload } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { toast } from "sonner";
import type { Schemas } from "@/api/client";
import { useImportFincoach, useImportGroww, useImportStatement } from "@/api/queries/imports";
import { useRefreshCategories } from "@/api/queries/transactions";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Segmented } from "@/components/ui/Segmented";
import { label } from "@/lib/format";
import { ReconciliationReport } from "./Reconciliation";

type Format = "pdf" | "xlsx";

const FORMATS: { value: Format; label: string }[] = [
  { value: "pdf", label: "Statement (PDF)" },
  { value: "xlsx", label: "Groww export (xlsx)" },
];
const ACCEPT: Record<Format, string> = {
  pdf: "application/pdf,.pdf",
  xlsx: ".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
};
const GROWW_TYPES: { value: Schemas["FileKind"]; text: string }[] = [
  { value: "stocks_holdings", text: "Stocks holdings" },
  { value: "stocks_orders", text: "Stocks transactions" },
  { value: "mf_holdings", text: "Mutual fund holdings" },
  { value: "mf_orders", text: "Mutual fund transactions" },
];

function FilePicker({ accept, file, onFile }: { accept: string; file?: File; onFile: (f?: File) => void }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <button
      type="button"
      onClick={() => input.current?.click()}
      className="field flex min-w-40 flex-1 cursor-pointer items-center gap-2 text-left"
    >
      <FileUp className="size-4 shrink-0 text-muted" />
      <span className={file ? "truncate" : "truncate text-muted"}>{file?.name ?? "Choose a file…"}</span>
      <input
        ref={input}
        type="file"
        accept={accept}
        className="hidden"
        onChange={(e) => onFile(e.target.files?.[0])}
      />
    </button>
  );
}

export function Imports({ sources }: { sources: Schemas["SourceOut"][] }) {
  const statement = useImportStatement();
  const groww = useImportGroww();
  const fincoach = useImportFincoach();
  const refresh = useRefreshCategories();
  const uploadSources = sources.filter((s) => s.accepts_uploads).map((s) => s.name);
  const [format, setFormat] = useState<Format>("pdf");
  const [source, setSource] = useState<string>();
  const [growwKind, setGrowwKind] = useState<Schemas["FileKind"]>("stocks_holdings");
  const [file, setFile] = useState<File>();
  const [csv, setCsv] = useState<File>();
  const [report, setReport] = useState<Schemas["Report"]>();
  const chosenSource = source ?? uploadSources[0];

  const uploadStatement = (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    if (format === "xlsx") {
      groww.mutate(
        { file, expect: growwKind },
        {
          onSuccess: (r) => {
            setReport(r);
            setFile(undefined);
            toast.success(`${file.name}: imported and reconciled`);
          },
        },
      );
    } else if (chosenSource) {
      statement.mutate(
        { source: chosenSource, file },
        {
          onSuccess: ({ status }) => {
            toast.success(`${file.name}: ${label(status).toLowerCase()}`);
            setFile(undefined);
          },
        },
      );
    }
  };

  const uploadCsv = (e: FormEvent) => {
    e.preventDefault();
    if (!csv) return;
    fincoach.mutate(csv, {
      onSuccess: (stats) => {
        toast.success(
          `Imported: ${Object.entries(stats)
            .map(([k, v]) => `${v} ${label(k).toLowerCase()}`)
            .join(", ")}`,
        );
        setCsv(undefined);
      },
    });
  };

  return (
    <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
      <Card
        title="Upload a statement"
        collapseId="data-upload"
        subtitle="PDFs use the saved passwords for that source. Groww files (xlsx) are checked against what the app already has"
      >
        <form onSubmit={uploadStatement} className="flex flex-wrap gap-2">
          <Segmented<Format>
            label="File type"
            value={format}
            onChange={(next) => {
              setFormat(next);
              setFile(undefined);
            }}
            options={FORMATS}
          />
          {format === "pdf" ? (
            <select
              className="field"
              value={chosenSource ?? ""}
              onChange={(e) => setSource(e.target.value)}
              aria-label="Statement source"
            >
              {uploadSources.map((s) => (
                <option key={s} value={s}>
                  {label(s)}
                </option>
              ))}
            </select>
          ) : (
            <select
              className="field"
              value={growwKind}
              onChange={(e) => setGrowwKind(e.target.value as Schemas["FileKind"])}
              aria-label="Groww export type"
            >
              {GROWW_TYPES.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.text}
                </option>
              ))}
            </select>
          )}
          <FilePicker key={format} accept={ACCEPT[format]} file={file} onFile={setFile} />
          <Button
            type="submit"
            variant="primary"
            icon={<Upload className="size-4" />}
            loading={statement.isPending || groww.isPending}
            disabled={!file || (format === "pdf" && !chosenSource)}
          >
            Upload
          </Button>
        </form>
        {report && <ReconciliationReport report={report} onClose={() => setReport(undefined)} />}
      </Card>

      <Card
        collapseId="data-categories"
        title="Categories"
        subtitle="Learn from a financial-coach export, or re-run the rules"
      >
        <form onSubmit={uploadCsv} className="flex flex-wrap gap-2">
          <FilePicker accept="text/csv,.csv" file={csv} onFile={setCsv} />
          <Button
            type="submit"
            icon={<Upload className="size-4" />}
            loading={fincoach.isPending}
            disabled={!csv}
          >
            Import CSV
          </Button>
        </form>
        <div className="mt-3 flex items-center justify-between gap-3 border-t border-line pt-3">
          <p className="text-xs text-muted">
            Re-link merchants, apply rules and find transfers (runs after every sync).
          </p>
          <Button
            size="sm"
            icon={<Sparkles className="size-3.5" />}
            loading={refresh.isPending}
            onClick={() =>
              refresh.mutate(undefined, {
                onSuccess: (r) =>
                  toast.success(
                    `${r.categorised} categorised, ${r.transfers} transfers found, ${r.left} left`,
                  ),
              })
            }
          >
            Re-run
          </Button>
        </div>
      </Card>
    </div>
  );
}
