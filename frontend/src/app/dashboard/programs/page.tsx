"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { ClipboardIcon, PlusIcon, RepeatIcon } from "@/components/icons";
import { ActivateDialog } from "@/components/programs/activate-dialog";
import { ProgramEditorDialog } from "@/components/programs/program-editor";
import { SchedulePreview } from "@/components/programs/schedule-preview";
import {
  Banner,
  ConfirmDialog,
  EmptyState,
  ErrorText,
  Modal,
  Pill,
  primaryButton,
  secondaryButton,
  Skeleton,
  Tabs,
} from "@/components/ui";
import { ApiError, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDate } from "@/lib/date";
import { listMyGroups, type GroupDetail } from "@/lib/groups";
import {
  archiveTemplate,
  assignmentCommand,
  createTemplate,
  listAssignments,
  listTemplates,
  previewAssignment,
  shiftAssignment,
  STATUS_LABEL,
  updateAssignment,
  updateTemplate,
  type Assignment,
  type AssignmentPreview,
  type AssignmentStatus,
  type ProgramPattern,
  type ProgramTemplate,
} from "@/lib/programs";

type Tab = "templates" | "schedules";
type Filter = "all" | AssignmentStatus;

type Dialog =
  | { kind: "new-template" }
  | { kind: "edit-template"; template: ProgramTemplate }
  | { kind: "archive-template"; template: ProgramTemplate }
  | { kind: "activate"; template: ProgramTemplate }
  | { kind: "edit-schedule"; assignment: Assignment }
  | { kind: "shift"; assignment: Assignment }
  | { kind: "end"; assignment: Assignment };

const isVersionConflict = (err: unknown) =>
  err instanceof ApiError && err.status === 409 && /version/i.test(err.message);

/** Reads the day from a YYYY-MM-DD date without shifting it across time zones. */
const formatDay = (date: string) => formatDate(`${date}T12:00:00`);

export default function ProgramsPage() {
  return (
    <Suspense>
      <Programs />
    </Suspense>
  );
}

function Programs() {
  const router = useRouter();
  const params = useSearchParams();
  const { authFetch, isDemo } = useAuth();

  const forGroup = params.get("group") ?? undefined;
  const openId = Number(params.get("open")) || null;
  const [tab, setTab] = useState<Tab>(
    params.get("tab") === "schedules" || openId ? "schedules" : "templates",
  );
  const [filter, setFilter] = useState<Filter>("all");

  const [templates, setTemplates] = useState<ProgramTemplate[] | null>(null);
  const [assignments, setAssignments] = useState<Assignment[] | null>(null);
  const [groups, setGroups] = useState<GroupDetail[]>([]);
  const [loadError, setLoadError] = useState("");
  const [notice, setNotice] = useState("");
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    if (isDemo) return;
    let cancelled = false;
    Promise.all([
      listTemplates(authFetch),
      listAssignments(authFetch),
      listMyGroups(authFetch).catch(() => [] as GroupDetail[]),
    ])
      .then(([t, a, g]) => {
        if (cancelled) return;
        setTemplates(t);
        setAssignments(a);
        setGroups(g);
        setLoadError("");
      })
      .catch((err: unknown) => {
        if (!cancelled) setLoadError(errorMessage(err, "Could not load your programs."));
      });
    return () => {
      cancelled = true;
    };
  }, [authFetch, isDemo, version]);

  // Groups the user may start programs for: open groups they own or manage with coach access.
  const schedulable = groups.filter((g) => g.role !== "member" && !g.archived_at && g.permissions.can_edit);
  const targetGroup = forGroup ? groups.find((g) => g.public_code === forGroup) : undefined;

  const [dialog, setDialog] = useState<Dialog | null>(null);
  const close = useCallback(() => setDialog(null), []);

  function conflictOr(err: unknown): never {
    if (isVersionConflict(err)) {
      reload();
      throw new Error("This changed somewhere else and has been reloaded. Please try again.");
    }
    throw err;
  }

  async function saveTemplate(pattern: ProgramPattern, template?: ProgramTemplate) {
    try {
      if (template) await updateTemplate(authFetch, template.public_code, pattern, template.version);
      else await createTemplate(authFetch, pattern);
    } catch (err) {
      conflictOr(err);
    }
    setDialog(null);
    setNotice(template ? "Template saved. Running schedules keep their own copy." : "Template created.");
    reload();
  }

  async function saveSchedule(pattern: ProgramPattern, a: Assignment) {
    try {
      await updateAssignment(authFetch, a.id, pattern, a.version);
    } catch (err) {
      conflictOr(err);
    }
    setDialog(null);
    setNotice("Schedule updated. Upcoming workouts follow the new pattern.");
    reload();
  }

  const [busyId, setBusyId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<{ id: number; message: string } | null>(null);

  async function command(a: Assignment, cmd: "pause" | "resume" | "end") {
    setBusyId(a.id);
    setActionError(null);
    try {
      await assignmentCommand(authFetch, a.id, cmd, a.version);
      setDialog(null);
      reload();
    } catch (err) {
      if (isVersionConflict(err)) reload();
      const message = isVersionConflict(err)
        ? "This schedule changed somewhere else. Reloaded — try again."
        : errorMessage(err);
      if (cmd === "end") throw new Error(message);
      setActionError({ id: a.id, message });
    } finally {
      setBusyId(null);
    }
  }

  const visible = assignments?.filter((a) => filter === "all" || a.status === filter) ?? null;
  const activeTemplates = templates?.filter((t) => !t.archived_at) ?? [];
  const archivedTemplates = templates?.filter((t) => t.archived_at) ?? [];
  const counts = {
    all: assignments?.length ?? 0,
    active: assignments?.filter((a) => a.status === "active").length ?? 0,
    paused: assignments?.filter((a) => a.status === "paused").length ?? 0,
    ended: assignments?.filter((a) => a.status === "ended").length ?? 0,
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-4xl font-extrabold tracking-tight sm:text-5xl">Programs</h1>
          <p className="mt-2 text-lg text-muted">
            Build a repeating cycle once, then run it for yourself or a group.
          </p>
        </div>
        {!isDemo && (
          <button type="button" onClick={() => setDialog({ kind: "new-template" })} className={primaryButton}>
            <PlusIcon width={18} height={18} /> New template
          </button>
        )}
      </div>

      {isDemo ? (
        <Banner>
          Programs work with a real account.{" "}
          <Link href="/register" className="font-bold underline">
            Create one
          </Link>{" "}
          or log in to build your training cycle.
        </Banner>
      ) : (
        <>
          {forGroup && (
            <Banner>
              Pick a template and press <b>Start</b> to run it for{" "}
              <b>{targetGroup?.name ?? "the group"}</b>.{" "}
              <button type="button" onClick={() => router.replace("/dashboard/programs")} className="font-bold underline">
                Cancel
              </button>
            </Banner>
          )}
          {notice && (
            <p className="rounded-2xl bg-lime/40 px-4 py-3 text-sm" role="status">
              {notice}
            </p>
          )}
          {loadError && <ErrorText>{loadError}</ErrorText>}

          <Tabs<Tab>
            value={tab}
            onChange={setTab}
            options={[
              { value: "templates", label: `My templates${templates ? ` · ${activeTemplates.length}` : ""}` },
              { value: "schedules", label: `My schedules${assignments ? ` · ${counts.active + counts.paused}` : ""}` },
            ]}
          />

          {tab === "templates" ? (
            templates === null ? (
              <div className="grid gap-4 md:grid-cols-2">
                <Skeleton className="h-44" />
                <Skeleton className="h-44" />
              </div>
            ) : activeTemplates.length === 0 && archivedTemplates.length === 0 ? (
              <EmptyState title="No templates yet">
                A template is a cycle of workouts, like a weekly split.{" "}
                <button type="button" onClick={() => setDialog({ kind: "new-template" })} className="font-bold text-ink underline">
                  Build your first one
                </button>
              </EmptyState>
            ) : (
              <div className="space-y-6">
                <div className="grid gap-4 md:grid-cols-2">
                  {activeTemplates.map((t) => (
                    <TemplateCard
                      key={t.public_code}
                      template={t}
                      highlightStart={!!forGroup}
                      onStart={() => setDialog({ kind: "activate", template: t })}
                      onEdit={() => setDialog({ kind: "edit-template", template: t })}
                      onArchive={() => setDialog({ kind: "archive-template", template: t })}
                    />
                  ))}
                </div>
                {archivedTemplates.length > 0 && (
                  <details className="rounded-3xl bg-surface p-5">
                    <summary className="cursor-pointer font-bold">Archived templates ({archivedTemplates.length})</summary>
                    <ul className="mt-3 divide-y divide-line">
                      {archivedTemplates.map((t) => (
                        <li key={t.public_code} className="flex items-center justify-between gap-3 py-2.5 text-sm">
                          <span className="min-w-0 truncate font-semibold">{t.name}</span>
                          <span className="shrink-0 text-muted">Archived {formatDate(t.archived_at ?? t.updated_at)}</span>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </div>
            )
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap gap-2">
                {(["all", "active", "paused", "ended"] as const).map((f) => (
                  <button
                    key={f}
                    type="button"
                    onClick={() => setFilter(f)}
                    className={`rounded-full px-3.5 py-1.5 text-sm font-semibold ${
                      filter === f ? "bg-ink text-white" : "bg-surface text-ink/70 hover:text-ink"
                    }`}
                  >
                    {f === "all" ? "All" : STATUS_LABEL[f]} <span className="opacity-60">{counts[f]}</span>
                  </button>
                ))}
              </div>
              {visible === null ? (
                <Skeleton className="h-40" />
              ) : visible.length === 0 ? (
                <EmptyState title={filter === "all" ? "No schedules yet" : `No ${STATUS_LABEL[filter as AssignmentStatus].toLowerCase()} schedules`}>
                  {filter === "all" && "Start a template to put its workouts in your calendar. Group programs from your coaches show up here too."}
                </EmptyState>
              ) : (
                visible.map((a) => (
                  <ScheduleCard
                    key={a.id}
                    assignment={a}
                    initiallyOpen={a.id === openId}
                    busy={busyId === a.id}
                    error={actionError?.id === a.id ? actionError.message : ""}
                    onEdit={() => setDialog({ kind: "edit-schedule", assignment: a })}
                    onShift={() => setDialog({ kind: "shift", assignment: a })}
                    onPause={() => void command(a, "pause").catch(() => undefined)}
                    onResume={() => void command(a, "resume").catch(() => undefined)}
                    onEnd={() => setDialog({ kind: "end", assignment: a })}
                  />
                ))
              )}
            </div>
          )}
        </>
      )}

      {dialog?.kind === "new-template" && (
        <ProgramEditorDialog title="New template" saveLabel="Create template" onSave={(p) => saveTemplate(p)} onClose={close} />
      )}
      {dialog?.kind === "edit-template" && (
        <ProgramEditorDialog
          title="Edit template"
          saveLabel="Save template"
          note="Running schedules keep their own copy. Edit a schedule to change it."
          initial={dialog.template}
          onSave={(p) => saveTemplate(p, dialog.template)}
          onClose={close}
        />
      )}
      {dialog?.kind === "archive-template" && (
        <ConfirmDialog
          title={`Archive “${dialog.template.name}”?`}
          confirmLabel="Archive"
          danger
          onClose={close}
          onConfirm={async () => {
            try {
              await archiveTemplate(authFetch, dialog.template.public_code, dialog.template.version);
            } catch (err) {
              conflictOr(err);
            }
            setDialog(null);
            reload();
          }}
        >
          It can&apos;t be started or edited anymore. Schedules already running from it keep going.
        </ConfirmDialog>
      )}
      {dialog?.kind === "activate" && (
        <ActivateDialog
          template={dialog.template}
          groups={schedulable}
          initialGroup={forGroup}
          onClose={close}
          onActivated={(a) => {
            setDialog(null);
            setNotice(
              a.target.kind === "group"
                ? `Started for ${a.target.group_name}. Every member sees it in their calendar.`
                : "Program started. Its workouts are in your calendar.",
            );
            setTab("schedules");
            setFilter("all");
            if (forGroup) router.replace("/dashboard/programs?tab=schedules");
            reload();
          }}
        />
      )}
      {dialog?.kind === "edit-schedule" && (
        <ProgramEditorDialog
          title="Edit schedule"
          saveLabel="Save schedule"
          note={
            dialog.assignment.target.kind === "group"
              ? `Changes apply to everyone in ${dialog.assignment.target.group_name}. Workouts already done stay as they were.`
              : "Upcoming workouts follow the new pattern. Workouts already done stay as they were."
          }
          initial={dialog.assignment}
          onSave={(p) => saveSchedule(p, dialog.assignment)}
          onClose={close}
        />
      )}
      {dialog?.kind === "shift" && (
        <ShiftDialog
          assignment={dialog.assignment}
          onClose={close}
          onShift={async (days) => {
            try {
              await shiftAssignment(authFetch, dialog.assignment.id, days, dialog.assignment.version);
            } catch (err) {
              conflictOr(err);
            }
            setDialog(null);
            setNotice(`Cycle shifted ${days > 0 ? "later" : "earlier"} by ${Math.abs(days)} day${Math.abs(days) === 1 ? "" : "s"}.`);
            reload();
          }}
        />
      )}
      {dialog?.kind === "end" && (
        <ConfirmDialog
          title={`End “${dialog.assignment.name}”?`}
          confirmLabel="End schedule"
          danger
          onClose={close}
          onConfirm={() => command(dialog.assignment, "end")}
        >
          Upcoming workouts are removed from the calendar
          {dialog.assignment.target.kind === "group" ? " for every member" : ""}. Past workouts stay. This
          can&apos;t be undone.
        </ConfirmDialog>
      )}
    </div>
  );
}

function TemplateCard({
  template,
  highlightStart,
  onStart,
  onEdit,
  onArchive,
}: {
  template: ProgramTemplate;
  highlightStart: boolean;
  onStart: () => void;
  onEdit: () => void;
  onArchive: () => void;
}) {
  const days = new Set(template.items.map((i) => i.day));
  return (
    <article className="flex min-w-0 flex-col rounded-3xl bg-surface p-5">
      <div className="flex items-start gap-3">
        <span className="grid size-11 shrink-0 place-items-center rounded-2xl bg-lime">
          <ClipboardIcon width={20} height={20} />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-lg font-bold">{template.name}</h3>
          <p className="text-sm text-muted">
            {template.cycle_days}-day cycle · {template.items.length} workout{template.items.length === 1 ? "" : "s"}
          </p>
        </div>
      </div>
      {template.description && <p className="mt-3 line-clamp-2 text-sm text-ink/80">{template.description}</p>}
      <CycleStrip cycleDays={template.cycle_days} days={days} />
      <div className="mt-auto flex flex-wrap gap-2 pt-4">
        <button type="button" onClick={onStart} className={`${primaryButton} px-5 py-2.5 ${highlightStart ? "ring-4 ring-lime" : ""}`}>
          Start
        </button>
        <button type="button" onClick={onEdit} className={`${secondaryButton} px-5 py-2.5`}>
          Edit
        </button>
        <button type="button" onClick={onArchive} className="ml-auto px-2 text-sm font-semibold text-muted hover:text-red-600">
          Archive
        </button>
      </div>
    </article>
  );
}

/** A tiny bar of cycle days: dark = training, light = rest. */
function CycleStrip({ cycleDays, days }: { cycleDays: number; days: Set<number> }) {
  if (cycleDays > 31) return null;
  return (
    <div className="mt-4 flex gap-1" aria-hidden>
      {Array.from({ length: cycleDays }, (_, i) => (
        <span key={i} className={`h-2 flex-1 rounded-full ${days.has(i + 1) ? "bg-ink" : "bg-line"}`} />
      ))}
    </div>
  );
}

function ScheduleCard({
  assignment: a,
  initiallyOpen,
  busy,
  error,
  onEdit,
  onShift,
  onPause,
  onResume,
  onEnd,
}: {
  assignment: Assignment;
  initiallyOpen: boolean;
  busy: boolean;
  error: string;
  onEdit: () => void;
  onShift: () => void;
  onPause: () => void;
  onResume: () => void;
  onEnd: () => void;
}) {
  const { authFetch } = useAuth();
  const [open, setOpen] = useState(initiallyOpen);
  const [preview, setPreview] = useState<{ version: number; data: AssignmentPreview | null; error: string } | null>(null);
  const manage = a.permissions.can_manage && a.status !== "ended";

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    previewAssignment(authFetch, a.id, a.cycle_days <= 7 ? 2 : 1)
      .then((data) => {
        if (!cancelled) setPreview({ version: a.version, data, error: "" });
      })
      .catch((err: unknown) => {
        if (!cancelled) setPreview({ version: a.version, data: null, error: errorMessage(err) });
      });
    return () => {
      cancelled = true;
    };
  }, [authFetch, open, a.id, a.version, a.cycle_days]);

  const current = preview?.version === a.version ? preview : null;
  const statusTone = a.status === "active" ? "lime" : a.status === "paused" ? "amber" : "neutral";

  return (
    <article className={`rounded-3xl bg-surface p-5 ${a.status === "ended" ? "opacity-75" : ""}`}>
      <div className="flex flex-wrap items-start gap-3">
        <span className="grid size-11 shrink-0 place-items-center rounded-2xl bg-ink text-lime">
          <RepeatIcon width={20} height={20} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-bold break-words">{a.name}</h3>
            <Pill tone={statusTone}>{STATUS_LABEL[a.status]}</Pill>
            {a.target.kind === "group" ? (
              <Link href={`/dashboard/groups/${a.target.group_code}`} className="hover:underline">
                <Pill tone="dark">{a.target.group_name}</Pill>
              </Link>
            ) : (
              <Pill>Personal</Pill>
            )}
          </div>
          <p className="mt-0.5 text-sm text-muted">
            Day 1: {formatDay(a.anchor_date)} · {a.cycle_days}-day cycle · {a.items.length} workout
            {a.items.length === 1 ? "" : "s"} · {a.time_zone}
          </p>
          {a.status === "paused" && a.paused_at && (
            <p className="text-sm text-amber-800">Paused {formatDate(a.paused_at)} — upcoming workouts are hidden.</p>
          )}
          {a.status === "ended" && a.ended_at && <p className="text-sm text-muted">Ended {formatDate(a.ended_at)}</p>}
        </div>
      </div>

      {error && (
        <div className="mt-3">
          <ErrorText>{error}</ErrorText>
        </div>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-2">
        {a.status !== "ended" && (
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            className={`${secondaryButton} px-4 py-2`}
          >
            {open ? "Hide upcoming" : "Upcoming"}
          </button>
        )}
        {manage && (
          <>
            <button type="button" onClick={onEdit} disabled={busy} className={`${secondaryButton} px-4 py-2`}>
              Edit
            </button>
            {a.status === "active" && (
              <button type="button" onClick={onShift} disabled={busy} className={`${secondaryButton} px-4 py-2`}>
                Shift cycle
              </button>
            )}
            {a.status === "active" ? (
              <button type="button" onClick={onPause} disabled={busy} className={`${secondaryButton} px-4 py-2`}>
                Pause
              </button>
            ) : (
              <button type="button" onClick={onResume} disabled={busy} className={`${primaryButton} px-4 py-2`}>
                Resume
              </button>
            )}
            <button type="button" onClick={onEnd} disabled={busy} className="ml-auto px-2 text-sm font-semibold text-muted hover:text-red-600">
              End
            </button>
          </>
        )}
        {!a.permissions.can_manage && a.target.kind === "group" && a.status !== "ended" && (
          <span className="text-xs text-muted">Managed by the group&apos;s coaches</span>
        )}
      </div>

      {open && a.status !== "ended" && (
        <div className="mt-4 border-t border-line pt-4">
          {!current ? (
            <Skeleton className="h-24" />
          ) : current.error ? (
            <ErrorText>{current.error}</ErrorText>
          ) : current.data ? (
            <SchedulePreview slots={current.data.slots} timeZone={a.time_zone} />
          ) : null}
        </div>
      )}
    </article>
  );
}

function ShiftDialog({
  assignment,
  onShift,
  onClose,
}: {
  assignment: Assignment;
  onShift: (days: number) => Promise<void>;
  onClose: () => void;
}) {
  const [days, setDays] = useState(1);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit() {
    if (!Number.isInteger(days) || days === 0 || Math.abs(days) > 366) {
      return setError("Shift by 1–366 days, earlier or later.");
    }
    setBusy(true);
    setError("");
    try {
      await onShift(days);
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  const step = (delta: number) =>
    setDays((d) => {
      const next = d + delta;
      return next === 0 ? next + delta : Math.max(-366, Math.min(366, next));
    });

  return (
    <Modal open onClose={onClose} title="Shift cycle">
      <p className="mt-1 text-sm text-muted">
        Moves every upcoming workout of “{assignment.name}”. Done and in-progress workouts stay put, and
        skipped ones stay skipped.
      </p>
      <div className="mt-6 flex items-center justify-center gap-4">
        <button type="button" onClick={() => step(-1)} aria-label="One day earlier" className="grid size-12 place-items-center rounded-full bg-canvas text-2xl font-bold hover:bg-line">
          −
        </button>
        <div className="w-36 text-center">
          <p className="text-4xl font-extrabold tabular-nums">
            {days > 0 ? "+" : ""}
            {days}
          </p>
          <p className="text-sm text-muted">
            day{Math.abs(days) === 1 ? "" : "s"} {days > 0 ? "later" : "earlier"}
          </p>
        </div>
        <button type="button" onClick={() => step(1)} aria-label="One day later" className="grid size-12 place-items-center rounded-full bg-canvas text-2xl font-bold hover:bg-line">
          +
        </button>
      </div>
      {error && (
        <div className="mt-4">
          <ErrorText>{error}</ErrorText>
        </div>
      )}
      <div className="mt-6 flex justify-end gap-3">
        <button type="button" onClick={onClose} className={secondaryButton}>
          Cancel
        </button>
        <button type="button" disabled={busy} onClick={() => void submit()} className={primaryButton}>
          {busy ? "Shifting…" : "Shift"}
        </button>
      </div>
    </Modal>
  );
}
