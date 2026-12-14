// Coaching groups API (see backend/README.md → "Coaching groups API").

export type AuthFetch = <T>(path: string, init?: RequestInit) => Promise<T>;

export type GroupFormat = "individual" | "group";
export type GroupRole = "owner" | "manager" | "member";

export type UserSummary = {
  public_code: string;
  first_name: string;
  last_name: string;
};

export type GroupCard = {
  public_code: string;
  name: string;
  description: string | null;
  format: GroupFormat;
  owner: UserSummary;
};

export type DiscoveryCard = GroupCard & { can_join: boolean };

export type GroupPermissions = {
  can_edit: boolean;
  can_rotate_password: boolean;
  can_invite: boolean;
  can_manage_members: boolean;
  can_delegate: boolean;
  can_transfer_ownership: boolean;
  can_archive: boolean;
  can_leave: boolean;
  can_send_message: boolean;
};

export type GroupDetail = GroupCard & {
  role: GroupRole;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
  permissions: GroupPermissions;
};

export type MemberRow = {
  user: UserSummary;
  role: GroupRole;
  joined_at: string;
  permissions: {
    can_remove: boolean;
    can_grant_manager: boolean;
    can_revoke_manager: boolean;
    can_transfer_ownership: boolean;
  };
};

export type Page<T> = { items: T[]; limit: number; offset: number; has_more: boolean };

export type InviteState = "pending" | "accepted" | "declined" | "revoked" | "expired";

export type GroupInvite = {
  id: number;
  group: { public_code: string; name: string; format: GroupFormat };
  sender: UserSummary;
  recipient: UserSummary;
  state: InviteState;
  created_at: string;
  expires_at: string;
  resolved_at: string | null;
};

export type ChatMessage = {
  id: number;
  created_at: string;
  body: string;
  author: UserSummary;
};

export type ChatPage = { items: ChatMessage[]; limit: number; has_more: boolean };

export const FORMAT_LABEL: Record<GroupFormat, string> = {
  individual: "1-on-1",
  group: "Group",
};

export const ROLE_LABEL: Record<GroupRole, string> = {
  owner: "Owner",
  manager: "Manager",
  member: "Member",
};

export const USER_CODE = /^usr_[0-9a-f]{32}$/;
export const GROUP_CODE = /^grp_[0-9a-f]{32}$/;

/** Codes are case-insensitive and may be pasted with spaces around them. */
export function normalizeCode(value: string): string {
  return value.trim().toLowerCase();
}

export function fullName(u: UserSummary): string {
  return `${u.first_name} ${u.last_name}`;
}

const enc = encodeURIComponent;

// ---------- Groups ----------

/** Loads every page of My Groups (a user is rarely in more than a few dozen groups). */
export async function listMyGroups(api: AuthFetch): Promise<GroupDetail[]> {
  const all: GroupDetail[] = [];
  for (let offset = 0; offset < 1000; offset += 100) {
    const page = await api<Page<GroupDetail>>(`/api/v1/users/me/groups?limit=100&offset=${offset}`);
    all.push(...page.items);
    if (!page.has_more) break;
  }
  return all;
}

export const searchGroups = (api: AuthFetch, code: string) =>
  api<Page<DiscoveryCard>>(`/api/v1/groups/search?code=${enc(normalizeCode(code))}&limit=50`);

export const getGroup = (api: AuthFetch, code: string) =>
  api<GroupDetail>(`/api/v1/groups/${enc(code)}`);

export const createGroup = (
  api: AuthFetch,
  body: { name: string; description: string | null; format: GroupFormat; password: string },
) => api<GroupDetail>("/api/v1/groups", { method: "POST", body: JSON.stringify(body) });

export const updateGroup = (
  api: AuthFetch,
  code: string,
  body: Partial<{ name: string; description: string | null; password: string }>,
) => api<GroupDetail>(`/api/v1/groups/${enc(code)}`, { method: "PATCH", body: JSON.stringify(body) });

export const joinGroup = (api: AuthFetch, code: string, password: string) =>
  api<GroupDetail>(`/api/v1/groups/${enc(code)}/join`, {
    method: "POST",
    body: JSON.stringify({ password }),
  });

export const leaveGroup = (api: AuthFetch, code: string) =>
  api<void>(`/api/v1/groups/${enc(code)}/leave`, { method: "POST" });

export const archiveGroup = (api: AuthFetch, code: string) =>
  api<GroupDetail>(`/api/v1/groups/${enc(code)}/archive`, { method: "POST" });

// ---------- Members ----------

export async function listMembers(api: AuthFetch, code: string): Promise<MemberRow[]> {
  const all: MemberRow[] = [];
  for (let offset = 0; offset < 2000; offset += 100) {
    const page = await api<Page<MemberRow>>(
      `/api/v1/groups/${enc(code)}/members?limit=100&offset=${offset}`,
    );
    all.push(...page.items);
    if (!page.has_more) break;
  }
  return all;
}

export const setManager = (api: AuthFetch, code: string, userCode: string, isManager: boolean) =>
  api<MemberRow>(`/api/v1/groups/${enc(code)}/members/${enc(userCode)}`, {
    method: "PATCH",
    body: JSON.stringify({ is_manager: isManager }),
  });

export const removeMember = (api: AuthFetch, code: string, userCode: string) =>
  api<void>(`/api/v1/groups/${enc(code)}/members/${enc(userCode)}`, { method: "DELETE" });

export const transferOwnership = (api: AuthFetch, code: string, userCode: string) =>
  api<GroupDetail>(`/api/v1/groups/${enc(code)}/transfer-ownership`, {
    method: "POST",
    body: JSON.stringify({ user_code: userCode }),
  });

// ---------- Invites ----------

export const inviteUser = (api: AuthFetch, code: string, userCode: string) =>
  api<GroupInvite>(`/api/v1/groups/${enc(code)}/invites`, {
    method: "POST",
    body: JSON.stringify({ user_code: normalizeCode(userCode) }),
  });

export const listGroupInvites = (api: AuthFetch, code: string) =>
  api<Page<GroupInvite>>(`/api/v1/groups/${enc(code)}/invites?limit=50`);

export const listMyInvites = (api: AuthFetch) =>
  api<Page<GroupInvite>>("/api/v1/users/me/group-invites?limit=50");

export const acceptInvite = (api: AuthFetch, id: number) =>
  api<GroupDetail>(`/api/v1/group-invites/${id}/accept`, { method: "POST" });

export const declineInvite = (api: AuthFetch, id: number) =>
  api<GroupInvite>(`/api/v1/group-invites/${id}/decline`, { method: "POST" });

export const revokeInvite = (api: AuthFetch, id: number) =>
  api<void>(`/api/v1/group-invites/${id}`, { method: "DELETE" });

// ---------- Chat ----------

export const latestMessages = (api: AuthFetch, code: string) =>
  api<ChatPage>(`/api/v1/groups/${enc(code)}/messages?limit=30`);

export const olderMessages = (api: AuthFetch, code: string, beforeId: number) =>
  api<ChatPage>(`/api/v1/groups/${enc(code)}/messages?limit=30&before_id=${beforeId}`);

export const newerMessages = (api: AuthFetch, code: string, afterId: number) =>
  api<ChatPage>(`/api/v1/groups/${enc(code)}/messages?limit=100&after_id=${afterId}`);

export const sendMessage = (api: AuthFetch, code: string, body: string) =>
  api<ChatMessage>(`/api/v1/groups/${enc(code)}/messages`, {
    method: "POST",
    body: JSON.stringify({ body }),
  });
