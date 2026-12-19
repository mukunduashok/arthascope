import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Schemas } from "@/api/client";
import { ChartTooltip } from "@/components/ui/ChartTooltip";
import { formatMonth } from "@/lib/dates";
import { toNumber } from "@/lib/format";
import { useFormat } from "@/lib/useFormat";

const INCOME = "#10b981";
const SPENDING = "#6366f1";

type Props = { months: Schemas["MonthTotals"][]; selected: string; onSelect: (month: string) => void };

export function TrendChart({ months, selected, onSelect }: Props) {
  const { money, compact, hidden } = useFormat();
  const data = months.map((m) => ({
    month: m.month,
    income: toNumber(m.income),
    spending: toNumber(m.spending),
  }));
  return (
    <div className="h-60 w-full">
      <ResponsiveContainer>
        <BarChart
          data={data}
          margin={{ top: 8, right: 4, bottom: 0, left: 0 }}
          barGap={2}
          onClick={(state) => {
            const month = data[Number(state?.activeTooltipIndex)]?.month;
            if (month) onSelect(month);
          }}
          className="cursor-pointer"
        >
          <CartesianGrid vertical={false} stroke="currentColor" strokeOpacity={0.08} />
          <XAxis
            dataKey="month"
            tickFormatter={(m: string) => formatMonth(m, true)}
            tick={{ fontSize: 11, fill: "#8b92a5" }}
            tickLine={false}
            axisLine={false}
          />
          <YAxis
            tickFormatter={compact}
            hide={hidden}
            tick={{ fontSize: 11, fill: "#8b92a5" }}
            tickLine={false}
            axisLine={false}
            width={56}
          />
          <Tooltip
            cursor={{ fill: "currentColor", fillOpacity: 0.05 }}
            content={({ active, payload }) => {
              const p = payload?.[0]?.payload as (typeof data)[number] | undefined;
              return active && p ? (
                <ChartTooltip
                  title={formatMonth(p.month)}
                  rows={[
                    { label: "Income", value: money(p.income), color: INCOME },
                    { label: "Spending", value: money(p.spending), color: SPENDING },
                    { label: "Saved", value: money(p.income - p.spending) },
                  ]}
                />
              ) : null;
            }}
          />
          {(["income", "spending"] as const).map((key) => (
            <Bar key={key} dataKey={key} radius={[4, 4, 0, 0]} maxBarSize={18} isAnimationActive={false}>
              {data.map((d) => (
                <Cell
                  key={d.month}
                  fill={key === "income" ? INCOME : SPENDING}
                  fillOpacity={d.month === selected ? 1 : 0.35}
                />
              ))}
            </Bar>
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function TrendLegend() {
  return (
    <div className="flex gap-3 text-xs text-muted">
      {[
        ["Income", INCOME],
        ["Spending", SPENDING],
      ].map(([name, color]) => (
        <span key={name} className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-sm" style={{ backgroundColor: color }} />
          {name}
        </span>
      ))}
    </div>
  );
}
