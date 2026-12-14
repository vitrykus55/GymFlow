"use client";

import { useEffect, useState, type FormEvent } from "react";

import { SchedulePreview } from "@/components/programs/schedule-preview";
import { ErrorText, inputClass, Modal, primaryButton, secondaryButton, Skeleton } from "@/components/ui";
import { errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { now, toDateInput } from "@/lib/date";
import type { GroupDetail } from "@/lib/groups";
import {
  activateProgram,
  browserTimeZone,
  previewTemplate,
  type Assignment,
  type ProgramPreview,
  type ProgramTemplate,
} from "@/lib/programs";

type PreviewState = { key: string; data: ProgramPreview | null; error: string };

function timeZones(): string[] {
  try {
    return Intl.supportedValuesOf("timeZone");
  } catch {
    return [];
  }
}

/** Pick start date, time zone and who it's for, preview the dates, then start the program. */
export function ActivateDialog({
  template,
  groups,
  initialGroup,
  onClose,
  onActivated,
}: {
  template: ProgramTemplate;
  groups: GroupDetail[]; // groups the user can schedule for
  initialGroup?: string;
  onClose: () => void;
  onActivated: (assignment: Assignment) => void;
}) {
  const { authFetch } = useAuth();
  const [target, setTarget] = useState(
    initialGroup && groups.some((g) => g.public_code === initialGroup) ? initialGroup : "me",
  );
  const [anchor, setAnchor] = useState(() => toDateInput(now()));
  const [tz, setTz] = useState(browserTimeZone);
  const [zones] = useState(timeZones);
  const [preview, setPreview] = useState<PreviewState | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const key = `${template.public_code}|${anchor}|${tz}`;
  const valid = /^\d{4}-\d{2}-\d{2}$/.test(anchor) && tz.trim().length > 0;

  useEffect(() => {
    if (!valid) return;
    let cancelled = false;
    const cycles = template.cycle_days <= 7 ? 2 : 1;
    const timer = window.setTimeout(() => {
      previewTemplate(authFetch, template.public_code, anchor, tz.trim(), cycles)
        .then((data) => {
          if (!cancelled) setPreview({ key, data, error: "" });
        })
        .catch((err: unknown) => {
          if (!cancelled) setPreview({ key, data: null, error: errorMessage(err, "Could not preview.") });
        });
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [authFetch, template.public_code, template.cycle_days, anchor, tz, key, valid]);

  const current = preview?.key === key ? preview : null;

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!valid) return setError("Pick a start date and time zone.");
    setSaving(true);
    setError("");
    try {
      const assignment = await activateProgram(authFetch, {
        program_code: template.public_code,
        anchor_date: anchor,
        time_zone: tz.trim(),
        ...(target !== "me" ? { group_code: target } : {}),
      });
      onActivated(assignment);
    } catch (err) {
      setError(errorMessage(err));
      setSaving(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={`Start “${template.name}”`} size="lg">
      <p className="mt-1 text-sm text-muted">
        Workouts are added to the calendar automatically, cycle after cycle. You can pause, shift or
        end the schedule later.
      </p>
      <form onSubmit={submit} className="mt-5 grid gap-6 md:grid-cols-[260px_minmax(0,1fr)]">
        <div className="space-y-4">
          <fieldset>
            <legend className="text-sm font-semibold">For</legend>
            <div className="mt-1.5 space-y-2">
              <TargetOption checked={target === "me"} onSelect={() => setTarget("me")} title="Just me" text="Your personal calendar" />
              {groups.map((g) => (
                <TargetOption
                  key={g.public_code}
                  checked={target === g.public_code}
                  onSelect={() => setTarget(g.public_code)}
                  title={g.name}
                  text="Every member of the group"
                />
              ))}
            </div>
          </fieldset>
          <div>
            <label htmlFor="anchor-date" className="block text-sm font-semibold">
              Start date (day 1)
            </label>
            <input
              id="anchor-date"
              type="date"
              required
              value={anchor}
              onChange={(e) => setAnchor(e.target.value)}
              className={`${inputClass} border-line`}
            />
          </div>
          <div>
            <label htmlFor="time-zone" className="block text-sm font-semibold">
              Time zone
            </label>
            <input
              id="time-zone"
              list="time-zones"
              required
              value={tz}
              onChange={(e) => setTz(e.target.value)}
              className={`${inputClass} border-line`}
            />
            <datalist id="time-zones">
              {zones.map((z) => (
                <option key={z} value={z} />
              ))}
            </datalist>
            <p className="mt-1.5 text-xs text-muted">Workout times follow this zone, including DST.</p>
          </div>
        </div>

        <div className="min-w-0">
          <p className="text-sm font-semibold">Upcoming workouts</p>
          <div className="mt-2 max-h-80 overflow-y-auto">
            {!valid ? (
              <p className="text-sm text-muted">Pick a date and time zone to preview.</p>
            ) : !current ? (
              <div className="space-y-2">
                <Skeleton className="h-8" />
                <Skeleton className="h-8" />
                <Skeleton className="h-8" />
              </div>
            ) : current.error ? (
              <ErrorText>{current.error}</ErrorText>
            ) : current.data ? (
              <SchedulePreview slots={current.data.slots} timeZone={tz.trim()} />
            ) : null}
          </div>
        </div>

        <div className="space-y-3 md:col-span-2">
          <ErrorText>{error}</ErrorText>
          <div className="flex justify-end gap-3">
            <button type="button" onClick={onClose} className={secondaryButton}>
              Cancel
            </button>
            <button type="submit" disabled={saving || !valid} className={primaryButton}>
              {saving ? "Starting…" : "Start program"}
            </button>
          </div>
        </div>
      </form>
    </Modal>
  );
}

function TargetOption({
  checked,
  onSelect,
  title,
  text,
}: {
  checked: boolean;
  onSelect: () => void;
  title: string;
  text: string;
}) {
  return (
    <label
      className={`flex cursor-pointer items-center gap-3 rounded-2xl px-3 py-2.5 ring-1 transition ${
        checked ? "bg-lime/40 ring-ink" : "ring-line hover:ring-ink/40"
      }`}
    >
      <input type="radio" name="target" checked={checked} onChange={onSelect} className="accent-ink" />
      <span className="min-w-0">
        <span className="block truncate text-sm font-bold">{title}</span>
        <span className="block text-xs text-muted">{text}</span>
      </span>
    </label>
  );
}
