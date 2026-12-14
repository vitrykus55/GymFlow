"use client";

import { useState, type FormEvent } from "react";

import { ErrorText, Field, inputClass, Modal, primaryButton, secondaryButton } from "@/components/ui";
import { ApiError, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import {
  createGroup,
  fullName,
  inviteUser,
  joinGroup,
  normalizeCode,
  updateGroup,
  USER_CODE,
  type DiscoveryCard,
  type GroupDetail,
  type GroupFormat,
  type GroupInvite,
} from "@/lib/groups";

const FORMATS: { value: GroupFormat; title: string; text: string }[] = [
  { value: "individual", title: "1-on-1", text: "You and one person. Personal coaching." },
  { value: "group", title: "Group", text: "Many members, and other coaches can help manage." },
];

export function CreateGroupDialog({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (group: GroupDetail) => void;
}) {
  const { authFetch } = useAuth();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [format, setFormat] = useState<GroupFormat>("group");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSaving(true);
    setErrors({});
    setError("");
    try {
      const group = await createGroup(authFetch, {
        name: name.trim(),
        description: description.trim() || null,
        format,
        password,
      });
      onCreated(group);
    } catch (err) {
      if (err instanceof ApiError && Object.keys(err.fieldErrors).length) setErrors(err.fieldErrors);
      else if (err instanceof ApiError && err.status === 403)
        setError("Creating groups needs an active Coach plan.");
      else setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal open onClose={onClose} title="Create a group">
      <form className="mt-5 space-y-4" onSubmit={submit}>
        <Field
          label="Name"
          required
          maxLength={120}
          autoFocus
          placeholder="e.g. Pull-up practice"
          value={name}
          onChange={(e) => setName(e.target.value)}
          error={errors.name}
        />
        <div>
          <label htmlFor="group-description" className="block text-sm font-semibold">
            Description <span className="font-normal text-muted">(optional)</span>
          </label>
          <textarea
            id="group-description"
            rows={3}
            maxLength={1000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className={`${inputClass} resize-y border-line`}
          />
        </div>
        <fieldset>
          <legend className="text-sm font-semibold">Format</legend>
          <div className="mt-1.5 grid grid-cols-2 gap-3">
            {FORMATS.map((f) => (
              <label
                key={f.value}
                className={`cursor-pointer rounded-2xl p-3 ring-1 transition ${
                  format === f.value ? "bg-lime/40 ring-ink" : "ring-line hover:ring-ink/40"
                }`}
              >
                <input
                  type="radio"
                  name="format"
                  value={f.value}
                  checked={format === f.value}
                  onChange={() => setFormat(f.value)}
                  className="sr-only"
                />
                <span className="block font-bold">{f.title}</span>
                <span className="mt-0.5 block text-xs text-muted">{f.text}</span>
              </label>
            ))}
          </div>
          <p className="mt-1.5 text-xs text-muted">The format can&apos;t be changed later.</p>
        </fieldset>
        <Field
          label="Join password"
          type="password"
          autoComplete="new-password"
          required
          minLength={8}
          maxLength={128}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={errors.password}
          hint="People join with the group code and this password. At least 8 characters."
        />
        <ErrorText>{error}</ErrorText>
        <div className="flex justify-end gap-3 pt-2">
          <button type="button" onClick={onClose} className={secondaryButton}>
            Cancel
          </button>
          <button type="submit" disabled={saving} className={primaryButton}>
            {saving ? "Creating…" : "Create group"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function JoinGroupDialog({
  group,
  onClose,
  onJoined,
}: {
  group: DiscoveryCard;
  onClose: () => void;
  onJoined: (group: GroupDetail) => void;
}) {
  const { authFetch } = useAuth();
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      onJoined(await joinGroup(authFetch, group.public_code, password));
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) setError("That password isn't right.");
      else setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal open onClose={onClose} title={`Join ${group.name}`}>
      <p className="mt-1 text-sm text-muted">
        Ask {group.owner.first_name} for the group password.
      </p>
      <form className="mt-5 space-y-4" onSubmit={submit}>
        <Field
          label="Group password"
          type="password"
          autoComplete="off"
          required
          autoFocus
          minLength={8}
          maxLength={128}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <ErrorText>{error}</ErrorText>
        <div className="flex justify-end gap-3">
          <button type="button" onClick={onClose} className={secondaryButton}>
            Cancel
          </button>
          <button type="submit" disabled={saving} className={primaryButton}>
            {saving ? "Joining…" : "Join group"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function EditGroupDialog({
  group,
  onClose,
  onSaved,
}: {
  group: GroupDetail;
  onClose: () => void;
  onSaved: (group: GroupDetail) => void;
}) {
  const { authFetch } = useAuth();
  const { can_edit: canEdit, can_rotate_password: canRotate } = group.permissions;
  const [name, setName] = useState(group.name);
  const [description, setDescription] = useState(group.description ?? "");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const patch: Partial<{ name: string; description: string | null; password: string }> = {};
    if (canEdit && name.trim() !== group.name) patch.name = name.trim();
    const desc = description.trim() || null;
    if (canEdit && desc !== group.description) patch.description = desc;
    if (canRotate && password) patch.password = password;
    if (Object.keys(patch).length === 0) {
      onClose();
      return;
    }
    setSaving(true);
    setErrors({});
    setError("");
    try {
      onSaved(await updateGroup(authFetch, group.public_code, patch));
    } catch (err) {
      if (err instanceof ApiError && Object.keys(err.fieldErrors).length) setErrors(err.fieldErrors);
      else setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal open onClose={onClose} title="Edit group">
      <form className="mt-5 space-y-4" onSubmit={submit}>
        {canEdit && (
          <>
            <Field
              label="Name"
              required
              maxLength={120}
              value={name}
              onChange={(e) => setName(e.target.value)}
              error={errors.name}
            />
            <div>
              <label htmlFor="edit-group-description" className="block text-sm font-semibold">
                Description
              </label>
              <textarea
                id="edit-group-description"
                rows={3}
                maxLength={1000}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className={`${inputClass} resize-y border-line`}
              />
            </div>
          </>
        )}
        {canRotate && (
          <Field
            label="New join password"
            type="password"
            autoComplete="new-password"
            minLength={8}
            maxLength={128}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={errors.password}
            hint="Leave empty to keep the current one. Members stay in the group."
          />
        )}
        <ErrorText>{error}</ErrorText>
        <div className="flex justify-end gap-3 pt-2">
          <button type="button" onClick={onClose} className={secondaryButton}>
            Cancel
          </button>
          <button type="submit" disabled={saving} className={primaryButton}>
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function InviteDialog({
  groupCode,
  onClose,
  onInvited,
}: {
  groupCode: string;
  onClose: () => void;
  onInvited: (invite: GroupInvite) => void;
}) {
  const { authFetch } = useAuth();
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [sent, setSent] = useState<GroupInvite | null>(null);
  const [saving, setSaving] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const value = normalizeCode(code);
    if (!USER_CODE.test(value)) {
      setError("Paste the person's full code. It starts with usr_ and is shown on their profile.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const invite = await inviteUser(authFetch, groupCode, value);
      setSent(invite);
      setCode("");
      onInvited(invite);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) setError("No one has this code.");
      else setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal open onClose={onClose} title="Invite someone">
      <p className="mt-1 text-sm text-muted">
        They accept from their Groups page, no password needed. Invitations last 7 days.
      </p>
      <form className="mt-5 space-y-4" onSubmit={submit}>
        <Field
          label="Their user code"
          required
          autoFocus
          spellCheck={false}
          autoComplete="off"
          placeholder="usr_…"
          className="font-mono"
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
        {sent && (
          <p className="rounded-xl bg-lime/40 px-4 py-3 text-sm">
            Invitation sent to <b>{fullName(sent.recipient)}</b>.
          </p>
        )}
        <ErrorText>{error}</ErrorText>
        <div className="flex justify-end gap-3">
          <button type="button" onClick={onClose} className={secondaryButton}>
            Done
          </button>
          <button type="submit" disabled={saving || !code.trim()} className={primaryButton}>
            {saving ? "Sending…" : "Send invite"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
