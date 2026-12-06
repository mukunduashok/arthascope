import { ChevronDown, ChevronRight } from "lucide-react";
import type { Schemas } from "@/api/client";
import { InlineText } from "@/components/ui/InlineText";
import { accountLabel } from "@/lib/account";
import { label } from "@/lib/format";
import type { AccountGroup } from "./accountGroups";

type Account = Schemas["LedgerAccountOut"];

type Props = {
  groups: AccountGroup[];
  collapsed: ReadonlySet<string>;
  people: Schemas["PersonOut"][];
  onToggle: (kind: string) => void;
  onChangeOwner: (account: Account, ownerId: string) => void;
  onMerge: (account: Account, target: Account) => void;
  onNickname: (account: Account, nickname: string | null) => void;
  onStatementDay: (account: Account, day: number | null) => void;
  onCardNickname: (account: Account, suffix: string, nickname: string | null) => void;
  /** The account being saved, if any. */
  savingId?: number;
  merging: boolean;
};

const NICKNAME_MAX = 60;
// Bank accounts and cards: the ones you tell apart day to day. Folios and demats keep their statement names.
const NICKNAMED_KINDS = new Set<Account["kind"]>(["savings", "current", "credit_card", "wallet"]);
const DAYS = Array.from({ length: 31 }, (_, i) => i + 1);

/**
 * Accounts by kind, each with a nickname and an owner picker (or, for a debit card, the bank account to
 * merge it into). Credit cards also take a statement day; bank accounts name their debit cards.
 */
export function AccountsTable({
  groups,
  collapsed,
  people,
  onToggle,
  onChangeOwner,
  onMerge,
  onNickname,
  onStatementDay,
  onCardNickname,
  savingId,
  merging,
}: Props) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <tbody className="divide-y divide-line">
          {groups.map(({ kind, all, rows }) => [
            <tr key={kind} className="border-t border-line bg-surface-2/50 text-left text-xs text-muted">
              <th className="p-0 font-medium" colSpan={2}>
                <button
                  type="button"
                  aria-expanded={!collapsed.has(kind)}
                  onClick={() => onToggle(kind)}
                  className="flex w-full cursor-pointer items-center gap-1.5 px-5 py-1.5 text-left font-medium hover:text-fg"
                >
                  {collapsed.has(kind) ? (
                    <ChevronRight className="size-3.5" />
                  ) : (
                    <ChevronDown className="size-3.5" />
                  )}
                  {label(kind)}
                  <span className="num font-normal">· {rows.length}</span>
                </button>
              </th>
            </tr>,
            ...(collapsed.has(kind) ? [] : rows).map((a) => (
              <tr key={a.id}>
                <td className="w-full max-w-0 px-5 py-2">
                  {NICKNAMED_KINDS.has(a.kind) ? (
                    <InlineText
                      value={a.nickname}
                      placeholder="Nickname"
                      label={`Nickname for ${a.name}`}
                      maxLength={NICKNAME_MAX}
                      disabled={savingId === a.id}
                      onSave={(nickname) => onNickname(a, nickname)}
                    >
                      <span className="truncate" title={a.name}>
                        {accountLabel(a)}
                      </span>
                    </InlineText>
                  ) : (
                    <div className="truncate" title={a.name}>
                      {a.name}
                    </div>
                  )}
                  {a.is_card_only ? (
                    <div className="text-xs text-warn">Debit card: pick the bank account it belongs to</div>
                  ) : (
                    <div className="truncate text-xs text-muted">
                      {[a.nickname ? a.name : null, a.institution].filter(Boolean).join(" · ")}
                    </div>
                  )}
                  {a.debit_cards.map((card) => (
                    <div key={card.suffix} className="mt-1 flex items-center gap-1.5 text-xs text-muted">
                      <span className="whitespace-nowrap">Debit card ••{card.suffix}</span>
                      <InlineText
                        value={card.nickname}
                        placeholder="Add nickname"
                        label={`Nickname for debit card ending ${card.suffix}`}
                        maxLength={NICKNAME_MAX}
                        disabled={savingId === a.id}
                        onSave={(nickname) => onCardNickname(a, card.suffix, nickname)}
                        className="text-xs text-fg"
                      />
                    </div>
                  ))}
                </td>
                <td className="px-5 py-2 text-right whitespace-nowrap">
                  {a.is_card_only ? (
                    <select
                      className="field h-8 max-w-48 text-xs"
                      value=""
                      aria-label={`Bank account of ${a.name}`}
                      disabled={merging}
                      onChange={(e) => {
                        const target = all.find((r) => r.id === Number(e.target.value));
                        if (target) onMerge(a, target);
                      }}
                    >
                      <option value="">Merge into…</option>
                      {all
                        .filter((r) => r.id !== a.id && !r.is_card_only && r.institution === a.institution)
                        .map((r) => (
                          <option key={r.id} value={r.id}>
                            {r.name}
                            {r.owner ? ` (${r.owner})` : ""}
                          </option>
                        ))}
                    </select>
                  ) : (
                    <div className="flex flex-col items-end gap-1.5">
                      <select
                        className="field h-8 max-w-48 text-xs"
                        value={a.owner_id ?? ""}
                        aria-label={`Owner of ${a.name}`}
                        disabled={savingId === a.id}
                        onChange={(e) => onChangeOwner(a, e.target.value)}
                      >
                        <option value="">Unassigned</option>
                        {people.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                      {a.kind === "credit_card" && (
                        <label className="flex items-center gap-1.5 text-xs text-muted">
                          Statement day
                          <select
                            className="field h-8 text-xs"
                            value={a.statement_day ?? ""}
                            aria-label={`Statement day of ${a.name}`}
                            disabled={savingId === a.id}
                            onChange={(e) =>
                              onStatementDay(a, e.target.value ? Number(e.target.value) : null)
                            }
                          >
                            <option value="">Not set</option>
                            {DAYS.map((d) => (
                              <option key={d} value={d}>
                                {d}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                    </div>
                  )}
                </td>
              </tr>
            )),
          ])}
        </tbody>
      </table>
    </div>
  );
}
