"use client";

import { useEffect, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { SendIcon } from "@/components/icons";
import { ErrorText, Skeleton } from "@/components/ui";
import { errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { isSameDay, now } from "@/lib/date";
import {
  latestMessages,
  newerMessages,
  olderMessages,
  sendMessage,
  type ChatMessage,
} from "@/lib/groups";

const POLL_MS = 4000;

/** Messages by id, ascending, without duplicates. */
function merge(a: ChatMessage[], b: ChatMessage[]): ChatMessage[] {
  const byId = new Map<number, ChatMessage>();
  for (const m of a) byId.set(m.id, m);
  for (const m of b) byId.set(m.id, m);
  return [...byId.values()].sort((x, y) => x.id - y.id);
}

function dayLabel(d: Date, today: Date): string {
  if (isSameDay(d, today)) return "Today";
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  if (isSameDay(d, yesterday)) return "Yesterday";
  return d.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}

function isNearBottom(el: HTMLElement | null): boolean {
  return !el || el.scrollHeight - el.scrollTop - el.clientHeight < 120;
}

function timeLabel(d: Date): string {
  return d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
}

export function GroupChat({
  code,
  canSend,
  archived,
}: {
  code: string;
  canSend: boolean;
  archived: boolean;
}) {
  const { authFetch, user } = useAuth();
  const [messages, setMessages] = useState<ChatMessage[] | null>(null);
  const [hasOlder, setHasOlder] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState("");

  const listRef = useRef<HTMLDivElement>(null);
  const lastId = useRef(0);
  // How to scroll after the next render: to the bottom, or keep this distance from the bottom.
  const scrollPlan = useRef<"bottom" | number | null>(null);

  useEffect(() => {
    lastId.current = messages?.at(-1)?.id ?? 0;
  }, [messages]);

  useLayoutEffect(() => {
    const el = listRef.current;
    const plan = scrollPlan.current;
    if (!el || plan === null) return;
    el.scrollTop = plan === "bottom" ? el.scrollHeight : el.scrollHeight - plan;
    scrollPlan.current = null;
  }, [messages]);

  // First page: the latest messages.
  const ready = messages !== null;
  useEffect(() => {
    let cancelled = false;
    latestMessages(authFetch, code)
      .then((page) => {
        if (cancelled) return;
        scrollPlan.current = "bottom";
        setMessages(page.items);
        setHasOlder(page.has_more);
        setError("");
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(errorMessage(err, "Could not load the chat."));
      });
    return () => {
      cancelled = true;
    };
  }, [authFetch, code]);

  // Then poll for newer ones (an empty chat starts from after_id=0).
  useEffect(() => {
    if (!ready || archived) return;
    let cancelled = false;
    let busy = false;
    const tick = async () => {
      if (busy || document.hidden) return;
      busy = true;
      try {
        for (let i = 0; i < 5 && !cancelled; i++) {
          const page = await newerMessages(authFetch, code, lastId.current);
          if (cancelled || page.items.length === 0) break;
          if (isNearBottom(listRef.current)) scrollPlan.current = "bottom";
          setMessages((prev) => merge(prev ?? [], page.items));
          lastId.current = page.items[page.items.length - 1].id;
          if (!page.has_more) break;
        }
      } catch {
        // Keep polling; a transient error shouldn't break the chat.
      } finally {
        busy = false;
      }
    };
    const timer = window.setInterval(() => void tick(), POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [authFetch, code, ready, archived]);

  async function loadOlder() {
    if (!messages?.length) return;
    setLoadingOlder(true);
    try {
      const page = await olderMessages(authFetch, code, messages[0].id);
      const el = listRef.current;
      if (el) scrollPlan.current = el.scrollHeight - el.scrollTop;
      setMessages((prev) => merge(page.items, prev ?? []));
      setHasOlder(page.has_more);
    } catch (err) {
      setError(errorMessage(err, "Could not load older messages."));
    } finally {
      setLoadingOlder(false);
    }
  }

  async function send(e?: FormEvent<HTMLFormElement>) {
    e?.preventDefault();
    const body = draft.trim();
    if (!body || sending) return;
    setSending(true);
    setSendError("");
    try {
      const message = await sendMessage(authFetch, code, body);
      scrollPlan.current = "bottom";
      setMessages((prev) => merge(prev ?? [], [message]));
      setDraft("");
    } catch (err) {
      setSendError(errorMessage(err, "Message not sent."));
    } finally {
      setSending(false);
    }
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send();
    }
  }

  const today = now();

  return (
    <section className="flex h-[560px] min-w-0 flex-col rounded-3xl bg-surface">
      <header className="flex items-center justify-between border-b border-line px-5 py-4">
        <h2 className="font-bold">Group chat</h2>
        {!archived && ready && (
          <span className="flex items-center gap-1.5 text-xs text-muted">
            <span className="size-2 animate-pulse rounded-full bg-lime-strong" /> Live
          </span>
        )}
      </header>

      <div ref={listRef} className="min-h-0 flex-1 space-y-1 overflow-y-auto px-4 py-4 sm:px-5">
        {error && <ErrorText>{error}</ErrorText>}
        {!ready && !error && (
          <div className="space-y-3">
            <Skeleton className="h-12 w-2/3" />
            <Skeleton className="ml-auto h-12 w-1/2" />
            <Skeleton className="h-12 w-3/5" />
          </div>
        )}
        {ready && hasOlder && (
          <div className="pb-2 text-center">
            <button
              type="button"
              onClick={() => void loadOlder()}
              disabled={loadingOlder}
              className="rounded-full bg-canvas px-4 py-1.5 text-xs font-bold hover:bg-line disabled:opacity-50"
            >
              {loadingOlder ? "Loading…" : "Load older messages"}
            </button>
          </div>
        )}
        {messages !== null && messages.length === 0 && (
          <p className="py-16 text-center text-sm text-muted">
            No messages yet.{canSend ? " Say hi to the group!" : ""}
          </p>
        )}
        {messages?.map((m, i, list) => {
          const at = new Date(m.created_at);
          const prev = list[i - 1];
          const newDay = !prev || !isSameDay(new Date(prev.created_at), at);
          const mine = !!user?.public_code && m.author.public_code === user.public_code;
          const grouped =
            !newDay &&
            prev?.author.public_code === m.author.public_code &&
            at.getTime() - new Date(prev.created_at).getTime() < 5 * 60_000;
          return (
            <div key={m.id}>
              {newDay && (
                <p className="py-3 text-center text-xs font-semibold text-muted">{dayLabel(at, today)}</p>
              )}
              <div className={`flex ${mine ? "justify-end" : "justify-start"} ${grouped ? "" : "pt-2"}`}>
                <div className={`max-w-[80%] min-w-0 ${mine ? "items-end text-right" : ""}`}>
                  {!grouped && !mine && (
                    <p className="mb-0.5 px-1 text-xs font-bold text-ink/70">
                      {m.author.first_name} {m.author.last_name}
                    </p>
                  )}
                  <div
                    className={`inline-block rounded-2xl px-3.5 py-2 text-left text-sm break-words whitespace-pre-wrap ${
                      mine ? "rounded-br-md bg-lime" : "rounded-bl-md bg-canvas"
                    }`}
                  >
                    {m.body}
                    <span className="ml-2 align-bottom text-[10px] text-ink/50">{timeLabel(at)}</span>
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {archived ? (
        <p className="border-t border-line px-5 py-4 text-center text-sm text-muted">
          This group is archived. The chat is read-only.
        </p>
      ) : canSend ? (
        <form onSubmit={send} className="border-t border-line p-3">
          {sendError && (
            <div className="mb-2">
              <ErrorText>{sendError}</ErrorText>
            </div>
          )}
          <div className="flex items-end gap-2">
            <label className="min-w-0 flex-1">
              <span className="sr-only">Message</span>
              <textarea
                rows={1}
                maxLength={4000}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={onKeyDown}
                placeholder="Write a message…"
                className="max-h-32 min-h-11 w-full resize-none rounded-2xl bg-canvas px-4 py-3 text-sm outline-none focus:ring-4 focus:ring-lime/60"
              />
            </label>
            <button
              type="submit"
              disabled={sending || !draft.trim()}
              aria-label="Send message"
              className="grid size-11 shrink-0 place-items-center rounded-full bg-ink text-lime transition hover:bg-black disabled:opacity-40"
            >
              <SendIcon width={18} height={18} />
            </button>
          </div>
        </form>
      ) : null}
    </section>
  );
}
