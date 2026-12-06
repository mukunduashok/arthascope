import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import type { BarItem } from "@/components/ui/BarList";
import { ChartTooltip } from "@/components/ui/ChartTooltip";
import { formatPercent } from "@/lib/format";
import { useFormat } from "@/lib/useFormat";

export function AllocationDonut({ slices, total }: { slices: BarItem[]; total: number }) {
  const { money, compact } = useFormat();
  return (
    <div className="flex flex-col items-center gap-6 sm:flex-row xl:flex-col">
      <div className="relative size-44 shrink-0">
        <ResponsiveContainer>
          <PieChart>
            <Pie
              data={slices}
              dataKey="value"
              nameKey="label"
              innerRadius="68%"
              outerRadius="100%"
              paddingAngle={2}
              stroke="none"
              isAnimationActive={false}
            >
              {slices.map((d) => (
                <Cell key={d.key} fill={d.color} />
              ))}
            </Pie>
            <Tooltip
              content={({ active, payload }) => {
                const d = payload?.[0]?.payload as BarItem | undefined;
                return active && d ? (
                  <ChartTooltip
                    title={d.label}
                    rows={[
                      { label: "Value", value: money(d.value), color: d.color },
                      { label: "Share", value: formatPercent((d.value / total) * 100) },
                    ]}
                  />
                ) : null;
              }}
            />
          </PieChart>
        </ResponsiveContainer>
        <div className="pointer-events-none absolute inset-0 grid place-items-center text-center">
          <div>
            <div className="text-[11px] text-muted">Total</div>
            <div className="num text-lg font-semibold">{compact(total)}</div>
          </div>
        </div>
      </div>
      <ul className="w-full space-y-2.5 text-sm">
        {slices.map((d) => (
          <li key={d.key} className="flex items-center justify-between gap-3">
            <span className="flex items-center gap-2">
              <span className="size-2.5 rounded-sm" style={{ backgroundColor: d.color }} />
              {d.label}
            </span>
            <span className="num whitespace-nowrap text-muted">
              <span className="font-medium text-fg">{formatPercent((d.value / total) * 100)}</span>
              <span className="ml-2 inline-block w-16 text-right">{compact(d.value)}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
