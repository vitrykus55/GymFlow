import type { Metadata } from "next";

export const metadata: Metadata = { title: "Membership · GymFlow" };

export default function MembershipLayout({ children }: { children: React.ReactNode }) {
  return children;
}
