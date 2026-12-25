"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { fetchMe, logoutAccount, type Account } from "./session-client";

const LINKS = [
  { href: "/", label: "Ask" },
  { href: "/debug", label: "Debug" },
  { href: "/admin", label: "Admin" },
];

export function SiteNav() {
  const path = usePathname();
  const router = useRouter();
  const calm = path === "/" || path === "/login";
  const [account, setAccount] = useState<Account | null | undefined>(undefined);

  useEffect(() => {
    let cancelled = false;
    void fetchMe().then((me) => {
      if (!cancelled) setAccount(me);
    });
    return () => {
      cancelled = true;
    };
  }, [path]);

  const links = LINKS.filter((link) => link.href !== "/admin" || account?.role === "coach");

  return (
    <nav
      className={`flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1 border-b px-4 py-2.5 sm:px-5 ${
        calm ? "border-[#d5e4f2] bg-[#f7fbff]" : "border-line bg-background"
      }`}
    >
      <p
        className={`whitespace-nowrap text-[11px] font-semibold uppercase tracking-[0.14em] ${
          calm ? "text-[#2b7eb8]" : "font-mono tracking-widest text-muted"
        }`}
      >
        Ask Coach Vlad
      </p>
      {account
        ? links.map((link) => {
            const active = path === link.href;
            return (
              <Link
                key={link.href}
                href={link.href}
                className={`text-xs ${
                  calm
                    ? active
                      ? "font-semibold text-[#e08a3a]"
                      : "text-[#5d7286] hover:text-[#16324a]"
                    : active
                      ? "font-mono text-accent"
                      : "font-mono text-muted hover:text-foreground"
                }`}
              >
                {link.label}
              </Link>
            );
          })
        : null}
      {account ? (
        <div className="ml-auto flex items-center gap-3">
          <span className={`text-xs ${calm ? "text-[#5d7286]" : "font-mono text-muted"}`}>
            {account.email}
          </span>
          <button
            type="button"
            onClick={() => {
              void logoutAccount().then(() => {
                router.push("/login");
              });
            }}
            className={`text-xs ${
              calm ? "text-[#2b7eb8] hover:text-[#16324a]" : "font-mono text-accent"
            }`}
          >
            Log out
          </button>
        </div>
      ) : null}
    </nav>
  );
}
