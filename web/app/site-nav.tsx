"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Ask" },
  { href: "/debug", label: "Debug" },
  { href: "/admin", label: "Admin" },
];

export function SiteNav() {
  const path = usePathname();
  const calm = path === "/";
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
        Ask the Trainer
      </p>
      {LINKS.map((link) => {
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
      })}
    </nav>
  );
}
