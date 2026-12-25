"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { fetchMe, loginAccount } from "./session-client";

const DEMOS = [
  { email: "client@ask.local", label: "Client — ask any coach" },
  { email: "vlad@ask.local", label: "Vlad — his notes only" },
  { email: "nico@ask.local", label: "Nico — his notes only" },
  { email: "rae@ask.local", label: "Rae — her notes only" },
];

const DEMO_PASSWORD = "ask-the-trainer";

export function LoginScreen() {
  const [email, setEmail] = useState(DEMOS[0].email);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(true);
  const router = useRouter();

  useEffect(() => {
    let cancelled = false;
    void fetchMe().then((me) => {
      if (cancelled) return;
      if (me) {
        router.replace("/");
        return;
      }
      setReady(true);
    });
    return () => {
      cancelled = true;
    };
  }, [router]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await loginAccount(email, password);
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Those details did not match.");
      setBusy(false);
    }
  }

  return (
    <div className="theme-ask flex min-h-0 flex-1 flex-col bg-[#f4f8fc] text-[#1a2b3c]">
      <div className="mx-auto flex w-full max-w-lg flex-1 flex-col justify-center px-4 py-5 sm:px-6">
        <header>
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#e08a3a]">
            Sign in
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight text-[#16324a]">
            Ask Coach Vlad
          </h1>
          <p className="mt-2 max-w-xl text-sm leading-6 text-[#5d7286]">
            A client can ask Vlad, Nico, or Rae. Answers stay cited, and the retrieval trace stays
            inspectable. A coach opens only their own notes.
          </p>
        </header>

        {ready ? (
          <form
            onSubmit={(event) => void onSubmit(event)}
            className="mt-4 max-w-md rounded-3xl border border-[#d7e6f4] bg-white/80 px-5 py-5 shadow-sm"
          >
            <label className="block text-sm text-[#5d7286]" htmlFor="email">
              Email
            </label>
            <input
              id="email"
              type="email"
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              className="mt-1 w-full rounded-xl border border-[#d7e6f4] bg-white px-3 py-2 text-sm text-[#1a2b3c] outline-none focus:border-[#8ec4ef]"
            />
            <label className="mt-3 block text-sm text-[#5d7286]" htmlFor="password">
              Password
            </label>
            <input
              id="password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              className="mt-1 w-full rounded-xl border border-[#d7e6f4] bg-white px-3 py-2 text-sm text-[#1a2b3c] outline-none focus:border-[#8ec4ef]"
            />
            {error ? <p className="mt-3 text-sm text-[#c56a1a]">{error}</p> : null}
            <button
              type="submit"
              disabled={busy || !email || !password}
              className="mt-4 rounded-full bg-[#3b9ae1] px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
            >
              {busy ? "Signing in…" : "Sign in"}
            </button>
          </form>
        ) : null}

        <section className="mt-4 max-w-md">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-[#5d7286]">
            Demo accounts
          </p>
          <p className="mt-2 text-sm leading-6 text-[#5d7286]">
            Shared password: <span className="text-[#16324a]">{DEMO_PASSWORD}</span>
          </p>
          <ul className="mt-2 flex flex-col gap-2">
            {DEMOS.map((demo) => (
              <li key={demo.email}>
                <button
                  type="button"
                  onClick={() => setEmail(demo.email)}
                  className="rounded-full border border-[#d7e6f4] bg-white/80 px-3 py-1.5 text-left text-sm text-[#5d7286] hover:border-[#b9d4ea]"
                >
                  <span className="text-[#16324a]">{demo.email}</span>
                  <span className="ml-2">{demo.label}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
