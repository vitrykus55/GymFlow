"use client";

import { Pill } from "@/components/ui";
import type { AssignmentSlot, PreviewSlot, SlotStatus } from "@/lib/programs";

type Slot = PreviewSlot & Partial<Pick<AssignmentSlot, "status" | "effective_starts_at" | "effective_ends_at" | "overrides">>;

const STATUS_NOTE: Partial<Record<SlotStatus, string>> = {
  skipped: "Skipped",
  hidden: "Hidden",
  retired: "Removed",
};

function inZone(iso: string, timeZone: string, opts: Intl.DateTimeFormatOptions): string {
  try {
    return new Date(iso).toLocaleString("en-US", { ...opts, timeZone });
  } catch {
    return new Date(iso).toLocaleString("en-US", opts);
  }
}

/** Upcoming program workouts grouped by date, shown in the schedule's time zone. */
export function SchedulePreview({
  slots,
  timeZone,
  limit = 14,
}: {
  slots: Slot[];
  timeZone: string;
  limit?: number;
}) {
  if (slots.length === 0) {
    return <p className="text-sm text-muted">No upcoming workouts in this window.</p>;
  }

  const shown = slots.slice(0, limit);
  const groups: { date: string; label: string; items: Slot[] }[] = [];
  for (const s of shown) {
    const start = s.effective_starts_at ?? s.nominal_starts_at;
    const date = inZone(start, timeZone, { year: "numeric", month: "2-digit", day: "2-digit" });
    let g = groups.at(-1);
    if (!g || g.date !== date) {
      g = { date, label: inZone(start, timeZone, { weekday: "short", month: "short", day: "numeric" }), items: [] };
      groups.push(g);
    }
    g.items.push(s);
  }

  return (
    <div className="space-y-2">
      {groups.map((g) => (
        <div key={g.date} className="flex gap-3">
          <p className="w-24 shrink-0 pt-1.5 text-xs font-bold text-muted">{g.label}</p>
          <ul className="min-w-0 flex-1 space-y-1">
            {g.items.map((s) => {
              const start = s.effective_starts_at ?? s.nominal_starts_at;
              const end = s.effective_ends_at ?? s.nominal_ends_at;
              const note = s.status ? STATUS_NOTE[s.status] : undefined;
              const time = (iso: string) => inZone(iso, timeZone, { hour: "numeric", minute: "2-digit" });
              return (
                <li
                  key={`${s.item_key}-${s.cycle_index}`}
                  className={`flex items-center gap-2 rounded-xl bg-canvas px-3 py-1.5 text-sm ${note ? "opacity-60" : ""}`}
                >
                  <span className="shrink-0 text-xs font-semibold text-muted tabular-nums">
                    {time(start)}–{time(end)}
                  </span>
                  <span className={`min-w-0 flex-1 truncate font-semibold ${s.status === "skipped" ? "line-through" : ""}`}>
                    {s.title}
                  </span>
                  {note && <Pill>{note}</Pill>}
                  {!note && s.overrides?.time && <Pill tone="amber">Moved</Pill>}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      {slots.length > limit && (
        <p className="pl-27 text-xs text-muted">+{slots.length - limit} more in this window</p>
      )}
    </div>
  );
}
