"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { CreateGroupDialog, JoinGroupDialog } from "@/components/groups/group-dialogs";
import { ChevronIcon, PlusIcon, SearchIcon, UsersIcon } from "@/components/icons";
import {
  Banner,
  CodeChip,
  EmptyState,
  ErrorText,
  inputClass,
  Pill,
  primaryButton,
  secondaryButton,
  Skeleton,
} from "@/components/ui";
import { ApiError, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { daysUntil, formatDate, now } from "@/lib/date";
import {
  acceptInvite,
  declineInvite,
  FORMAT_LABEL,
  fullName,
  GROUP_CODE,
  listMyGroups,
  listMyInvites,
  normalizeCode,
  ROLE_LABEL,
  searchGroups,
  USER_CODE,
  type DiscoveryCard,
  type GroupDetail,
  type GroupInvite,
} from "@/lib/groups";
import { useMembership } from "@/lib/membership";

type Search =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "done"; code: string; items: DiscoveryCard[] }
  | { state: "error"; message: string };

export default function GroupsPage() {
  const router = useRouter();
  const { authFetch, isDemo, user } = useAuth();
  const membership = useMembership();
  const canCreate = membership.data?.has_active_coach_membership ?? false;

  const [groups, setGroups] = useState<GroupDetail[] | null>(null);
  const [invites, setInvites] = useState<GroupInvite[]>([]);
  const [loadError, setLoadError] = useState("");
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    if (isDemo) return;
    let cancelled = false;
    Promise.all([listMyGroups(authFetch), listMyInvites(authFetch)])
      .then(([g, inv]) => {
        if (cancelled) return;
        setGroups(g);
        setInvites(inv.items.filter((i) => i.state === "pending"));
        setLoadError("");
      })
      .catch((err: unknown) => {
        if (!cancelled) setLoadError(errorMessage(err, "Could not load your groups."));
      });
    return () => {
      cancelled = true;
    };
  }, [authFetch, isDemo, version]);

  // ---------- Search by code ----------
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState<Search>({ state: "idle" });

  async function runSearch(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const code = normalizeCode(query);
    if (!GROUP_CODE.test(code) && !USER_CODE.test(code)) {
      setSearch({
        state: "error",
        message: "Paste a full group code (grp_…) or a coach's user code (usr_…).",
      });
      return;
    }
    setSearch({ state: "loading" });
    try {
      const page = await searchGroups(authFetch, code);
      setSearch({ state: "done", code, items: page.items });
    } catch (err) {
      setSearch({ state: "error", message: errorMessage(err) });
    }
  }

  // ---------- Dialogs ----------
  const [creating, setCreating] = useState(false);
  const [joining, setJoining] = useState<DiscoveryCard | null>(null);
  const closeCreate = useCallback(() => setCreating(false), []);
  const closeJoin = useCallback(() => setJoining(null), []);

  // ---------- Invitations ----------
  const [busyInvite, setBusyInvite] = useState<number | null>(null);
  const [inviteError, setInviteError] = useState("");

  async function respond(invite: GroupInvite, accept: boolean) {
    setBusyInvite(invite.id);
    setInviteError("");
    try {
      if (accept) {
        const group = await acceptInvite(authFetch, invite.id);
        router.push(`/dashboard/groups/${group.public_code}`);
        return;
      }
      await declineInvite(authFetch, invite.id);
      setInvites((list) => list.filter((i) => i.id !== invite.id));
    } catch (err) {
      setInviteError(
        err instanceof ApiError && err.status === 409
          ? "This invitation is no longer valid."
          : errorMessage(err),
      );
      reload();
    } finally {
      setBusyInvite(null);
    }
  }

  const managing = groups?.filter((g) => g.role !== "member") ?? [];
  const participating = groups?.filter((g) => g.role === "member") ?? [];
  const myCodes = new Set(groups?.map((g) => g.public_code));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-4xl font-extrabold tracking-tight sm:text-5xl">Groups</h1>
          <p className="mt-2 text-lg text-muted">Train together: roster, chat and shared programs.</p>
        </div>
        {!isDemo && (
          <button
            type="button"
            onClick={() => setCreating(true)}
            disabled={!canCreate}
            title={canCreate ? undefined : "Creating groups needs an active Coach plan"}
            className={primaryButton}
          >
            <PlusIcon width={18} height={18} /> Create group
          </button>
        )}
      </div>

      {isDemo ? (
        <Banner>
          Groups work with a real account. <Link href="/register" className="font-bold underline">Create one</Link>{" "}
          or log in to join a coach&apos;s group or start your own.
        </Banner>
      ) : (
        <>
          {!canCreate && membership.data && (
            <Banner>
              Coaches with an active{" "}
              <Link href="/dashboard/membership" className="font-bold underline">
                Coach plan
              </Link>{" "}
              can create groups. Anyone can join one with its code and password.
            </Banner>
          )}

          <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
            <div className="space-y-6">
              {/* Search */}
              <section className="rounded-3xl bg-surface p-5 sm:p-6">
                <h2 className="text-lg font-bold">Find a group</h2>
                <p className="text-sm text-muted">
                  Paste a group code, or a coach&apos;s code to see their groups.
                </p>
                <form onSubmit={runSearch} className="mt-3 flex flex-col gap-3 sm:flex-row">
                  <label className="relative min-w-0 flex-1">
                    <span className="sr-only">Group or coach code</span>
                    <SearchIcon
                      width={18}
                      height={18}
                      className="absolute top-1/2 left-4 mt-0.75 -translate-y-1/2 text-muted"
                    />
                    <input
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      placeholder="grp_… or usr_…"
                      spellCheck={false}
                      autoComplete="off"
                      className={`${inputClass} border-line pl-11 font-mono`}
                    />
                  </label>
                  <button
                    type="submit"
                    disabled={!query.trim() || search.state === "loading"}
                    className={`${primaryButton} sm:mt-1.5`}
                  >
                    {search.state === "loading" ? "Searching…" : "Search"}
                  </button>
                </form>

                {search.state === "error" && (
                  <div className="mt-3">
                    <ErrorText>{search.message}</ErrorText>
                  </div>
                )}
                {search.state === "done" && (
                  <div className="mt-4 space-y-3">
                    {search.items.length === 0 ? (
                      <EmptyState title="No open groups for this code">
                        Check the code with whoever shared it.
                      </EmptyState>
                    ) : (
                      search.items.map((g) => (
                        <DiscoveryRow
                          key={g.public_code}
                          group={g}
                          isMine={myCodes.has(g.public_code)}
                          onJoin={() => setJoining(g)}
                        />
                      ))
                    )}
                  </div>
                )}
              </section>

              {loadError && <ErrorText>{loadError}</ErrorText>}

              <GroupSection title="I manage" groups={groups} items={managing} empty={
                canCreate ? "Create your first group and share its code with clients." : "Groups you own or help manage show up here."
              } />
              <GroupSection title="I'm a member" groups={groups} items={participating} empty="Join a group with its code and password, or accept an invitation." />
            </div>

            <aside className="space-y-6">
              {user?.public_code && (
                <section className="rounded-3xl bg-surface p-5">
                  <h2 className="font-bold">Your code</h2>
                  <p className="mb-3 text-sm text-muted">Share it so a coach can invite you.</p>
                  <CodeChip code={user.public_code} />
                </section>
              )}

              <section className="rounded-3xl bg-surface p-5">
                <div className="flex items-center justify-between">
                  <h2 className="font-bold">Invitations</h2>
                  {invites.length > 0 && <Pill tone="lime">{invites.length}</Pill>}
                </div>
                {inviteError && (
                  <div className="mt-3">
                    <ErrorText>{inviteError}</ErrorText>
                  </div>
                )}
                {groups === null && !loadError ? (
                  <Skeleton className="mt-3 h-20" />
                ) : invites.length === 0 ? (
                  <p className="mt-2 text-sm text-muted">No pending invitations.</p>
                ) : (
                  <ul className="mt-3 space-y-3">
                    {invites.map((inv) => {
                      const left = daysUntil(new Date(inv.expires_at), now());
                      return (
                        <li key={inv.id} className="rounded-2xl bg-canvas p-4">
                          <p className="font-bold">{inv.group.name}</p>
                          <p className="text-sm text-muted">
                            From {fullName(inv.sender)} · {FORMAT_LABEL[inv.group.format]}
                          </p>
                          <p className="mt-0.5 text-xs text-muted">
                            {left <= 0 ? "Expires today" : `Expires in ${left} day${left === 1 ? "" : "s"}`}
                          </p>
                          <div className="mt-3 flex gap-2">
                            <button
                              type="button"
                              disabled={busyInvite === inv.id}
                              onClick={() => void respond(inv, true)}
                              className={`${primaryButton} px-4 py-2`}
                            >
                              Accept
                            </button>
                            <button
                              type="button"
                              disabled={busyInvite === inv.id}
                              onClick={() => void respond(inv, false)}
                              className={`${secondaryButton} bg-surface px-4 py-2`}
                            >
                              Decline
                            </button>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>
            </aside>
          </div>
        </>
      )}

      {creating && (
        <CreateGroupDialog
          onClose={closeCreate}
          onCreated={(g) => router.push(`/dashboard/groups/${g.public_code}`)}
        />
      )}
      {joining && (
        <JoinGroupDialog
          group={joining}
          onClose={closeJoin}
          onJoined={(g) => router.push(`/dashboard/groups/${g.public_code}`)}
        />
      )}
    </div>
  );
}

function GroupSection({
  title,
  groups,
  items,
  empty,
}: {
  title: string;
  groups: GroupDetail[] | null;
  items: GroupDetail[];
  empty: string;
}) {
  return (
    <section>
      <h2 className="mb-3 text-xl font-bold">
        {title}
        {groups && items.length > 0 && <span className="ml-2 text-muted">{items.length}</span>}
      </h2>
      {groups === null ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <Skeleton className="h-28" />
          <Skeleton className="h-28" />
        </div>
      ) : items.length === 0 ? (
        <EmptyState title="Nothing here yet">{empty}</EmptyState>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {items.map((g) => (
            <GroupCard key={g.public_code} group={g} />
          ))}
        </div>
      )}
    </section>
  );
}

function GroupCard({ group }: { group: GroupDetail }) {
  return (
    <Link
      href={`/dashboard/groups/${group.public_code}`}
      className={`group flex min-w-0 flex-col rounded-3xl bg-surface p-5 ring-1 ring-transparent transition hover:ring-ink ${
        group.archived_at ? "opacity-70" : ""
      }`}
    >
      <div className="flex items-start gap-3">
        <span className="grid size-11 shrink-0 place-items-center rounded-2xl bg-ink text-lime">
          <UsersIcon width={20} height={20} />
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate font-bold">{group.name}</p>
          <p className="truncate text-sm text-muted">Coach {fullName(group.owner)}</p>
        </div>
        <ChevronIcon className="mt-1 shrink-0 text-muted transition group-hover:translate-x-0.5" />
      </div>
      {group.description && (
        <p className="mt-3 line-clamp-2 text-sm text-ink/80">{group.description}</p>
      )}
      <div className="mt-auto flex flex-wrap gap-1.5 pt-4">
        <Pill tone={group.role === "member" ? "neutral" : "dark"}>{ROLE_LABEL[group.role]}</Pill>
        <Pill>{FORMAT_LABEL[group.format]}</Pill>
        {group.archived_at && <Pill tone="amber">Archived {formatDate(group.archived_at)}</Pill>}
      </div>
    </Link>
  );
}

function DiscoveryRow({
  group,
  isMine,
  onJoin,
}: {
  group: DiscoveryCard;
  isMine: boolean;
  onJoin: () => void;
}) {
  return (
    <div className="flex flex-col gap-3 rounded-2xl bg-canvas p-4 sm:flex-row sm:items-center">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <p className="font-bold">{group.name}</p>
          <Pill>{FORMAT_LABEL[group.format]}</Pill>
        </div>
        <p className="text-sm text-muted">Coach {fullName(group.owner)}</p>
        {group.description && <p className="mt-1 line-clamp-2 text-sm">{group.description}</p>}
      </div>
      {isMine ? (
        <Link href={`/dashboard/groups/${group.public_code}`} className={`${secondaryButton} bg-surface`}>
          Open
        </Link>
      ) : group.can_join ? (
        <button type="button" onClick={onJoin} className={primaryButton}>
          Join
        </button>
      ) : (
        <span className="text-sm font-semibold text-muted">
          {group.format === "individual" ? "Already taken" : "Can't join"}
        </span>
      )}
    </div>
  );
}
