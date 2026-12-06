import { X } from "lucide-react";
import type { Schemas } from "@/api/client";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { formatDate } from "@/lib/format";
import { useFormat } from "@/lib/useFormat";

type Report = Schemas["Report"];
type Status = Schemas["Item"]["status"];

const STATUS: Record<Status, { text: string; tone: Tone }> = {
  matched: { text: "Matched", tone: "pos" },
  updated: { text: "Corrected", tone: "warn" },
  added: { text: "Added", tone: "accent" },
  closed: { text: "Closed", tone: "warn" },
  history: { text: "History only", tone: "neutral" },
  not_in_app: { text: "Not in app", tone: "neutral" },
  unresolved: { text: "Needs attention", tone: "neg" },
};
const ORDER: Status[] = ["matched", "updated", "added", "closed", "history", "not_in_app", "unresolved"];

const KIND_TITLE: Record<Report["kind"], string> = {
  stocks_holdings: "Stocks holdings",
  stocks_orders: "Stocks transactions",
  mf_holdings: "Mutual fund holdings",
  mf_orders: "Mutual fund transactions",
};

/** What an uploaded broker file did: how it compared with the app, and every difference. */
export function ReconciliationReport({ report, onClose }: { report: Report; onClose: () => void }) {
  const { money, number } = useFormat();
  const units = (value: string | null | undefined) => (value == null ? "—" : number(value));
  return (
    <div className="mt-4 rounded-xl border border-line">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-3 py-2">
        <div className="min-w-0 text-sm">
          <span className="font-medium">{KIND_TITLE[report.kind]}</span>
          <span className="text-muted">
            {" "}
            · {report.holder}
            {report.as_of && ` · as on ${formatDate(report.as_of)}`}
          </span>
        </div>
        <Button size="sm" variant="ghost" icon={<X className="size-3.5" />} onClick={onClose}>
          Dismiss
        </Button>
      </div>
      <div className="flex flex-wrap gap-1.5 px-3 py-2">
        {ORDER.filter((s) => report.counts[s]).map((s) => (
          <Badge key={s} tone={STATUS[s].tone}>
            <span className="num">{report.counts[s]}</span> {STATUS[s].text.toLowerCase()}
          </Badge>
        ))}
        {Object.keys(report.counts).length === 0 && <span className="text-xs text-muted">Nothing found</span>}
      </div>
      {report.items.length > 0 && (
        <div className="max-h-80 overflow-auto border-t border-line">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-surface-2 text-left text-muted">
              <tr>
                <th className="px-3 py-1.5 font-medium">Holding</th>
                <th className="px-2 py-1.5 text-right font-medium">App</th>
                <th className="px-2 py-1.5 text-right font-medium">File</th>
                <th className="px-3 py-1.5 font-medium">Result</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {report.items.map((item, i) => (
                // The list is a fixed response: position is a stable key.
                // biome-ignore lint/suspicious/noArrayIndexKey: items have no id
                <tr key={i}>
                  <td className="max-w-56 px-3 py-1.5">
                    <div className="truncate font-medium" title={item.name}>
                      {item.name}
                    </div>
                    {item.day && <div className="text-muted">{formatDate(item.day)}</div>}
                  </td>
                  <td className="num px-2 py-1.5 text-right text-muted">
                    {units(item.units_app)}
                    {item.value_app != null && <div>{money(item.value_app)}</div>}
                  </td>
                  <td className="num px-2 py-1.5 text-right">
                    {units(item.units_file)}
                    {item.value_file != null && <div className="text-muted">{money(item.value_file)}</div>}
                  </td>
                  <td className="px-3 py-1.5">
                    <Badge tone={STATUS[item.status].tone}>{STATUS[item.status].text}</Badge>
                    {item.note && <div className="mt-0.5 text-muted">{item.note}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {report.omitted > 0 && (
            <p className="px-3 py-2 text-xs text-muted">…and {report.omitted} more not shown.</p>
          )}
        </div>
      )}
    </div>
  );
}
