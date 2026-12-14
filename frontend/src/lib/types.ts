// Shapes returned by the FastAPI backend (see backend/README.md).

export type UserRole = "client" | "coach";

export type CurrentUser = {
  id: number;
  /** Immutable public code (usr_…) others use to find or invite this user. */
  public_code?: string;
  email: string;
  first_name: string;
  last_name: string;
  role: UserRole;
};

export type UserProfile = CurrentUser & {
  phone: string | null;
  birth_date: string | null; // YYYY-MM-DD
};

export type ProfileUpdate = Partial<{
  email: string;
  first_name: string;
  last_name: string;
  phone: string | null;
  birth_date: string | null;
}>;

export type MembershipStatus = "pending" | "active" | "expired" | "cancelled";

export type MembershipType = {
  id: number;
  code: string;
  name: string;
  description: string | null;
  duration_days: number | null;
  price: string | null;
  currency: string;
  max_entries: number | null;
};

export type UserMembership = {
  id: number;
  status: MembershipStatus;
  starts_at: string;
  expires_at: string;
  membership_type: MembershipType;
};

export type CurrentMembership = {
  membership: UserMembership | null;
  has_active_coach_membership: boolean;
};

export type PaymentMethod = "card" | "cash" | "transfer" | "simulated";
export type PaymentStatus = "pending" | "paid" | "failed" | "refunded";

export type Payment = {
  id: number;
  membership_id: number | null;
  amount: string; // decimal as a JSON string, e.g. "3.00"
  currency: string;
  method: PaymentMethod;
  status: PaymentStatus;
  paid_at: string | null;
  created_at: string;
};

export type PaymentPage = {
  items: Payment[];
  limit: number;
  offset: number;
  has_more: boolean;
};

export type CoachPurchase = {
  payment: Omit<Payment, "membership_id" | "created_at"> & { paid_at: string };
  membership: { id: number; starts_at: string; expires_at: string };
};

export const COACH_PLAN_CODE = "coach";

export const ROLE_LABEL: Record<UserRole, string> = {
  client: "Member",
  coach: "Coach",
};
