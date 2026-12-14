"use client";

import { useState, type FormEvent } from "react";

import { PlusIcon } from "@/components/icons";
import { ErrorText, Field, inputClass, Modal, primaryButton, secondaryButton } from "@/components/ui";
import { errorMessage } from "@/lib/api";
import type { CycleItem, ProgramPattern } from "@/lib/programs";

const MAX_DAYS = 366;
const MAX_ITEMS = 128;

type Draft = {
  key: string; // React key only
  item_key?: string;
  day: number;
  local_start: string;
  duration: string;
  title: string;
  description: string;
  showNotes: boolean;
};

let draftSeq = 0;
const nextKey = () => `draft-${++draftSeq}`;

function toDraft(item: CycleItem): Draft {
  return {
    key: item.item_key ?? nextKey(),
    item_key: item.item_key,
    day: item.day,
    local_start: item.local_start.slice(0, 5),
    duration: String(item.duration_minutes),
    title: item.title,
    description: item.description ?? "",
    showNotes: !!item.description,
  };
}

function newDraft(day: number, after?: Draft): Draft {
  return {
    key: nextKey(),
    day,
    local_start: after?.local_start ?? "18:00",
    duration: after?.duration ?? "60",
    title: "",
    description: "",
    showNotes: false,
  };
}

const sortItems = (a: Draft, b: Draft) => a.day - b.day || a.local_start.localeCompare(b.local_start);

const smallInput =
  "w-full min-w-0 rounded-lg border border-line bg-white px-2.5 py-2 text-sm outline-none focus:border-ink focus:ring-2 focus:ring-lime/60";

/**
 * Edits a program pattern: name, description, cycle length and the workouts on each cycle day.
 * Used for templates and for running schedules (which keep each item's item_key).
 */
export function ProgramEditorDialog({
  title,
  initial,
  saveLabel,
  note,
  onSave,
  onClose,
}: {
  title: string;
  initial?: ProgramPattern;
  saveLabel: string;
  note?: string;
  onSave: (pattern: ProgramPattern) => Promise<void>;
  onClose: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [cycle, setCycle] = useState(String(initial?.cycle_days ?? 7));
  const [items, setItems] = useState<Draft[]>(() =>
    initial ? initial.items.map(toDraft).sort(sortItems) : [{ ...newDraft(1), title: "" }],
  );
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const cycleDays = Math.min(MAX_DAYS, Math.max(1, Math.trunc(Number(cycle)) || 1));
  const outside = items.filter((i) => i.day > cycleDays);

  const update = (key: string, patch: Partial<Draft>) =>
    setItems((list) => list.map((i) => (i.key === key ? { ...i, ...patch } : i)));
  const remove = (key: string) => setItems((list) => list.filter((i) => i.key !== key));
  const add = (day: number) =>
    setItems((list) => {
      const last = list.filter((i) => i.day === day).at(-1);
      return [...list, newDraft(day, last)];
    });

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    if (!name.trim()) return setError("Give the program a name.");
    const n = Number(cycle);
    if (!Number.isInteger(n) || n < 1 || n > MAX_DAYS) {
      return setError(`The cycle must be 1–${MAX_DAYS} days.`);
    }
    if (items.length === 0) return setError("Add at least one workout.");
    if (items.length > MAX_ITEMS) return setError(`A program can have up to ${MAX_ITEMS} workouts.`);
    if (outside.length) return setError("Some workouts are on days outside the cycle. Remove or move them.");
    for (const i of items) {
      const d = Number(i.duration);
      if (!i.title.trim()) return setError(`Day ${i.day}: every workout needs a title.`);
      if (!/^\d{2}:\d{2}$/.test(i.local_start)) return setError(`Day ${i.day}: pick a start time.`);
      if (!Number.isInteger(d) || d < 1 || d > 1440) {
        return setError(`Day ${i.day}: duration must be 1–1440 minutes.`);
      }
    }
    setSaving(true);
    try {
      await onSave({
        name: name.trim(),
        description: description.trim() || null,
        cycle_days: n,
        items: [...items].sort(sortItems).map((i) => ({
          ...(i.item_key ? { item_key: i.item_key } : {}),
          day: i.day,
          local_start: i.local_start,
          duration_minutes: Number(i.duration),
          title: i.title.trim(),
          description: i.description.trim() || null,
        })),
      });
    } catch (err) {
      setError(errorMessage(err));
      setSaving(false);
    }
  }

  const days = Array.from({ length: cycleDays }, (_, i) => i + 1);
  const trainingDays = new Set(items.filter((i) => i.day <= cycleDays).map((i) => i.day)).size;

  return (
    <Modal open onClose={onClose} title={title} size="lg">
      {note && <p className="mt-1 text-sm text-muted">{note}</p>}
      <form className="mt-5 space-y-5" onSubmit={submit} noValidate>
        <div className="grid gap-4 sm:grid-cols-[1fr_160px]">
          <Field
            label="Name"
            required
            maxLength={120}
            placeholder="e.g. Weekly strength split"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <Field
            label="Cycle length"
            type="number"
            min={1}
            max={MAX_DAYS}
            inputMode="numeric"
            value={cycle}
            onChange={(e) => setCycle(e.target.value)}
            hint="days · 7 = weekly"
          />
        </div>
        <div>
          <label htmlFor="program-description" className="block text-sm font-semibold">
            Description <span className="font-normal text-muted">(optional)</span>
          </label>
          <textarea
            id="program-description"
            rows={2}
            maxLength={5000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className={`${inputClass} resize-y border-line`}
          />
        </div>

        <div>
          <div className="flex items-baseline justify-between">
            <h3 className="font-bold">Cycle</h3>
            <p className="text-xs text-muted">
              {items.length} workout{items.length === 1 ? "" : "s"} · {trainingDays} training day
              {trainingDays === 1 ? "" : "s"} · {cycleDays - trainingDays} rest
            </p>
          </div>
          <p className="text-xs text-muted">
            Day 1 is the start date. After the last day the cycle repeats. Empty days are rest days.
          </p>

          <ol className="mt-3 space-y-2">
            {days.map((day) => {
              const dayItems = items.filter((i) => i.day === day);
              return (
                <li key={day} className="rounded-2xl bg-canvas p-3">
                  <div className="flex items-center justify-between gap-3">
                    <span className="text-sm font-bold">
                      Day {day}
                      {dayItems.length === 0 && <span className="ml-2 font-normal text-muted">Rest day</span>}
                    </span>
                    <button
                      type="button"
                      onClick={() => add(day)}
                      disabled={items.length >= MAX_ITEMS}
                      className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-bold text-ink/70 hover:bg-surface hover:text-ink disabled:opacity-40"
                    >
                      <PlusIcon width={14} height={14} /> Add workout
                    </button>
                  </div>
                  {dayItems.length > 0 && (
                    <div className="mt-2 space-y-2">
                      {dayItems.map((item) => (
                        <ItemRow key={item.key} item={item} onChange={update} onRemove={remove} />
                      ))}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>

          {outside.length > 0 && (
            <div className="mt-3 rounded-2xl bg-amber-50 p-3 ring-1 ring-amber-200">
              <p className="text-sm font-bold text-amber-900">Outside the {cycleDays}-day cycle</p>
              <div className="mt-2 space-y-2">
                {outside.map((item) => (
                  <ItemRow key={item.key} item={item} onChange={update} onRemove={remove} showDay maxDay={cycleDays} />
                ))}
              </div>
            </div>
          )}
        </div>

        <ErrorText>{error}</ErrorText>
        <div className="sticky -bottom-6 -mx-6 -mb-6 flex justify-end gap-3 border-t border-line bg-surface px-6 py-4 sm:-bottom-8 sm:-mx-8 sm:-mb-8 sm:px-8">
          <button type="button" onClick={onClose} className={secondaryButton}>
            Cancel
          </button>
          <button type="submit" disabled={saving} className={primaryButton}>
            {saving ? "Saving…" : saveLabel}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function ItemRow({
  item,
  onChange,
  onRemove,
  showDay = false,
  maxDay,
}: {
  item: Draft;
  onChange: (key: string, patch: Partial<Draft>) => void;
  onRemove: (key: string) => void;
  showDay?: boolean;
  maxDay?: number;
}) {
  return (
    <div className="rounded-xl bg-surface p-2.5">
      <div className="grid grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_auto] gap-2 sm:grid-cols-[136px_96px_minmax(0,1fr)_auto]">
        <label className="min-w-0">
          <span className="sr-only">Start time</span>
          <input
            type="time"
            required
            value={item.local_start}
            onChange={(e) => onChange(item.key, { local_start: e.target.value })}
            className={smallInput}
          />
        </label>
        <label className="relative min-w-0">
          <span className="sr-only">Duration in minutes</span>
          <input
            type="number"
            min={1}
            max={1440}
            inputMode="numeric"
            value={item.duration}
            onChange={(e) => onChange(item.key, { duration: e.target.value })}
            className={`${smallInput} pr-9`}
          />
          <span className="pointer-events-none absolute top-1/2 right-2.5 -translate-y-1/2 text-xs text-muted">min</span>
        </label>
        <label className="min-w-0 max-sm:order-last max-sm:col-span-3">
          <span className="sr-only">Title</span>
          <input
            required
            maxLength={120}
            placeholder="Workout title"
            value={item.title}
            onChange={(e) => onChange(item.key, { title: e.target.value })}
            className={smallInput}
          />
        </label>
        <button
          type="button"
          onClick={() => onRemove(item.key)}
          aria-label="Remove workout"
          className="grid size-9 place-items-center rounded-lg text-lg text-muted hover:bg-red-50 hover:text-red-600"
        >
          ×
        </button>
      </div>
      <div className="mt-1.5 flex flex-wrap items-center gap-3">
        {showDay && maxDay && (
          <label className="flex items-center gap-2 text-xs font-semibold">
            Move to day
            <select
              value=""
              onChange={(e) => onChange(item.key, { day: Number(e.target.value) })}
              className="rounded-lg border border-line bg-white px-2 py-1"
            >
              <option value="" disabled>
                Day {item.day}
              </option>
              {Array.from({ length: maxDay }, (_, i) => (
                <option key={i + 1} value={i + 1}>
                  Day {i + 1}
                </option>
              ))}
            </select>
          </label>
        )}
        {!item.showNotes && (
          <button
            type="button"
            onClick={() => onChange(item.key, { showNotes: true })}
            className="text-xs font-semibold text-muted hover:text-ink"
          >
            + Notes
          </button>
        )}
      </div>
      {item.showNotes && (
        <textarea
          rows={2}
          maxLength={5000}
          placeholder="Exercises, sets, reps…"
          value={item.description}
          onChange={(e) => onChange(item.key, { description: e.target.value })}
          className={`${smallInput} mt-1.5 resize-y`}
        />
      )}
    </div>
  );
}
