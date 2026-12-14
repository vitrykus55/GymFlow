"use client";

import { useState } from "react";

import { ChevronIcon, PlusIcon, RepeatIcon, UsersIcon } from "@/components/icons";
import { Banner, primaryButton, Skeleton } from "@/components/ui";
import { WeekCalendar } from "@/components/week-calendar";
import {
  WorkoutDetailsDialog,
  WorkoutFormDialog,
  type WorkoutDraft,
} from "@/components/workout-dialogs";
import { useWeekEvents, type CalendarEvent } from "@/lib/calendar";
import { addDays, now, startOfWeek } from "@/lib/date";
import { useProgramSources } from "@/lib/program-sources";

function weekLabel(weekStart: Date): string {
  const end = addDays(weekStart, 6);
  const startLabel = weekStart.toLocaleDateString("en-US", { month: "long", day: "numeric" });
  const endLabel =
    end.getMonth() === weekStart.getMonth()
      ? String(end.getDate())
      : end.toLocaleDateString("en-US", { month: "long", day: "numeric" });
  return `${startLabel} – ${endLabel}, ${end.getFullYear()}`;
}

export default function CalendarPage() {
  const [today] = useState(now);
  const [weekShift, setWeekShift] = useState(0);
  const weekStart = addDays(startOfWeek(today), weekShift * 7);
  const { events, loading, error, create, update, remove } = useWeekEvents(weekStart);
  const sourceOf = useProgramSources();

  const [draft, setDraft] = useState<WorkoutDraft | null>(null);
  const [draftKey, setDraftKey] = useState(0);
  const [selected, setSelected] = useState<CalendarEvent | null>(null);

  function openDraft(next: WorkoutDraft) {
    setDraftKey((k) => k + 1);
    setDraft(next);
  }

  function newWorkout(start?: Date) {
    let from = start;
    if (!from) {
      // This week: the next full hour today (evening if it's late). Other weeks: Monday 18:00.
      from = new Date(weekShift === 0 ? today : weekStart);
      if (weekShift === 0 && today.getHours() < 22) {
        from.setHours(Math.max(today.getHours() + 1, 6), 0, 0, 0);
      } else {
        from.setHours(18, 0, 0, 0);
      }
    }
    openDraft({
      title: "",
      description: "",
      start: from,
      end: new Date(from.getTime() + 60 * 60_000),
    });
  }

  function editSelected() {
    if (!selected) return;
    openDraft({
      id: selected.id,
      occurrence: !!selected.program,
      title: selected.title,
      description: selected.description ?? "",
      start: new Date(selected.starts_at),
      end: new Date(selected.ends_at),
    });
    setSelected(null);
  }

  const planned = events.length;
  const done = events.filter((e) => new Date(e.ends_at) <= today).length;
  const minutes = events.reduce(
    (sum, e) => sum + (new Date(e.ends_at).getTime() - new Date(e.starts_at).getTime()) / 60_000,
    0,
  );
  const hoursLabel = minutes % 60 === 0 ? `${minutes / 60} h` : `${(minutes / 60).toFixed(1)} h`;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-4xl font-extrabold tracking-tight sm:text-5xl">My calendar</h1>
          <p className="mt-2 text-lg text-muted">
            Plan your workouts and keep notes for every session.
          </p>
        </div>
        <button type="button" onClick={() => newWorkout()} className={primaryButton}>
          <PlusIcon width={18} height={18} /> New workout
        </button>
      </div>

      {error && <Banner tone="warn">Your calendar couldn&apos;t be loaded. {error}</Banner>}

      <section className="rounded-3xl border border-line bg-surface p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <button
              type="button"
              aria-label="Previous week"
              onClick={() => setWeekShift((w) => w - 1)}
              className="grid size-9 place-items-center rounded-full hover:bg-canvas"
            >
              <ChevronIcon className="rotate-180" width={18} height={18} />
            </button>
            <span className="min-w-48 text-center font-bold">{weekLabel(weekStart)}</span>
            <button
              type="button"
              aria-label="Next week"
              onClick={() => setWeekShift((w) => w + 1)}
              className="grid size-9 place-items-center rounded-full hover:bg-canvas"
            >
              <ChevronIcon width={18} height={18} />
            </button>
            {weekShift !== 0 && (
              <button
                type="button"
                onClick={() => setWeekShift(0)}
                className="ml-1 rounded-full bg-canvas px-3 py-1.5 text-sm font-semibold hover:bg-line"
              >
                Today
              </button>
            )}
          </div>
          <div className="flex gap-2 text-sm">
            <span className="rounded-full bg-canvas px-3 py-1.5">
              <strong>{planned}</strong> planned
            </span>
            <span className="rounded-full bg-canvas px-3 py-1.5">
              <strong>{done}</strong> done
            </span>
            <span className="rounded-full bg-canvas px-3 py-1.5">
              <strong>{hoursLabel}</strong> total
            </span>
          </div>
        </div>

        <div className="mt-5">
          {loading && events.length === 0 ? (
            <Skeleton className="h-[480px] w-full rounded-2xl" />
          ) : (
            <WeekCalendar
              weekStart={weekStart}
              events={events}
              today={today}
              onSlotClick={(start) => newWorkout(start)}
              onEventClick={setSelected}
            />
          )}
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-muted">
          <span className="hidden md:inline">Click an empty slot to plan a workout, or a workout to see its notes.</span>
          <span className="flex items-center gap-1.5 md:ml-auto">
            <span className="size-3 rounded bg-lime" /> Your workout
          </span>
          <span className="flex items-center gap-1.5">
            <RepeatIcon width={13} height={13} /> From a program
          </span>
          <span className="flex items-center gap-1.5">
            <span className="grid size-3 place-items-center rounded bg-ink" />
            <UsersIcon width={13} height={13} /> Group program
          </span>
        </div>
      </section>

      {draft && (
        <WorkoutFormDialog
          key={draftKey}
          draft={draft}
          onClose={() => setDraft(null)}
          onSubmit={(input) => (draft.id !== undefined ? update(draft.id, input) : create(input))}
        />
      )}

      {selected && (
        <WorkoutDetailsDialog
          event={selected}
          source={sourceOf(selected)}
          onClose={() => setSelected(null)}
          onEdit={editSelected}
          onDelete={() => remove(selected.id)}
        />
      )}
    </div>
  );
}
