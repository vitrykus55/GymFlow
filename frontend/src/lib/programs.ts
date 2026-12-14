// Workout programs API (see backend/README.md → "Workout programs").

import type { AuthFetch, Page } from "@/lib/groups";

export type CycleItem = {
  item_key?: string; // UUID; omitted for new items
  day: number; // 1-based cycle day
  local_start: string; // "HH:MM" (responses use "HH:MM:SS")
  duration_minutes: number;
  title: string;
  description: string | null;
};

export type ProgramPattern = {
  name: string;
  description: string | null;
  cycle_days: number;
  items: CycleItem[];
};

export type ProgramTemplate = ProgramPattern & {
  public_code: string; // prg_…
  version: number;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
};

export type AssignmentStatus = "active" | "paused" | "ended";

export type AssignmentTarget =
  | { kind: "personal"; user_id: number }
  | { kind: "group"; group_code: string; group_name: string };

export type Assignment = ProgramPattern & {
  id: number;
  assigned_by_user_id: number;
  source_version: number;
  anchor_date: string; // YYYY-MM-DD
  time_zone: string;
  status: AssignmentStatus;
  version: number;
  activated_at: string;
  updated_at: string;
  paused_at: string | null;
  ended_at: string | null;
  target: AssignmentTarget;
  permissions: { can_manage: boolean };
};

export type PreviewSlot = {
  item_key: string;
  cycle_index: number;
  nominal_date: string;
  nominal_starts_at: string;
  nominal_ends_at: string;
  title: string;
  description: string | null;
};

export type SlotStatus = "projected" | "scheduled" | "hidden" | "skipped" | "retired";

export type AssignmentSlot = PreviewSlot & {
  schedule_epoch: number;
  status: SlotStatus;
  workout_id: number | null;
  effective_starts_at: string | null;
  effective_ends_at: string | null;
  overrides: { time: boolean; title: boolean; description: boolean };
};

export type ProgramPreview = {
  horizon_start: string;
  horizon_end_exclusive: string;
  slots: PreviewSlot[];
};

export type AssignmentPreview = {
  horizon_start: string;
  horizon_end_exclusive: string;
  preview_start: string;
  preview_end_exclusive: string;
  slots: AssignmentSlot[];
};

export const STATUS_LABEL: Record<AssignmentStatus, string> = {
  active: "Active",
  paused: "Paused",
  ended: "Ended",
};

export function browserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** Pattern body for create/edit requests ("HH:MM" times, trimmed text). */
export function toPatternBody(p: ProgramPattern): ProgramPattern {
  return {
    name: p.name.trim(),
    description: p.description?.trim() ? p.description : null,
    cycle_days: p.cycle_days,
    items: p.items.map((i) => ({
      ...(i.item_key ? { item_key: i.item_key } : {}),
      day: i.day,
      local_start: i.local_start.slice(0, 5),
      duration_minutes: i.duration_minutes,
      title: i.title.trim(),
      description: i.description?.trim() ? i.description : null,
    })),
  };
}

const enc = encodeURIComponent;

// ---------- Templates ----------

export async function listTemplates(api: AuthFetch): Promise<ProgramTemplate[]> {
  const all: ProgramTemplate[] = [];
  for (let offset = 0; offset < 1000; offset += 100) {
    const page = await api<Page<ProgramTemplate>>(
      `/api/v1/workout-programs?limit=100&offset=${offset}`,
    );
    all.push(...page.items);
    if (!page.has_more) break;
  }
  return all;
}

export const getTemplate = (api: AuthFetch, code: string) =>
  api<ProgramTemplate>(`/api/v1/workout-programs/${enc(code)}`);

export const createTemplate = (api: AuthFetch, pattern: ProgramPattern) =>
  api<ProgramTemplate>("/api/v1/workout-programs", {
    method: "POST",
    body: JSON.stringify(toPatternBody(pattern)),
  });

export const updateTemplate = (
  api: AuthFetch,
  code: string,
  pattern: ProgramPattern,
  expectedVersion: number,
) =>
  api<ProgramTemplate>(`/api/v1/workout-programs/${enc(code)}`, {
    method: "PUT",
    body: JSON.stringify({ ...toPatternBody(pattern), expected_version: expectedVersion }),
  });

export const archiveTemplate = (api: AuthFetch, code: string, expectedVersion: number) =>
  api<ProgramTemplate>(`/api/v1/workout-programs/${enc(code)}/archive`, {
    method: "POST",
    body: JSON.stringify({ expected_version: expectedVersion }),
  });

export const previewTemplate = (
  api: AuthFetch,
  code: string,
  anchorDate: string,
  timeZone: string,
  cycles = 2,
) =>
  api<ProgramPreview>(`/api/v1/workout-programs/${enc(code)}/preview`, {
    method: "POST",
    body: JSON.stringify({ anchor_date: anchorDate, time_zone: timeZone, cycles }),
  });

// ---------- Assignments ----------

export async function listAssignments(api: AuthFetch, groupCode?: string): Promise<Assignment[]> {
  const base = groupCode
    ? `/api/v1/groups/${enc(groupCode)}/program-assignments`
    : "/api/v1/program-assignments";
  const all: Assignment[] = [];
  for (let offset = 0; offset < 1000; offset += 100) {
    const page = await api<Page<Assignment>>(`${base}?limit=100&offset=${offset}`);
    all.push(...page.items);
    if (!page.has_more) break;
  }
  return all;
}

export const getAssignment = (api: AuthFetch, id: number) =>
  api<Assignment>(`/api/v1/program-assignments/${id}`);

export const activateProgram = (
  api: AuthFetch,
  body: { program_code: string; anchor_date: string; time_zone: string; group_code?: string },
) => api<Assignment>("/api/v1/program-assignments", { method: "POST", body: JSON.stringify(body) });

export const previewAssignment = (api: AuthFetch, id: number, cycles = 2) =>
  api<AssignmentPreview>(`/api/v1/program-assignments/${id}/preview?cycles=${cycles}`);

export const updateAssignment = (
  api: AuthFetch,
  id: number,
  pattern: ProgramPattern,
  expectedVersion: number,
) =>
  api<Assignment>(`/api/v1/program-assignments/${id}`, {
    method: "PUT",
    body: JSON.stringify({ ...toPatternBody(pattern), expected_version: expectedVersion }),
  });

type Command = "pause" | "resume" | "end";

export const assignmentCommand = (
  api: AuthFetch,
  id: number,
  command: Command,
  expectedVersion: number,
) =>
  api<Assignment>(`/api/v1/program-assignments/${id}/${command}`, {
    method: "POST",
    body: JSON.stringify({ expected_version: expectedVersion }),
  });

export const shiftAssignment = (api: AuthFetch, id: number, days: number, expectedVersion: number) =>
  api<Assignment>(`/api/v1/program-assignments/${id}/shift`, {
    method: "POST",
    body: JSON.stringify({ days, expected_version: expectedVersion }),
  });
