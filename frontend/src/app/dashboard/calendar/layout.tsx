import type { Metadata } from "next";

export const metadata: Metadata = { title: "My calendar · GymFlow" };

export default function CalendarLayout({ children }: { children: React.ReactNode }) {
  return children;
}
