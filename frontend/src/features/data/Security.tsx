import { Fingerprint, LogOut, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";
import {
  passkeysSupported,
  useChangePin,
  useDeletePasskey,
  useLogout,
  usePasskeys,
  useRegisterPasskey,
} from "@/api/queries/auth";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { QueryBoundary } from "@/components/ui/QueryBoundary";
import { PinInput } from "@/features/auth/SignIn";

function ChangePin() {
  const change = useChangePin();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");

  const submit = (e: FormEvent) => {
    e.preventDefault();
    change.mutate(
      { current_pin: current, new_pin: next },
      {
        onSuccess: () => {
          setCurrent("");
          setNext("");
          toast.success("PIN changed · other devices were signed out");
        },
      },
    );
  };

  return (
    <form onSubmit={submit} className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_1fr_auto]">
      <PinInput value={current} onChange={setCurrent} label="Current PIN" autoComplete="current-password" />
      <PinInput value={next} onChange={setNext} label="New PIN" autoComplete="new-password" />
      <Button
        type="submit"
        variant="primary"
        loading={change.isPending}
        disabled={current.length !== 6 || next.length !== 6}
      >
        Change PIN
      </Button>
    </form>
  );
}

function Passkeys() {
  const passkeys = usePasskeys();
  const register = useRegisterPasskey();
  const remove = useDeletePasskey();
  const [name, setName] = useState("");

  const add = (e: FormEvent) => {
    e.preventDefault();
    register.mutate(name.trim(), {
      onSuccess: () => {
        setName("");
        toast.success("Passkey added");
      },
    });
  };

  return (
    <div className="space-y-3">
      <QueryBoundary query={passkeys} skeleton="h-12">
        {(saved) =>
          saved.length ? (
            <ul className="divide-y divide-line rounded-xl border border-line">
              {saved.map((p) => (
                <li key={p.id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                  <span className="flex min-w-0 items-center gap-2">
                    <Fingerprint className="size-3.5 shrink-0 text-muted" />
                    <span className="truncate">{p.name}</span>
                    <span className="text-xs text-muted">
                      {p.last_used_at
                        ? `used ${new Date(p.last_used_at).toLocaleDateString()}`
                        : "not used yet"}
                    </span>
                  </span>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Remove passkey ${p.name}`}
                    loading={remove.isPending && remove.variables === p.id}
                    onClick={() => window.confirm(`Remove passkey "${p.name}"?`) && remove.mutate(p.id)}
                  >
                    <Trash2 className="size-4" />
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">No passkeys yet.</p>
          )
        }
      </QueryBoundary>
      {passkeysSupported() ? (
        <form onSubmit={add} className="flex gap-2">
          <input
            className="field min-w-0 flex-1"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Name this device (e.g. My phone)"
            aria-label="Passkey name"
            maxLength={60}
            required
          />
          <Button type="submit" loading={register.isPending} icon={<Fingerprint className="size-4" />}>
            Add
          </Button>
        </form>
      ) : (
        <p className="text-xs text-muted">
          Fingerprint and face unlock need https (for example Tailscale Serve) or localhost, and a recent
          browser.
        </p>
      )}
      <p className="text-xs text-muted">A passkey works only on the address it was added from.</p>
    </div>
  );
}

export function Security() {
  const logout = useLogout();
  return (
    <Card
      title="Security"
      collapseId="data-security"
      subtitle="PIN and fingerprint / face unlock"
      action={
        <Button
          size="sm"
          icon={<LogOut className="size-3.5" />}
          loading={logout.isPending}
          onClick={() => logout.mutate()}
        >
          Sign out
        </Button>
      }
    >
      <div className="space-y-5">
        <ChangePin />
        <Passkeys />
      </div>
    </Card>
  );
}
