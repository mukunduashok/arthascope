import { Users } from "lucide-react";
import { useEffect } from "react";
import { usePeople } from "@/api/queries/accounts";
import { setProfile, useProfile } from "@/lib/profile";

/** Chooses whose accounts the dashboard shows: one person, or everyone together. */
export function ProfileSelect({ className }: { className?: string }) {
  const people = usePeople();
  const profile = useProfile();

  // A remembered person that no longer exists would show an empty dashboard.
  useEffect(() => {
    if (people.data && profile !== "all" && !people.data.some((p) => p.id === profile)) setProfile("all");
  }, [people.data, profile]);

  return (
    <label className={className}>
      <span className="sr-only">Profile</span>
      <div className="relative">
        <Users className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted" />
        <select
          className="field w-full pl-8"
          value={profile}
          onChange={(e) => setProfile(e.target.value === "all" ? "all" : Number(e.target.value))}
        >
          <option value="all">All profiles</option>
          {people.data?.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </div>
    </label>
  );
}
