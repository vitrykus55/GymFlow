"use client";

import { useCallback, useEffect, useState } from "react";

import { useAuth } from "@/lib/auth";
import { addDays, now, startOfWeek } from "@/lib/date";
import { weekSessions } from "@/lib/mock";

/** A planned workout as returned by GET /api/v1/calendar/events. */
export type CalendarEvent = {
  id: number;
  created_by_user_id: number;
  title: string;
  description: string | null;
  starts_at: string; // UTC ISO
  ends_at: string;
  created_at: string;
  updated_at: string;
  kind: "planned_workout";
  can_edit: boolean;
  can_delete: boolean;
};

export type WorkoutInput = {
  title: string;
  description: string | null;
  starts_at: string; // with explicit offset
  ends_at: string;
};

/** "2026-12-07T18:00:00+01:00": local wall time with the browser's UTC offset. */
export function toOffsetISO(d: Date): string {
  const pad = (n: number) => String(Math.abs(n)).padStart(2, "0");
  const offset = -d.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` +
    `T${pad(d.getHours())}:${pad(d.getMinutes())}:00` +
    `${sign}${pad(Math.trunc(offset / 60))}:${pad(offset % 60)}`
  );
}

// ---------- Demo mode: an in-memory calendar ----------

let demoStore: CalendarEvent[] | null = null;
let demoNextId = 1000;

function demoEvents(): CalendarEvent[] {
  if (demoStore) return demoStore;
  const week = startOfWeek(now());
  const notes: Record<string, string> = {
    Strength: "Squat 3 × 10\nBench press 3 × 8\nDumbbell row 3 × 12",
    "Full Body": "Deadlift 3 × 6\nPush-ups 3 × 15\nPlank 3 × 45 sec",
    Mobility: "Hip openers, thoracic rotations, 20 min stretching",
    Cardio: "5 km easy run",
  };
  demoStore = [-1, 0, 1].flatMap((weekOffset) =>
    weekSessions.map((s, i) => {
      const start = addDays(week, weekOffset * 7 + s.dayOffset);
      start.setHours(s.hour, s.minute ?? 0, 0, 0);
      const end = new Date(start.getTime() + 60 * 60_000);
      const stamp = start.toISOString();
      return {
        id: (weekOffset + 1) * 10 + i + 1,
        created_by_user_id: 0,
        title: s.title,
        description: notes[s.title] ?? null,
        starts_at: stamp,
        ends_at: end.toISOString(),
        created_at: stamp,
        updated_at: stamp,
        kind: "planned_workout" as const,
        can_edit: true,
        can_delete: true,
      };
    }),
  );
  return demoStore;
}

function inRange(e: CalendarEvent, from: Date, to: Date): boolean {
  return new Date(e.starts_at) < to && new Date(e.ends_at) > from;
}

function byStart(a: CalendarEvent, b: CalendarEvent): number {
  return a.starts_at.localeCompare(b.starts_at) || a.id - b.id;
}

// ---------- Hook ----------

type Loaded = { key: string; events: CalendarEvent[]; error: string };

/**
 * Workouts for the week starting at `weekStart` (local Monday 00:00), plus create/update/delete.
 * Mutations reload the week afterwards so the grid always shows what the server stored.
 */
export function useWeekEvents(weekStart: Date) {
  const { authFetch, isDemo } = useAuth();
  const fromMs = weekStart.getTime();
  const key = `${fromMs}`;
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    let cancelled = false;
    const from = new Date(fromMs);
    const to = addDays(from, 7);
    const load = isDemo
      ? Promise.resolve(demoEvents().filter((e) => inRange(e, from, to)).sort(byStart))
      : authFetch<CalendarEvent[]>(
          `/api/v1/calendar/events?from=${encodeURIComponent(toOffsetISO(from))}` +
            `&to=${encodeURIComponent(toOffsetISO(to))}`,
        );
    load
      .then((events) => {
        if (!cancelled) setLoaded({ key: `${fromMs}`, events, error: "" });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const error = err instanceof Error ? err.message : "Could not load your calendar.";
        setLoaded({ key: `${fromMs}`, events: [], error });
      });
    return () => {
      cancelled = true;
    };
  }, [authFetch, isDemo, fromMs, version]);

  const create = useCallback(
    async (input: WorkoutInput) => {
      if (isDemo) {
        const stamp = now().toISOString();
        demoEvents().push({
          ...input,
          id: demoNextId++,
          created_by_user_id: 0,
          starts_at: new Date(input.starts_at).toISOString(),
          ends_at: new Date(input.ends_at).toISOString(),
          created_at: stamp,
          updated_at: stamp,
          kind: "planned_workout",
          can_edit: true,
          can_delete: true,
        });
      } else {
        await authFetch("/api/v1/calendar/workouts", {
          method: "POST",
          body: JSON.stringify(input),
        });
      }
      reload();
    },
    [authFetch, isDemo, reload],
  );

  const update = useCallback(
    async (id: number, input: WorkoutInput) => {
      if (isDemo) {
        const e = demoEvents().find((x) => x.id === id);
        if (e) {
          Object.assign(e, {
            ...input,
            starts_at: new Date(input.starts_at).toISOString(),
            ends_at: new Date(input.ends_at).toISOString(),
            updated_at: now().toISOString(),
          });
        }
      } else {
        await authFetch(`/api/v1/calendar/workouts/${id}`, {
          method: "PATCH",
          body: JSON.stringify(input),
        });
      }
      reload();
    },
    [authFetch, isDemo, reload],
  );

  const remove = useCallback(
    async (id: number) => {
      if (isDemo) {
        demoStore = demoEvents().filter((x) => x.id !== id);
      } else {
        await authFetch<void>(`/api/v1/calendar/workouts/${id}`, { method: "DELETE" });
      }
      reload();
    },
    [authFetch, isDemo, reload],
  );

  const current = loaded?.key === key ? loaded : null;
  return {
    events: current?.events ?? [],
    loading: current === null,
    error: current?.error ?? "",
    reload,
    create,
    update,
    remove,
  };
}
