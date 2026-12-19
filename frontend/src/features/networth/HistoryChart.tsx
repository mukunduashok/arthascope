import { TrendingUp } from "lucide-react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ChartTooltip } from "@/components/ui/ChartTooltip";
import { EmptyState } from "@/components/ui/States";
import { formatDate } from "@/lib/dates";
import { toNumber } from "@/lib/format";
import { useFormat } from "@/lib/useFormat";

const COLOR = "#6366f1";

export function HistoryChart({ points }: { points: { as_of: string; total: string }[] }) {
  const { money, compact, hidden } = useFormat();
  if (points.length < 2) {
    return (
      <EmptyState icon={<TrendingUp className="size-5" />} title="History builds up daily">
        The worker records your net worth every evening; the chart appears after the second day.
      </EmptyState>
    );
  }
  const data = points.map((p) => ({ day: p.as_of, total: toNumber(p.total) }));
  return (
    <div className="h-64 w-full">
      <ResponsiveContainer>
        <AreaChart data={data} margin={{ top: 8, right: 4, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id="nw-fill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={COLOR} stopOpacity={0.3} />
              <stop offset="100%" stopColor={COLOR} stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid vertical={false} stroke="currentColor" strokeOpacity={0.08} />
          <XAxis
            dataKey="day"
            tickFormatter={(d: string) => formatDate(d).replace(/ \d{4}$/, "")}
            tick={{ fontSize: 11, fill: "#8b92a5" }}
            tickLine={false}
            axisLine={false}
            minTickGap={40}
          />
          <YAxis
            tickFormatter={compact}
            hide={hidden}
            tick={{ fontSize: 11, fill: "#8b92a5" }}
            tickLine={false}
            axisLine={false}
            width={64}
            domain={["auto", "auto"]}
          />
          <Tooltip
            cursor={{ stroke: COLOR, strokeOpacity: 0.3 }}
            content={({ active, payload }) => {
              const p = payload?.[0]?.payload as { day: string; total: number } | undefined;
              return active && p ? (
                <ChartTooltip
                  title={formatDate(p.day)}
                  rows={[{ label: "Net worth", value: money(p.total) }]}
                />
              ) : null;
            }}
          />
          <Area type="monotone" dataKey="total" stroke={COLOR} strokeWidth={2} fill="url(#nw-fill)" />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
