"use client";

import { useEffect, useRef } from "react";

import { CheckIcon, PlusIcon, RepeatIcon, UsersIcon } from "@/components/icons";
import type { CalendarEvent } from "@/lib/calendar";
import { addDays, formatTime, isSameDay } from "@/lib/date";

const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

type Props = {
  weekStart: Date;
  events: CalendarEvent[];
  today: Date;
  onSlotClick?: (start: Date) => void;
  onEventClick?: (event: CalendarEvent) => void;
  startHour?: number;
  endHour?: number; // exclusive
  rowHeight?: number;
  /** Hour the grid scrolls to when it first renders. */
  scrollToHour?: number;
  maxHeight?: number;
};

/** Colors by origin: manual and personal program = lime, group program = dark; past = muted. */
function eventTone(event: CalendarEvent, done: boolean): { box: string; sub: string } {
  if (done) return { box: "bg-canvas ring-line", sub: "text-ink/70" };
  if (event.program?.group_code) return { box: "bg-ink text-white ring-ink", sub: "text-white/70" };
  return { box: "bg-lime ring-lime-strong/60", sub: "text-ink/70" };
}

function SourceIcon({ event, size }: { event: CalendarEvent; size: number }) {
  if (!event.program) return null;
  const props = { width: size, height: size, strokeWidth: 2.5, className: "shrink-0 opacity-80" };
  return event.program.group_code ? <UsersIcon {...props} /> : <RepeatIcon {...props} />;
}

type Placed = { event: CalendarEvent; start: Date; end: Date; lane: number; lanes: number };

/** Side-by-side lanes for workouts that overlap within one day. */
function layoutDay(events: CalendarEvent[], day: Date): Placed[] {
  const dayStart = new Date(day);
  const dayEnd = addDays(day, 1);
  const items = events
    .map((event) => ({
      event,
      start: new Date(Math.max(new Date(event.starts_at).getTime(), dayStart.getTime())),
      end: new Date(Math.min(new Date(event.ends_at).getTime(), dayEnd.getTime())),
    }))
    .filter((x) => x.end > x.start)
    .sort((a, b) => a.start.getTime() - b.start.getTime() || a.event.id - b.event.id);

  const placed: Placed[] = [];
  let cluster: Placed[] = [];
  let clusterEnd = 0;
  let laneEnds: number[] = [];

  const flush = () => {
    const lanes = laneEnds.length;
    for (const p of cluster) p.lanes = lanes;
    placed.push(...cluster);
    cluster = [];
    laneEnds = [];
  };

  for (const item of items) {
    const s = item.start.getTime();
    if (cluster.length && s >= clusterEnd) flush();
    let lane = laneEnds.findIndex((end) => end <= s);
    if (lane === -1) {
      lane = laneEnds.length;
      laneEnds.push(0);
    }
    laneEnds[lane] = item.end.getTime();
    clusterEnd = Math.max(cluster.length ? clusterEnd : 0, item.end.getTime());
    cluster.push({ ...item, lane, lanes: 1 });
  }
  if (cluster.length) flush();
  return placed;
}

function timeRange(start: Date, end: Date): string {
  return `${formatTime(start.getHours(), start.getMinutes())}–${formatTime(end.getHours(), end.getMinutes())}`;
}

export function WeekCalendar({
  weekStart,
  events,
  today,
  onSlotClick,
  onEventClick,
  startHour = 6,
  endHour = 24,
  rowHeight = 48,
  scrollToHour = 7,
  maxHeight = 640,
}: Props) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const hours = Array.from({ length: endHour - startHour }, (_, i) => startHour + i);
  const days = DAY_NAMES.map((name, i) => ({ name, date: addDays(weekStart, i) }));

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = Math.max(0, (scrollToHour - startHour) * rowHeight);
    }
  }, [scrollToHour, startHour, rowHeight]);

  function slotFromClick(day: Date, e: React.MouseEvent<HTMLDivElement>) {
    if (!onSlotClick) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const minutes = Math.floor(((e.clientY - rect.top) / rowHeight) * 2) * 30; // snap to 30 min
    const start = new Date(day);
    start.setHours(startHour, 0, 0, 0);
    start.setMinutes(start.getMinutes() + Math.max(0, minutes));
    onSlotClick(start);
  }

  return (
    <>
      {/* Week grid (tablet and up) */}
      <div className="hidden md:block">
        <div className="grid grid-cols-[52px_repeat(7,1fr)] pb-3">
          <div />
          {days.map(({ name, date }) => (
            <div key={name} className="text-center text-sm">
              <span
                className={`inline-block rounded-lg px-3 py-1 ${
                  isSameDay(date, today) ? "bg-lime font-bold" : ""
                }`}
              >
                {name} {date.getDate()}
              </span>
            </div>
          ))}
        </div>

        <div ref={scrollRef} className="overflow-y-auto" style={{ maxHeight }}>
          <div className="relative grid grid-cols-[52px_repeat(7,1fr)]">
            {/* Hour labels */}
            <div>
              {hours.map((h) => (
                <div
                  key={h}
                  className="-translate-y-2 pr-2 text-right text-xs text-muted"
                  style={{ height: rowHeight }}
                >
                  {formatTime(h)}
                </div>
              ))}
            </div>

            {days.map(({ name, date }) => {
              const isToday = isSameDay(date, today);
              return (
                <div
                  key={name}
                  onClick={(e) => slotFromClick(date, e)}
                  className={`relative border-l border-line ${
                    onSlotClick ? "cursor-cell" : ""
                  } ${isToday ? "bg-lime/5" : ""}`}
                  style={{ height: hours.length * rowHeight }}
                >
                  {hours.map((h) => (
                    <div
                      key={h}
                      className="pointer-events-none border-t border-line"
                      style={{ height: rowHeight }}
                    />
                  ))}

                  {/* Current time line */}
                  {isToday && today.getHours() >= startHour && today.getHours() < endHour && (
                    <div
                      className="pointer-events-none absolute inset-x-0 z-20 h-0.5 bg-ink"
                      style={{
                        top:
                          (today.getHours() - startHour + today.getMinutes() / 60) * rowHeight,
                      }}
                    >
                      <span className="absolute -top-1 -left-1 size-2.5 rounded-full bg-ink" />
                    </div>
                  )}

                  {layoutDay(events, date).map(({ event, start, end, lane, lanes }) => {
                    // Minutes from this day's midnight, so a workout clipped at 24:00 ends at the bottom.
                    const startMin = (start.getTime() - date.getTime()) / 60_000 - startHour * 60;
                    const endMin = (end.getTime() - date.getTime()) / 60_000 - startHour * 60;
                    const top = Math.max(0, (startMin / 60) * rowHeight);
                    const bottom = Math.min(hours.length * rowHeight, (endMin / 60) * rowHeight);
                    const done = new Date(event.ends_at) <= today;
                    const tone = eventTone(event, done);
                    return (
                      <button
                        key={event.id}
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onEventClick?.(event);
                        }}
                        title={event.title}
                        className={`absolute z-10 overflow-hidden rounded-lg px-2 py-1 text-left text-xs ring-1 transition hover:z-30 hover:shadow-md ${tone.box}`}
                        style={{
                          top: top + 1,
                          height: Math.max(rowHeight / 2, bottom - top) - 2,
                          left: `calc(${(lane / lanes) * 100}% + 3px)`,
                          width: `calc(${100 / lanes}% - 6px)`,
                        }}
                      >
                        <p className="flex items-center gap-1 truncate font-bold">
                          {done && <CheckIcon width={11} height={11} strokeWidth={3} />}
                          <SourceIcon event={event} size={11} />
                          <span className="truncate">{event.title}</span>
                        </p>
                        <p className={`truncate ${tone.sub}`}>{timeRange(start, end)}</p>
                      </button>
                    );
                  })}
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Agenda (phones) */}
      <ul className="space-y-4 md:hidden">
        {days.map(({ name, date }) => {
          const dayEvents = layoutDay(events, date);
          const isToday = isSameDay(date, today);
          return (
            <li key={name}>
              <div className="flex items-center justify-between">
                <p className={`text-sm font-bold ${isToday ? "text-ink" : "text-ink/70"}`}>
                  {date.toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" })}
                  {isToday && (
                    <span className="ml-2 rounded-full bg-lime px-2 py-0.5 text-xs">Today</span>
                  )}
                </p>
                {onSlotClick && (
                  <button
                    type="button"
                    aria-label={`Add workout on ${name}`}
                    onClick={() => {
                      const start = new Date(date);
                      start.setHours(18, 0, 0, 0);
                      onSlotClick(start);
                    }}
                    className="grid size-8 place-items-center rounded-full bg-canvas"
                  >
                    <PlusIcon width={16} height={16} />
                  </button>
                )}
              </div>
              {dayEvents.length === 0 ? (
                <p className="mt-1 text-sm text-muted">Rest day</p>
              ) : (
                <div className="mt-2 space-y-2">
                  {dayEvents.map(({ event, start, end }) => {
                    const done = new Date(event.ends_at) <= today;
                    return (
                      <button
                        key={event.id}
                        type="button"
                        onClick={() => onEventClick?.(event)}
                        className={`flex w-full items-center gap-3 rounded-xl px-4 py-3 text-left ${
                          eventTone(event, done).box
                        }`}
                      >
                        <span className="w-24 shrink-0 text-xs font-semibold tabular-nums">
                          {timeRange(start, end)}
                        </span>
                        <SourceIcon event={event} size={14} />
                        <span className="truncate font-bold">{event.title}</span>
                        {done && <CheckIcon width={14} height={14} strokeWidth={3} className="ml-auto" />}
                      </button>
                    );
                  })}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );
}
