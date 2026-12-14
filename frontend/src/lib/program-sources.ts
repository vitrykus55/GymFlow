"use client";

import { useEffect, useState } from "react";

import { useAuth } from "@/lib/auth";
import type { CalendarEvent } from "@/lib/calendar";
import { listMyGroups, type GroupDetail } from "@/lib/groups";
import { listAssignments, type Assignment } from "@/lib/programs";

/** Where a calendar workout came from. */
export type EventSource =
  | { kind: "manual" }
  | { kind: "personal"; assignmentId: number; programName: string | null }
  | {
      kind: "group";
      assignmentId: number;
      programName: string | null;
      groupCode: string;
      groupName: string | null;
    };

type Names = { programs: Map<number, string>; groups: Map<string, string> };

/** Program and group names, so calendar events can say where they came from. */
export function useProgramSources() {
  const { authFetch, isDemo } = useAuth();
  const [names, setNames] = useState<Names>(() => ({ programs: new Map(), groups: new Map() }));

  useEffect(() => {
    if (isDemo) return;
    let cancelled = false;
    Promise.all([
      listAssignments(authFetch).catch(() => [] as Assignment[]),
      listMyGroups(authFetch).catch(() => [] as GroupDetail[]),
    ]).then(([assignments, groups]) => {
      if (cancelled) return;
      setNames({
        programs: new Map(assignments.map((a) => [a.id, a.name])),
        groups: new Map(groups.map((g) => [g.public_code, g.name])),
      });
    });
    return () => {
      cancelled = true;
    };
  }, [authFetch, isDemo]);

  return (event: CalendarEvent): EventSource => sourceOf(event, names);
}

export function sourceOf(event: CalendarEvent, names?: Names): EventSource {
  const p = event.program;
  if (!p) return { kind: "manual" };
  const programName = names?.programs.get(p.assignment_id) ?? null;
  if (!p.group_code) return { kind: "personal", assignmentId: p.assignment_id, programName };
  return {
    kind: "group",
    assignmentId: p.assignment_id,
    programName,
    groupCode: p.group_code,
    groupName: names?.groups.get(p.group_code) ?? null,
  };
}
