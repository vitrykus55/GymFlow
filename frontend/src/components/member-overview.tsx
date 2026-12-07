"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";

import {
  CalendarIcon,
  ChevronIcon,
  ClipboardIcon,
  DumbbellIcon,
  PlusIcon,
  TargetIcon,
} from "@/components/icons";
import { MembershipCard } from "@/components/membership-card";
import { Avatar, primaryButton, secondaryButton, Skeleton } from "@/components/ui";
import { WeekCalendar } from "@/components/week-calendar";
import { useAuth } from "@/lib/auth";
import { useWeekEvents, type CalendarEvent } from "@/lib/calendar";
import { formatTime, greeting, isSameDay, now, startOfWeek } from "@/lib/date";
import { goal } from "@/lib/mock";
import type { CurrentMembership } from "@/lib/types";

type Props = {
  membership: { data: CurrentMembership | null; loading: boolean; error: string | null };
  notice?: ReactNode;
};

function timeOf(iso: string): string {
  const d = new Date(iso);
  return formatTime(d.getHours(), d.getMinutes());
}

function whenLabel(event: CalendarEvent, today: Date): string {
  const start = new Date(event.starts_at);
  const day = isSameDay(start, today)
    ? "Today"
    : start.toLocaleDateString("en-US", { weekday: "short" });
  return `${day}, ${timeOf(event.starts_at)}`;
}

export function MemberOverview({ membership, notice }: Props) {
  const router = useRouter();
  const { user } = useAuth();
  const [today] = useState(now);
  const weekStart = startOfWeek(today);
  const { events, loading } = useWeekEvents(weekStart);

  const done = events.filter((e) => new Date(e.ends_at) <= today).length;
  const next = events.find((e) => new Date(e.starts_at) > today) ?? null;
  const todays = events.filter((e) => isSameDay(new Date(e.starts_at), today));
  const featured =
    todays.find((e) => new Date(e.ends_at) > today) ?? todays[todays.length - 1] ?? null;
  const minutes = events.reduce(
    (sum, e) => sum + (new Date(e.ends_at).getTime() - new Date(e.starts_at).getTime()) / 60_000,
    0,
  );

  return (
    <div className="grid gap-6 xl:grid-cols-[1fr_380px]">
      {/* Left column */}
      <div className="min-w-0 space-y-6">
        {notice}
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-4xl font-extrabold tracking-tight sm:text-5xl">
              {greeting(today)}, {user?.first_name}.
            </h1>
            <p className="mt-2 text-lg text-muted">Your next step starts here.</p>
          </div>
          <Link href="/dashboard/calendar" className={primaryButton}>
            <PlusIcon width={18} height={18} /> Plan a workout
          </Link>
        </div>

        {/* Stats */}
        <div className="grid divide-line rounded-2xl sm:grid-cols-3 sm:divide-x">
          <Stat icon={<DumbbellIcon width={26} height={26} />} label="This week">
            {loading ? "…" : events.length ? `${done} of ${events.length} workouts` : "Nothing planned"}
          </Stat>
          <Stat icon={<ClipboardIcon width={26} height={26} />} label="Time planned">
            {loading ? "…" : `${Math.round((minutes / 60) * 10) / 10} h`}
          </Stat>
          <Stat icon={<CalendarIcon width={26} height={26} />} label="Next workout">
            {loading ? "…" : next ? whenLabel(next, today) : "Not planned"}
          </Stat>
        </div>

        {/* Calendar */}
        <section className="rounded-3xl border border-line bg-surface p-5 sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-2xl font-extrabold tracking-tight">Your training calendar</h2>
            <Link
              href="/dashboard/calendar"
              className="flex items-center gap-1 text-sm font-semibold hover:underline"
            >
              Open calendar <ChevronIcon width={16} height={16} />
            </Link>
          </div>
          <div className="mt-5">
            {loading && events.length === 0 ? (
              <Skeleton className="h-[440px] w-full rounded-2xl" />
            ) : (
              <WeekCalendar
                weekStart={weekStart}
                events={events}
                today={today}
                startHour={6}
                rowHeight={40}
                scrollToHour={8}
                maxHeight={440}
                onEventClick={() => router.push("/dashboard/calendar")}
                onSlotClick={() => router.push("/dashboard/calendar")}
              />
            )}
          </div>
        </section>

        {/* Today's workout */}
        <section className="rounded-3xl border border-line bg-surface p-6">
          <h2 className="text-2xl font-extrabold tracking-tight">Today&apos;s workout</h2>
          {loading ? (
            <div className="mt-4 space-y-2">
              <Skeleton className="h-6 w-48" />
              <Skeleton className="h-4 w-32" />
            </div>
          ) : featured ? (
            <>
              <p className="mt-3 text-xl font-bold">{featured.title}</p>
              <p className="text-sm text-muted">
                {timeOf(featured.starts_at)}–{timeOf(featured.ends_at)}
                {todays.length > 1 ? ` · ${todays.length} workouts today` : ""}
              </p>
              {featured.description ? (
                <p className="mt-4 line-clamp-6 rounded-2xl bg-canvas p-4 text-sm whitespace-pre-wrap">
                  {featured.description}
                </p>
              ) : (
                <p className="mt-4 text-sm text-muted">No notes for this workout yet.</p>
              )}
              <Link href="/dashboard/calendar" className={`${primaryButton} mt-4`}>
                Open in calendar
              </Link>
            </>
          ) : (
            <>
              <p className="mt-3 text-xl font-bold">Rest day</p>
              <p className="text-sm text-muted">Nothing planned for today.</p>
              <Link href="/dashboard/calendar" className={`${secondaryButton} mt-4`}>
                <PlusIcon width={16} height={16} /> Plan a workout
              </Link>
            </>
          )}
        </section>
      </div>

      {/* Right column */}
      <aside className="space-y-6">
        <MembershipCard {...membership} />

        {/* Profile */}
        <section className="rounded-3xl border border-line bg-surface p-6">
          <div className="flex items-center gap-4">
            <Avatar firstName={user?.first_name ?? ""} lastName={user?.last_name ?? ""} />
            <div className="min-w-0">
              <p className="truncate text-xl font-extrabold">
                {user?.first_name} {user?.last_name}
              </p>
              <p className="truncate text-sm text-muted">{user?.email}</p>
            </div>
          </div>
          <dl className="mt-5 divide-y divide-line text-sm">
            <div className="flex items-center justify-between py-3">
              <dt className="flex items-center gap-2 text-muted">
                <TargetIcon width={18} height={18} /> Goal
              </dt>
              <dd className="font-semibold">{goal}</dd>
            </div>
            <div className="flex items-center justify-between py-3">
              <dt className="flex items-center gap-2 text-muted">
                <CalendarIcon width={18} height={18} /> Workouts this week
              </dt>
              <dd className="font-semibold">{loading ? "…" : events.length}</dd>
            </div>
          </dl>
          <Link href="/dashboard/profile" className={`${secondaryButton} mt-3 w-full`}>
            Edit profile
          </Link>
        </section>
      </aside>
    </div>
  );
}

export function Stat({
  icon,
  label,
  children,
}: {
  icon: React.ReactNode;
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex items-center gap-4 py-3 sm:px-6 sm:first:pl-0">
      <span className="text-ink/80">{icon}</span>
      <div>
        <p className="text-sm text-muted">{label}</p>
        <p className="text-lg font-bold">{children}</p>
      </div>
    </div>
  );
}
