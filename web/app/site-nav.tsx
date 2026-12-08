"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Ask" },
  { href: "/admin", label: "Admin" },
];

export function SiteNav() {
  const path = usePathname();
  return (
    <nav className="flex items-center gap-4 border-b border-line px-5 py-2">
      <p className="font-mono text-[11px] uppercase tracking-widest text-muted">
        Ask the Trainer
      </p>
      {LINKS.map((link) => {
        const active = path === link.href;
        return (
          <Link
            key={link.href}
            href={link.href}
            className={`font-mono text-xs ${
              active ? "text-accent" : "text-muted hover:text-foreground"
            }`}
          >
            {link.label}
          </Link>
        );
      })}
    </nav>
  );
}
