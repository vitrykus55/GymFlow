"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { GroupChat } from "@/components/groups/group-chat";
import { EditGroupDialog, InviteDialog } from "@/components/groups/group-dialogs";
import { ChevronIcon, ClipboardIcon, PlusIcon } from "@/components/icons";
import {
  Avatar,
  Banner,
  CodeChip,
  ConfirmDialog,
  EmptyState,
  ErrorText,
  Pill,
  primaryButton,
  secondaryButton,
  Skeleton,
} from "@/components/ui";
import { ApiError, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { daysUntil, formatDate, now } from "@/lib/date";
import {
  archiveGroup,
  FORMAT_LABEL,
  fullName,
  getGroup,
  leaveGroup,
  listGroupInvites,
  listMembers,
  removeMember,
  revokeInvite,
  ROLE_LABEL,
  setManager,
  transferOwnership,
  type GroupDetail,
  type GroupInvite,
  type MemberRow,
} from "@/lib/groups";
import { listAssignments, STATUS_LABEL, type Assignment } from "@/lib/programs";

type Confirm =
  | { kind: "leave" }
  | { kind: "archive" }
  | { kind: "remove"; member: MemberRow }
  | { kind: "transfer"; member: MemberRow };

export default function GroupPage() {
  const params = useParams<{ code: string }>();
  const code = decodeURIComponent(params.code);
  const router = useRouter();
  const { authFetch, isDemo, user } = useAuth();

  const [group, setGroup] = useState<GroupDetail | null>(null);
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState("");
  const [members, setMembers] = useState<MemberRow[] | null>(null);
  const [programs, setPrograms] = useState<Assignment[] | null>(null);
  const [invites, setInvites] = useState<GroupInvite[]>([]);
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);

  const canInvite = group?.permissions.can_invite ?? false;

  useEffect(() => {
    if (isDemo) return;
    let cancelled = false;
    getGroup(authFetch, code)
      .then(async (g) => {
        const [m, p, inv] = await Promise.all([
          listMembers(authFetch, code),
          listAssignments(authFetch, code).catch(() => [] as Assignment[]),
          g.permissions.can_invite
            ? listGroupInvites(authFetch, code)
                .then((page) => page.items.filter((i) => i.state === "pending"))
                .catch(() => [] as GroupInvite[])
            : Promise.resolve([] as GroupInvite[]),
        ]);
        if (cancelled) return;
        setGroup(g);
        setMembers(m);
        setPrograms(p);
        setInvites(inv);
        setError("");
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) setMissing(true);
        else setError(errorMessage(err, "Could not load this group."));
      });
    return () => {
      cancelled = true;
    };
  }, [authFetch, code, isDemo, version]);

  // ---------- Dialogs ----------
  const [editing, setEditing] = useState(false);
  const [inviting, setInviting] = useState(false);
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const [memberError, setMemberError] = useState("");
  const closeEdit = useCallback(() => setEditing(false), []);
  const closeInvite = useCallback(() => setInviting(false), []);
  const closeConfirm = useCallback(() => setConfirm(null), []);

  async function runConfirm() {
    if (!confirm) return;
    switch (confirm.kind) {
      case "leave":
        await leaveGroup(authFetch, code);
        router.push("/dashboard/groups");
        return;
      case "archive":
        setGroup(await archiveGroup(authFetch, code));
        break;
      case "remove":
        await removeMember(authFetch, code, confirm.member.user.public_code);
        break;
      case "transfer":
        await transferOwnership(authFetch, code, confirm.member.user.public_code);
        break;
    }
    setConfirm(null);
    reload();
  }

  async function toggleManager(member: MemberRow, makeManager: boolean) {
    setMemberError("");
    try {
      await setManager(authFetch, code, member.user.public_code, makeManager);
      reload();
    } catch (err) {
      setMemberError(errorMessage(err));
    }
  }

  async function revoke(invite: GroupInvite) {
    try {
      await revokeInvite(authFetch, invite.id);
      setInvites((list) => list.filter((i) => i.id !== invite.id));
    } catch (err) {
      setMemberError(errorMessage(err));
      reload();
    }
  }

  // ---------- Render ----------
  const back = (
    <Link href="/dashboard/groups" className="inline-flex items-center gap-1 text-sm font-semibold text-muted hover:text-ink">
      <ChevronIcon className="rotate-180" width={16} height={16} /> All groups
    </Link>
  );

  if (isDemo) {
    return (
      <div className="space-y-6">
        {back}
        <Banner>Groups work with a real account. Log in to open a group.</Banner>
      </div>
    );
  }

  if (missing) {
    return (
      <div className="space-y-6">
        {back}
        <EmptyState title="Group not found">
          It may be private, or you&apos;re no longer a member.
        </EmptyState>
      </div>
    );
  }

  if (!group) {
    return (
      <div className="space-y-6">
        {back}
        {error ? (
          <ErrorText>{error}</ErrorText>
        ) : (
          <>
            <Skeleton className="h-28" />
            <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
              <Skeleton className="h-[560px]" />
              <Skeleton className="h-80" />
            </div>
          </>
        )}
      </div>
    );
  }

  const p = group.permissions;
  const archived = !!group.archived_at;
  const isManager = group.role !== "member";

  return (
    <div className="space-y-6">
      {back}

      <section className="rounded-3xl bg-ink p-6 text-white sm:p-8">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <Pill tone="lime">{ROLE_LABEL[group.role]}</Pill>
              <Pill>{FORMAT_LABEL[group.format]}</Pill>
              {archived && <Pill tone="amber">Archived</Pill>}
            </div>
            <h1 className="mt-3 text-3xl font-extrabold tracking-tight break-words sm:text-4xl">{group.name}</h1>
            <p className="mt-1 text-white/70">Coach {fullName(group.owner)}</p>
            {group.description && (
              <p className="mt-3 max-w-2xl whitespace-pre-wrap text-white/85">{group.description}</p>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            {p.can_invite && !archived && (
              <button type="button" onClick={() => setInviting(true)} className={`${primaryButton} bg-lime text-ink hover:bg-lime-strong`}>
                <PlusIcon width={16} height={16} /> Invite
              </button>
            )}
            {(p.can_edit || p.can_rotate_password) && !archived && (
              <button type="button" onClick={() => setEditing(true)} className={`${secondaryButton} bg-white/10 text-white hover:bg-white/20`}>
                Edit
              </button>
            )}
            {p.can_leave && (
              <button type="button" onClick={() => setConfirm({ kind: "leave" })} className={`${secondaryButton} bg-white/10 text-white hover:bg-white/20`}>
                Leave
              </button>
            )}
            {p.can_archive && !archived && (
              <button type="button" onClick={() => setConfirm({ kind: "archive" })} className={`${secondaryButton} bg-white/10 text-white hover:bg-red-500/80`}>
                Archive
              </button>
            )}
          </div>
        </div>
        <div className="mt-5 max-w-md text-ink">
          <CodeChip code={group.public_code} label="Group code" />
        </div>
      </section>

      {archived && group.archived_at && (
        <Banner tone="warn">
          Archived on {formatDate(group.archived_at)}. You can still read the roster and chat, but nothing
          can be changed.
        </Banner>
      )}
      {isManager && !archived && !p.can_edit && (
        <Banner tone="warn">
          Your Coach plan has ended, so group management is paused.{" "}
          <Link href="/dashboard/membership" className="font-bold underline">
            Renew
          </Link>{" "}
          to invite, edit or manage members again.
        </Banner>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
        <GroupChat code={group.public_code} canSend={p.can_send_message} archived={archived} />

        <aside className="space-y-6">
          {/* Members */}
          <section className="rounded-3xl bg-surface p-5">
            <h2 className="font-bold">
              Members <span className="text-muted">{members?.length ?? ""}</span>
            </h2>
            {memberError && (
              <div className="mt-3">
                <ErrorText>{memberError}</ErrorText>
              </div>
            )}
            <ul className="mt-3 divide-y divide-line">
              {members?.map((m) => {
                const me = m.user.public_code === user?.public_code;
                const mp = m.permissions;
                const actions = !archived && (mp.can_grant_manager || mp.can_revoke_manager || mp.can_transfer_ownership || mp.can_remove);
                return (
                  <li key={m.user.public_code} className="py-3">
                    <div className="flex items-center gap-3">
                      <Avatar firstName={m.user.first_name} lastName={m.user.last_name} size="sm" />
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-semibold">
                          {fullName(m.user)} {me && <span className="font-normal text-muted">(you)</span>}
                        </p>
                        <p className="text-xs text-muted">Joined {formatDate(m.joined_at)}</p>
                      </div>
                      {m.role !== "member" && (
                        <Pill tone={m.role === "owner" ? "dark" : "neutral"}>{ROLE_LABEL[m.role]}</Pill>
                      )}
                    </div>
                    {actions && (
                      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 pl-13 text-xs font-bold">
                        {mp.can_grant_manager && (
                          <button type="button" onClick={() => void toggleManager(m, true)} className="text-ink/70 hover:text-ink">
                            Make manager
                          </button>
                        )}
                        {mp.can_revoke_manager && (
                          <button type="button" onClick={() => void toggleManager(m, false)} className="text-ink/70 hover:text-ink">
                            Remove manager role
                          </button>
                        )}
                        {mp.can_transfer_ownership && (
                          <button type="button" onClick={() => setConfirm({ kind: "transfer", member: m })} className="text-ink/70 hover:text-ink">
                            Make owner
                          </button>
                        )}
                        {mp.can_remove && (
                          <button type="button" onClick={() => setConfirm({ kind: "remove", member: m })} className="text-red-600 hover:text-red-700">
                            Remove
                          </button>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>

          {/* Pending invitations */}
          {canInvite && !archived && invites.length > 0 && (
            <section className="rounded-3xl bg-surface p-5">
              <h2 className="font-bold">Pending invitations</h2>
              <ul className="mt-3 space-y-2">
                {invites.map((inv) => {
                  const left = daysUntil(new Date(inv.expires_at), now());
                  return (
                    <li key={inv.id} className="flex items-center gap-3 rounded-2xl bg-canvas px-4 py-3">
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold">{fullName(inv.recipient)}</p>
                        <p className="text-xs text-muted">{left <= 0 ? "Expires today" : `${left} day${left === 1 ? "" : "s"} left`}</p>
                      </div>
                      <button type="button" onClick={() => void revoke(inv)} className="text-xs font-bold text-red-600 hover:text-red-700">
                        Revoke
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {/* Programs */}
          <section className="rounded-3xl bg-surface p-5">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-bold">Group programs</h2>
              {isManager && !archived && p.can_edit && (
                <Link href={`/dashboard/programs?group=${group.public_code}`} className="text-sm font-bold underline">
                  Start one
                </Link>
              )}
            </div>
            {programs === null ? (
              <Skeleton className="mt-3 h-16" />
            ) : programs.length === 0 ? (
              <p className="mt-2 text-sm text-muted">
                {isManager ? "Start a program and every member gets it in their calendar." : "No programs yet."}
              </p>
            ) : (
              <ul className="mt-3 space-y-2">
                {programs.map((a) => (
                  <li key={a.id}>
                    <Link
                      href={`/dashboard/programs?tab=schedules&open=${a.id}`}
                      className="flex items-center gap-3 rounded-2xl bg-canvas px-4 py-3 hover:bg-line/60"
                    >
                      <ClipboardIcon width={18} height={18} className="shrink-0 text-muted" />
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold">{a.name}</p>
                        <p className="text-xs text-muted">
                          {a.cycle_days}-day cycle · from {formatDate(`${a.anchor_date}T12:00:00`)}
                        </p>
                      </div>
                      <Pill tone={a.status === "active" ? "lime" : a.status === "paused" ? "amber" : "neutral"}>
                        {STATUS_LABEL[a.status]}
                      </Pill>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </aside>
      </div>

      {editing && (
        <EditGroupDialog
          group={group}
          onClose={closeEdit}
          onSaved={(g) => {
            setGroup(g);
            setEditing(false);
          }}
        />
      )}
      {inviting && (
        <InviteDialog
          groupCode={group.public_code}
          onClose={closeInvite}
          onInvited={(inv) => setInvites((list) => [inv, ...list.filter((i) => i.id !== inv.id)])}
        />
      )}
      {confirm?.kind === "leave" && (
        <ConfirmDialog title="Leave this group?" confirmLabel="Leave group" danger onConfirm={runConfirm} onClose={closeConfirm}>
          You&apos;ll lose access to the chat and the group&apos;s workouts. To come back you&apos;ll need the
          password or a new invitation.
        </ConfirmDialog>
      )}
      {confirm?.kind === "archive" && (
        <ConfirmDialog title="Archive this group?" confirmLabel="Archive" danger onConfirm={runConfirm} onClose={closeConfirm}>
          Nobody can join, post or change anything after this, and the group&apos;s programs end. Members
          can still read the chat. This can&apos;t be undone.
        </ConfirmDialog>
      )}
      {confirm?.kind === "remove" && (
        <ConfirmDialog title={`Remove ${fullName(confirm.member.user)}?`} confirmLabel="Remove" danger onConfirm={runConfirm} onClose={closeConfirm}>
          They lose access to the chat and future group workouts. They can rejoin with the password.
        </ConfirmDialog>
      )}
      {confirm?.kind === "transfer" && (
        <ConfirmDialog title={`Make ${fullName(confirm.member.user)} the owner?`} confirmLabel="Transfer ownership" onConfirm={runConfirm} onClose={closeConfirm}>
          They get full control of the group. You stay on as a manager.
        </ConfirmDialog>
      )}
    </div>
  );
}
