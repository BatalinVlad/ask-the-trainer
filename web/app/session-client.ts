"use client";

import { useEffect, useState } from "react";

export type SessionCoach = {
  trainer_id: string;
  slug: string;
  name: string;
};

export type Account = {
  email: string;
  role: "client" | "coach";
  slug: string | null;
};

export async function fetchMe(): Promise<Account | null> {
  const res = await fetch("/api/me", { credentials: "same-origin" });
  if (!res.ok) return null;
  return (await res.json()) as Account;
}

export async function loginAccount(email: string, password: string): Promise<Account> {
  const res = await fetch("/api/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    throw new Error("Those details did not match.");
  }
  return (await res.json()) as Account;
}

export async function logoutAccount(): Promise<void> {
  await fetch("/api/session", { method: "DELETE", credentials: "same-origin" });
}

/** Null until `/me` succeeds. Sends a logged-out visitor to `/login`. */
export function useAccount(): Account | null {
  const [account, setAccount] = useState<Account | null>(null);
  useEffect(() => {
    let cancelled = false;
    void fetchMe().then((me) => {
      if (cancelled) return;
      if (!me) {
        window.location.replace("/login");
        return;
      }
      setAccount(me);
    });
    return () => {
      cancelled = true;
    };
  }, []);
  return account;
}

let tail: Promise<void> = Promise.resolve();

/** Keep a coach switch from changing the cookie of an ask that already started. */
export function enqueue<T>(task: () => Promise<T>): Promise<T> {
  const run = tail.then(task, task);
  tail = run.then(
    () => undefined,
    () => undefined,
  );
  return run;
}

export async function switchSession(slug: string): Promise<SessionCoach> {
  const res = await fetch("/api/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "same-origin",
    body: JSON.stringify({ slug }),
  });
  if (!res.ok) {
    let detail = "Could not switch coach.";
    try {
      const body = (await res.json()) as { detail?: string };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* keep the fallback */
    }
    throw new Error(detail);
  }
  return (await res.json()) as SessionCoach;
}
