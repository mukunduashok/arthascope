import { Fingerprint } from "lucide-react";
import { type FormEvent, useState } from "react";
import { passkeysSupported, useLogin, useLoginWithPasskey, useSetupPin } from "@/api/queries/auth";
import { Button } from "@/components/ui/Button";
import { RestoreFromDrive } from "./RestoreFromDrive";

/** A 6-digit PIN field; the number pad shows on phones. */
export function PinInput({
  value,
  onChange,
  label,
  autoComplete = "off",
}: {
  value: string;
  onChange: (pin: string) => void;
  label: string;
  autoComplete?: string;
}) {
  return (
    <input
      className="field w-full text-center text-lg tracking-[0.6em]"
      type="password"
      inputMode="numeric"
      pattern="\d{6}"
      maxLength={6}
      value={value}
      onChange={(e) => onChange(e.target.value.replace(/\D/g, ""))}
      aria-label={label}
      placeholder="••••••"
      autoComplete={autoComplete}
    />
  );
}

/** First run asks for a new PIN (twice); afterwards it asks for the PIN or a passkey. */
export function SignIn({ setup, hasPasskeys }: { setup: boolean; hasPasskeys: boolean }) {
  const [pin, setPin] = useState("");
  const [again, setAgain] = useState("");
  const login = useLogin();
  const create = useSetupPin();
  const passkey = useLoginWithPasskey();
  const mismatch = setup && again.length === 6 && again !== pin;
  const ready = pin.length === 6 && (!setup || again === pin);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    (setup ? create : login).mutate(pin, { onError: () => setPin("") });
  };

  return (
    <div className="grid min-h-dvh place-items-center px-4">
      <form onSubmit={submit} className="w-full max-w-xs space-y-4 text-center">
        <img src="/icon.svg" alt="" className="mx-auto size-12" />
        <h1 className="text-lg font-semibold tracking-tight">
          {setup ? "Choose a 6-digit PIN" : "Enter your PIN"}
        </h1>
        {setup && (
          <p className="text-xs text-muted">
            This protects your financial data. You can add fingerprint or face unlock afterwards.
          </p>
        )}
        <PinInput
          value={pin}
          onChange={setPin}
          label={setup ? "New PIN" : "PIN"}
          autoComplete={setup ? "new-password" : "current-password"}
        />
        {setup && (
          <PinInput value={again} onChange={setAgain} label="Repeat the PIN" autoComplete="new-password" />
        )}
        {mismatch && <p className="text-xs text-neg">The PINs differ.</p>}
        <Button
          type="submit"
          variant="primary"
          className="w-full"
          disabled={!ready}
          loading={login.isPending || create.isPending}
        >
          {setup ? "Set PIN" : "Unlock"}
        </Button>
        {!setup && hasPasskeys && passkeysSupported() && (
          <Button
            className="w-full"
            icon={<Fingerprint className="size-4" />}
            loading={passkey.isPending}
            onClick={() => passkey.mutate()}
          >
            Use fingerprint or face
          </Button>
        )}
        {setup && <RestoreFromDrive />}
      </form>
    </div>
  );
}
