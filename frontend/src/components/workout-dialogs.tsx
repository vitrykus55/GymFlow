"use client";

import { useState, type FormEvent } from "react";

import Link from "next/link";

import { RepeatIcon, UsersIcon } from "@/components/icons";
import { Field, inputClass, Modal, primaryButton, secondaryButton } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { toOffsetISO, type CalendarEvent, type WorkoutInput } from "@/lib/calendar";
import { formatTime, toDateInput } from "@/lib/date";
import type { EventSource } from "@/lib/program-sources";

export type WorkoutDraft = {
  id?: number; // set when editing
  /** Editing one repeat of a program workout: only this occurrence changes. */
  occurrence?: boolean;
  title: string;
  description: string;
  start: Date;
  end: Date;
};

function toTimeInput(d: Date): string {
  return formatTime(d.getHours(), d.getMinutes());
}

function combine(date: string, time: string): Date | null {
  const [y, m, d] = date.split("-").map(Number);
  const [h, min] = time.split(":").map(Number);
  if (!y || !m || !d || Number.isNaN(h) || Number.isNaN(min)) return null;
  return new Date(y, m - 1, d, h, min, 0, 0);
}

function plusMinutes(time: string, minutes: number): string {
  const [h, m] = time.split(":").map(Number);
  const total = Math.min(23 * 60 + 59, h * 60 + m + minutes);
  return formatTime(Math.floor(total / 60), total % 60);
}

type FieldName = "title" | "description" | "time";

/** Create or edit a planned workout. Mount it with a `key` so each draft starts fresh. */
export function WorkoutFormDialog({
  draft,
  onClose,
  onSubmit,
}: {
  draft: WorkoutDraft;
  onClose: () => void;
  onSubmit: (input: WorkoutInput) => Promise<void>;
}) {
  const [title, setTitle] = useState(draft.title);
  const [description, setDescription] = useState(draft.description);
  const [date, setDate] = useState(toDateInput(draft.start));
  const [startTime, setStartTime] = useState(toTimeInput(draft.start));
  const [endTime, setEndTime] = useState(toTimeInput(draft.end));
  const [errors, setErrors] = useState<Partial<Record<FieldName, string>>>({});
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);
  const editing = draft.id !== undefined;

  function changeStart(value: string) {
    setStartTime(value);
    // Keep the end after the start so the form stays valid while typing.
    if (value && endTime <= value) setEndTime(plusMinutes(value, 60));
    setErrors((e) => ({ ...e, time: undefined }));
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const start = combine(date, startTime);
    const end = combine(date, endTime);
    if (!title.trim()) {
      setErrors({ title: "Give your workout a title." });
      return;
    }
    if (!start || !end) {
      setErrors({ time: "Pick a date, start and end time." });
      return;
    }
    if (end <= start) {
      setErrors({ time: "The end time must be after the start." });
      return;
    }
    setSaving(true);
    setErrors({});
    setFormError("");
    try {
      await onSubmit({
        title: title.trim(),
        description: description.trim() ? description : null,
        starts_at: toOffsetISO(start),
        ends_at: toOffsetISO(end),
      });
      onClose();
    } catch (err) {
      if (err instanceof ApiError && Object.keys(err.fieldErrors).length > 0) {
        const f = err.fieldErrors;
        setErrors({
          title: f.title,
          description: f.description,
          time: f.starts_at ?? f.ends_at,
        });
        if (!f.title && !f.description && !f.starts_at && !f.ends_at) setFormError(err.message);
      } else {
        setFormError(err instanceof Error ? err.message : "Could not save the workout.");
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      open
      onClose={onClose}
      title={draft.occurrence ? "Edit this workout" : editing ? "Edit workout" : "New workout"}
    >
      {draft.occurrence && (
        <p className="mt-1 text-sm text-muted">
          Only this repeat changes. To change every repeat, edit the schedule in Programs.
        </p>
      )}
      <form className="mt-5 space-y-4" onSubmit={submit}>
        <Field
          label="Title"
          placeholder="e.g. Leg day"
          maxLength={120}
          autoFocus
          value={title}
          onChange={(e) => {
            setTitle(e.target.value);
            setErrors((x) => ({ ...x, title: undefined }));
          }}
          error={errors.title}
        />
        <Field
          label="Date"
          type="date"
          required
          value={date}
          onChange={(e) => {
            setDate(e.target.value);
            setErrors((x) => ({ ...x, time: undefined }));
          }}
        />
        <div className="grid grid-cols-2 gap-3">
          <Field
            label="Start"
            type="time"
            required
            step={300}
            value={startTime}
            onChange={(e) => changeStart(e.target.value)}
          />
          <Field
            label="End"
            type="time"
            required
            step={300}
            value={endTime}
            onChange={(e) => {
              setEndTime(e.target.value);
              setErrors((x) => ({ ...x, time: undefined }));
            }}
          />
        </div>
        {errors.time && <p className="-mt-2 text-xs font-medium text-red-600">{errors.time}</p>}
        <div>
          <label htmlFor="workout-notes" className="block text-sm font-semibold">
            Notes <span className="font-normal text-muted">(optional)</span>
          </label>
          <textarea
            id="workout-notes"
            rows={6}
            maxLength={5000}
            placeholder={"Exercises, sets, anything to remember…\nSquat 3 × 10\nPull-ups 3 × 8"}
            value={description}
            onChange={(e) => {
              setDescription(e.target.value);
              setErrors((x) => ({ ...x, description: undefined }));
            }}
            className={`${inputClass} resize-y ${errors.description ? "border-red-400" : "border-line"}`}
          />
          {errors.description && (
            <p className="mt-1.5 text-xs font-medium text-red-600">{errors.description}</p>
          )}
        </div>

        {formError && (
          <p className="rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700" role="alert">
            {formError}
          </p>
        )}

        <div className="flex justify-end gap-3 pt-2">
          <button type="button" onClick={onClose} disabled={saving} className={secondaryButton}>
            Cancel
          </button>
          <button type="submit" disabled={saving} className={primaryButton}>
            {saving ? "Saving…" : editing ? "Save changes" : "Add to calendar"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

/** Read-only view of a workout ("page" with its notes), with edit and delete actions. */
export function WorkoutDetailsDialog({
  event,
  source = { kind: "manual" },
  onClose,
  onEdit,
  onDelete,
}: {
  event: CalendarEvent;
  source?: EventSource;
  onClose: () => void;
  onEdit: () => void;
  onDelete: () => Promise<void>;
}) {
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");
  const start = new Date(event.starts_at);
  const end = new Date(event.ends_at);
  const sameDay = start.toDateString() === end.toDateString();
  const when = sameDay
    ? `${start.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" })} · ${toTimeInput(start)}–${toTimeInput(end)}`
    : `${start.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })} – ${end.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}`;

  const fromProgram = source.kind !== "manual";
  const changed = event.program?.overrides;
  const changedParts = changed
    ? [changed.time && "time", changed.title && "title", changed.description && "notes"].filter(Boolean)
    : [];

  async function remove() {
    if (!confirming) {
      setConfirming(true);
      return;
    }
    setDeleting(true);
    setError("");
    try {
      await onDelete();
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Could not ${fromProgram ? "skip" : "delete"} the workout.`);
      setDeleting(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={event.title} size={fromProgram ? "wide" : "md"}>
      <p className="mt-1 text-sm text-muted">{when}</p>
      {source.kind !== "manual" && (
        <div className="mt-4 flex items-start gap-3 rounded-2xl bg-ink px-4 py-3 text-sm text-white">
          {source.kind === "group" ? (
            <UsersIcon width={18} height={18} className="mt-0.5 shrink-0 text-lime" />
          ) : (
            <RepeatIcon width={18} height={18} className="mt-0.5 shrink-0 text-lime" />
          )}
          <div className="min-w-0">
            <p className="font-semibold">
              {source.kind === "group" ? (
                <>
                  Group program ·{" "}
                  <Link href={`/dashboard/groups/${source.groupCode}`} className="underline">
                    {source.groupName ?? "Group"}
                  </Link>
                </>
              ) : (
                "Personal program"
              )}
            </p>
            <p className="text-white/70">
              {source.programName ?? "Repeating schedule"} ·{" "}
              <Link
                href={`/dashboard/programs?tab=schedules&open=${source.assignmentId}`}
                className="font-semibold text-lime underline"
              >
                Open schedule
              </Link>
            </p>
            {changedParts.length > 0 && (
              <p className="mt-1 text-xs text-white/60">Changed for this repeat: {changedParts.join(", ")}</p>
            )}
          </div>
        </div>
      )}
      <div className="mt-5 max-h-[50vh] overflow-y-auto rounded-2xl bg-canvas p-4 text-sm leading-relaxed whitespace-pre-wrap">
        {event.description || <span className="text-muted">No notes yet.</span>}
      </div>
      {error && (
        <p className="mt-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700" role="alert">
          {error}
        </p>
      )}
      <div className="mt-6 flex flex-wrap items-center justify-end gap-3">
        {event.can_delete && (
          <button
            type="button"
            onClick={() => void remove()}
            disabled={deleting}
            className={`mr-auto rounded-full px-4 py-3 text-sm font-bold transition ${
              confirming ? "bg-red-600 text-white hover:bg-red-700" : "text-red-600 hover:bg-red-50"
            }`}
          >
            {fromProgram
              ? deleting
                ? "Skipping…"
                : confirming
                  ? "Skip this one?"
                  : "Skip this occurrence"
              : deleting
                ? "Deleting…"
                : confirming
                  ? "Delete for good?"
                  : "Delete"}
          </button>
        )}
        <button type="button" onClick={onClose} className={secondaryButton}>
          Close
        </button>
        {fromProgram && !event.can_edit && !event.can_delete && (
          <p className="mr-auto text-xs text-muted">
            {source.kind === "group" ? "Managed by the group's coaches." : "This schedule is paused or ended."}
          </p>
        )}
        {event.can_edit && (
          <button type="button" onClick={onEdit} className={primaryButton}>
            {fromProgram ? "Edit this workout" : "Edit"}
          </button>
        )}
      </div>
    </Modal>
  );
}
