"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { CheckIcon } from "@/components/icons";
import { MembershipCard } from "@/components/membership-card";
import { Banner, Modal, primaryButton, secondaryButton, Skeleton } from "@/components/ui";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { addDays, formatDate, formatMoney, now } from "@/lib/date";
import { useMembership } from "@/lib/membership";
import {
  COACH_PLAN_CODE,
  type CoachPurchase,
  type MembershipType,
  type Payment,
  type PaymentPage,
} from "@/lib/types";

const PAGE_SIZE = 10;

const DEMO_COACH_PLAN: MembershipType = {
  id: 0,
  code: COACH_PLAN_CODE,
  name: "Coach Membership",
  description: "Coach access for 30 days.",
  duration_days: 30,
  price: "3.00",
  currency: "USD",
  max_entries: null,
};

const STATUS_STYLE: Record<Payment["status"], string> = {
  paid: "bg-lime/50",
  pending: "bg-amber-100 text-amber-900",
  failed: "bg-red-100 text-red-800",
  refunded: "bg-canvas text-muted",
};

const METHOD_LABEL: Record<Payment["method"], string> = {
  card: "Card",
  cash: "Cash",
  transfer: "Transfer",
  simulated: "Simulated",
};

type Purchase =
  | { step: "closed" }
  | { step: "confirm"; key: string; paying: boolean; error: string }
  | { step: "done"; receipt: CoachPurchase };

function newKey(): string {
  return crypto.randomUUID();
}

export default function MembershipPage() {
  const { authFetch, isDemo, user, updateUser, refreshUser } = useAuth();
  const membership = useMembership();
  const role = user?.role ?? "client";
  const coachActive = membership.data?.has_active_coach_membership ?? false;

  // ---------- Plans (public catalog) ----------
  const [plans, setPlans] = useState<MembershipType[] | null>(null);
  const [plansError, setPlansError] = useState("");

  useEffect(() => {
    let cancelled = false;
    const load = isDemo
      ? Promise.resolve([DEMO_COACH_PLAN])
      : apiFetch<MembershipType[]>("/api/v1/membership-types");
    load
      .then((list) => {
        if (!cancelled) setPlans(list);
      })
      .catch((err: unknown) => {
        if (!cancelled) setPlansError(err instanceof Error ? err.message : "Could not load plans.");
      });
    return () => {
      cancelled = true;
    };
  }, [isDemo]);

  const coachPlan = plans?.find((p) => p.code === COACH_PLAN_CODE) ?? null;
  // Rows that existed before plan codes were introduced get "legacy-<id>" codes from the
  // migration; they aren't sellable plans, so they stay hidden.
  const otherPlans =
    plans?.filter((p) => p.code !== COACH_PLAN_CODE && !p.code.startsWith("legacy-")) ?? [];

  // ---------- Payment history ----------
  const [payments, setPayments] = useState<Payment[] | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [paymentsError, setPaymentsError] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);
  const [paymentsVersion, setPaymentsVersion] = useState(0);

  const fetchPayments = useCallback(
    (offset: number) =>
      authFetch<PaymentPage>(`/api/v1/users/me/payments?limit=${PAGE_SIZE}&offset=${offset}`),
    [authFetch],
  );

  useEffect(() => {
    if (isDemo) return;
    let cancelled = false;
    fetchPayments(0)
      .then((page) => {
        if (cancelled) return;
        setPayments(page.items);
        setHasMore(page.has_more);
        setPaymentsError("");
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setPaymentsError(err instanceof Error ? err.message : "Could not load payments.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [fetchPayments, isDemo, paymentsVersion]);

  // Demo mode keeps its payments locally.
  const [demoPayments, setDemoPayments] = useState<Payment[]>(() =>
    role === "coach" ? [demoPayment(addDays(now(), -10))] : [],
  );
  const shownPayments = isDemo ? demoPayments : payments;

  async function loadMore() {
    if (!payments) return;
    setLoadingMore(true);
    try {
      const page = await fetchPayments(payments.length);
      setPayments([...payments, ...page.items]);
      setHasMore(page.has_more);
    } catch (err) {
      setPaymentsError(err instanceof Error ? err.message : "Could not load payments.");
    } finally {
      setLoadingMore(false);
    }
  }

  // ---------- Coach purchase ----------
  const [purchase, setPurchase] = useState<Purchase>({ step: "closed" });

  function openPurchase() {
    // One key per purchase attempt; retries after a network error reuse it, so the
    // backend replays the original receipt instead of charging twice.
    setPurchase({ step: "confirm", key: newKey(), paying: false, error: "" });
  }

  const closePurchase = useCallback(() => setPurchase({ step: "closed" }), []);

  async function confirmPurchase() {
    if (purchase.step !== "confirm" || !coachPlan) return;
    const { key } = purchase;
    setPurchase({ step: "confirm", key, paying: true, error: "" });
    try {
      let receipt: CoachPurchase;
      if (isDemo) {
        receipt = demoReceipt(coachPlan);
        setDemoPayments((list) => [
          { ...receipt.payment, membership_id: receipt.membership.id, created_at: receipt.payment.paid_at },
          ...list,
        ]);
        updateUser({ role: "coach" });
      } else {
        receipt = await authFetch<CoachPurchase>("/api/v1/memberships/coach/purchase", {
          method: "POST",
          headers: { "Idempotency-Key": key },
        });
        membership.reload();
        setPaymentsVersion((v) => v + 1);
        await refreshUser().catch(() => undefined);
      }
      setPurchase({ step: "done", receipt });
    } catch (err) {
      const error = err instanceof Error ? err.message : "Payment failed. Please try again.";
      setPurchase({ step: "confirm", key, paying: false, error });
    }
  }

  const activeUntil =
    coachActive && membership.data?.membership?.membership_type.code === COACH_PLAN_CODE
      ? membership.data.membership.expires_at
      : null;

  const coachCta = coachActive
    ? activeUntil
      ? `Active until ${formatDate(activeUntil)}`
      : "Active"
    : role === "coach"
      ? "Renew coach plan"
      : "Become a coach";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-4xl font-extrabold tracking-tight sm:text-5xl">Membership</h1>
        <p className="mt-2 text-lg text-muted">Plans, coach access and your payment history.</p>
      </div>

      {role === "coach" && membership.data && !coachActive && (
        <Banner tone="warn">
          <strong>Your coach plan has ended.</strong> Coach tools are paused, but your account and
          training stay as they are. Renew below whenever you want them back.
        </Banner>
      )}

      <div className="grid gap-6 xl:grid-cols-[1fr_380px]">
        <div className="min-w-0 space-y-6">
          {/* Plans */}
          <section>
            <h2 className="text-2xl font-extrabold tracking-tight">Plans</h2>
            {plansError ? (
              <div className="mt-4">
                <Banner tone="warn">Plans are unavailable right now. {plansError}</Banner>
              </div>
            ) : !plans ? (
              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <Skeleton className="h-80 rounded-3xl" />
                <Skeleton className="h-80 rounded-3xl" />
              </div>
            ) : (
              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <PlanCard
                  name="Member"
                  price="Free"
                  caption="included with every account"
                  badge={!coachActive ? "Current plan" : undefined}
                  features={[
                    "Training calendar and bookings",
                    "Workout plan and progress",
                    "Profile and membership status",
                  ]}
                />
                {coachPlan ? (
                  <PlanCard
                    highlight
                    name={coachPlan.name}
                    price={formatMoney(coachPlan.price, coachPlan.currency)}
                    caption={coachPlan.duration_days ? `for ${coachPlan.duration_days} days` : ""}
                    badge={coachActive ? "Current plan" : "For coaches"}
                    features={[
                      "Coach dashboard with your day at a glance",
                      "Schedule and client list",
                      "Coach badge on your profile",
                      "No auto-renewal — buy again when you need it",
                    ]}
                    action={
                      <button
                        type="button"
                        disabled={coachActive || membership.loading}
                        onClick={openPurchase}
                        className="w-full rounded-full bg-lime py-3 text-sm font-bold text-ink transition hover:bg-lime-strong disabled:cursor-default disabled:bg-white/10 disabled:text-white/80"
                      >
                        {coachCta}
                      </button>
                    }
                  />
                ) : (
                  <div className="rounded-3xl border border-dashed border-line p-6 text-sm text-muted">
                    The Coach plan isn&apos;t available at the moment.
                  </div>
                )}
                {otherPlans.map((p) => (
                  <PlanCard
                    key={p.id}
                    name={p.name}
                    price={formatMoney(p.price, p.currency)}
                    caption={p.duration_days ? `for ${p.duration_days} days` : ""}
                    features={p.description ? [p.description] : []}
                    action={
                      <p className="text-center text-sm text-muted">Available at the front desk</p>
                    }
                  />
                ))}
              </div>
            )}
          </section>

          {/* Payment history */}
          <section className="rounded-3xl border border-line bg-surface p-5 sm:p-6">
            <h2 className="text-2xl font-extrabold tracking-tight">Payment history</h2>
            {paymentsError && !shownPayments ? (
              <p className="mt-4 text-sm text-muted">{paymentsError}</p>
            ) : !shownPayments ? (
              <div className="mt-4 space-y-3">
                <Skeleton className="h-10 w-full" />
                <Skeleton className="h-10 w-full" />
              </div>
            ) : shownPayments.length === 0 ? (
              <p className="mt-4 text-sm text-muted">No payments yet.</p>
            ) : (
              <>
                <div className="mt-4 overflow-x-auto">
                  <table className="w-full min-w-[520px] text-left text-sm">
                    <thead className="text-muted">
                      <tr>
                        <th className="pb-3 font-medium">Date</th>
                        <th className="pb-3 font-medium">Description</th>
                        <th className="pb-3 font-medium">Method</th>
                        <th className="pb-3 font-medium">Status</th>
                        <th className="pb-3 text-right font-medium">Amount</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line">
                      {shownPayments.map((p) => (
                        <tr key={p.id}>
                          <td className="py-3 whitespace-nowrap">
                            {formatDate(p.paid_at ?? p.created_at)}
                          </td>
                          <td className="py-3 font-semibold">
                            {p.method === "simulated" ? "Coach plan" : "Membership"}
                            <span className="ml-1 font-normal text-muted">#{p.id}</span>
                          </td>
                          <td className="py-3">{METHOD_LABEL[p.method] ?? p.method}</td>
                          <td className="py-3">
                            <span
                              className={`rounded-full px-3 py-1 text-xs font-bold capitalize ${STATUS_STYLE[p.status] ?? ""}`}
                            >
                              {p.status}
                            </span>
                          </td>
                          <td className="py-3 text-right font-semibold tabular-nums">
                            {formatMoney(p.amount, p.currency)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {hasMore && !isDemo && (
                  <button
                    type="button"
                    onClick={() => void loadMore()}
                    disabled={loadingMore}
                    className={`${secondaryButton} mt-4`}
                  >
                    {loadingMore ? "Loading…" : "Load more"}
                  </button>
                )}
              </>
            )}
          </section>
        </div>

        <aside className="space-y-6">
          <MembershipCard {...membership} showAction={false} />

          <section className="rounded-3xl border border-line bg-surface p-6 text-sm">
            <h2 className="text-xl font-extrabold">Good to know</h2>
            <ul className="mt-4 space-y-3 text-ink/80">
              <li className="flex gap-3">
                <Dot /> Payments are simulated for this project — no money is charged.
              </li>
              <li className="flex gap-3">
                <Dot /> Coach access lasts 30 days and doesn&apos;t renew automatically.
              </li>
              <li className="flex gap-3">
                <Dot /> When it ends, coach tools pause. Your account stays, and you can keep
                training as a member — renew anytime to get them back.
              </li>
            </ul>
          </section>
        </aside>
      </div>

      {/* Purchase dialog */}
      <Modal
        open={purchase.step !== "closed"}
        onClose={closePurchase}
        title={
          purchase.step === "done"
            ? "Payment complete"
            : role === "coach"
              ? "Renew coach plan"
              : "Become a coach"
        }
      >
        {purchase.step === "confirm" && coachPlan && (
          <>
            <dl className="mt-5 divide-y divide-line rounded-2xl bg-canvas px-4 text-sm">
              <Row label="Plan">{coachPlan.name}</Row>
              <Row label="Duration">{coachPlan.duration_days} days</Row>
              <Row label="Access until">
                {formatDate(addDays(now(), coachPlan.duration_days ?? 0).toISOString())}
              </Row>
              <Row label="Total">
                <span className="text-base font-extrabold">
                  {formatMoney(coachPlan.price, coachPlan.currency)}
                </span>
              </Row>
            </dl>
            <p className="mt-4 text-xs text-muted">
              This is a simulated payment — no money will be charged. The plan doesn&apos;t
              renew automatically.
            </p>
            {purchase.error && (
              <p className="mt-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700" role="alert">
                {purchase.error}
              </p>
            )}
            <div className="mt-6 flex justify-end gap-3">
              <button
                type="button"
                onClick={closePurchase}
                disabled={purchase.paying}
                className={secondaryButton}
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void confirmPurchase()}
                disabled={purchase.paying}
                className={primaryButton}
              >
                {purchase.paying
                  ? "Processing…"
                  : `Pay ${formatMoney(coachPlan.price, coachPlan.currency)}`}
              </button>
            </div>
          </>
        )}

        {purchase.step === "done" && (
          <>
            <div className="mt-4 flex items-center gap-3">
              <span className="grid size-10 place-items-center rounded-full bg-lime">
                <CheckIcon width={20} height={20} strokeWidth={3} />
              </span>
              <p className="text-sm text-muted">
                Coach access is active until{" "}
                <strong className="text-ink">{formatDate(purchase.receipt.membership.expires_at)}</strong>.
              </p>
            </div>
            <dl className="mt-5 divide-y divide-line rounded-2xl bg-canvas px-4 text-sm">
              <Row label="Payment">#{purchase.receipt.payment.id}</Row>
              <Row label="Amount">
                {formatMoney(purchase.receipt.payment.amount, purchase.receipt.payment.currency)}
              </Row>
              <Row label="Paid on">{formatDate(purchase.receipt.payment.paid_at)}</Row>
              <Row label="Method">{METHOD_LABEL[purchase.receipt.payment.method]}</Row>
            </dl>
            <div className="mt-6 flex justify-end gap-3">
              <button type="button" onClick={closePurchase} className={secondaryButton}>
                Close
              </button>
              <Link href="/dashboard" className={primaryButton}>
                Open coach dashboard
              </Link>
            </div>
          </>
        )}
      </Modal>
    </div>
  );
}

function PlanCard({
  name,
  price,
  caption,
  badge,
  features,
  action,
  highlight = false,
}: {
  name: string;
  price: string;
  caption: string;
  badge?: string;
  features: string[];
  action?: ReactNode;
  highlight?: boolean;
}) {
  return (
    <div
      className={`flex flex-col rounded-3xl p-6 ${
        highlight ? "bg-night text-white" : "border border-line bg-surface"
      }`}
    >
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-xl font-bold">{name}</h3>
        {badge && (
          <span
            className={`rounded-full px-3 py-1 text-xs font-bold ${
              highlight ? "bg-lime text-ink" : "bg-canvas"
            }`}
          >
            {badge}
          </span>
        )}
      </div>
      <p className="mt-4">
        <span className="text-4xl font-extrabold tracking-tight">{price}</span>
        {caption && (
          <span className={`ml-2 text-sm ${highlight ? "text-white/60" : "text-muted"}`}>
            {caption}
          </span>
        )}
      </p>
      <ul className={`mt-5 flex-1 space-y-2.5 text-sm ${highlight ? "text-white/85" : "text-ink/80"}`}>
        {features.map((f) => (
          <li key={f} className="flex items-start gap-2.5">
            <span
              className={`mt-0.5 grid size-4 shrink-0 place-items-center rounded-full ${
                highlight ? "bg-lime text-ink" : "bg-lime/60"
              }`}
            >
              <CheckIcon width={10} height={10} strokeWidth={3.5} />
            </span>
            {f}
          </li>
        ))}
      </ul>
      {action && <div className="mt-6">{action}</div>}
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between py-3">
      <dt className="text-muted">{label}</dt>
      <dd className="font-semibold">{children}</dd>
    </div>
  );
}

function Dot() {
  return <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-lime-strong" />;
}

function demoPayment(at: Date): Payment {
  return {
    id: 1,
    membership_id: 1,
    amount: "3.00",
    currency: "USD",
    method: "simulated",
    status: "paid",
    paid_at: at.toISOString(),
    created_at: at.toISOString(),
  };
}

function demoReceipt(plan: MembershipType): CoachPurchase {
  const start = now();
  return {
    payment: {
      id: 2,
      amount: plan.price ?? "0.00",
      currency: plan.currency,
      method: "simulated",
      status: "paid",
      paid_at: start.toISOString(),
    },
    membership: {
      id: 2,
      starts_at: start.toISOString(),
      expires_at: addDays(start, plan.duration_days ?? 30).toISOString(),
    },
  };
}
