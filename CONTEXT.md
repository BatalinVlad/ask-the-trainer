# Ask the Trainer — UI context

Two looks. Do not mix them.

| Screen | Route | File | Look |
| --- | --- | --- | --- |
| Login | `/login` | `web/app/login-screen.tsx` | Ask palette. Email, password, four demo accounts. |
| Ask | `/` | `web/app/ask-chat.tsx` | Light chat. No scores, traces, eval ids, or chunk dumps. |
| Debug | `/debug` | `web/app/debug-console.tsx` | Dark trace. Health, gate, RRF, style hits, raw JSON, chunks. |
| Admin | `/admin` | `web/app/admin-console.tsx` | Same dark tokens as Debug. Documents, style card, examples. |

Nav: `web/app/site-nav.tsx`. Ask link is calm (light). Debug and Admin stay dark. Root wrapper is `.theme-ask` on Ask only. `body:has(.theme-ask)` flips the page background.

Shell (`web/app/layout.tsx`): `h-dvh flex flex-col overflow-hidden`. Nav is `shrink-0`. Each page is `min-h-0 flex-1` and scrolls inside itself. Fonts: Geist Sans (`--font-geist-sans`) and Geist Mono (`--font-geist-mono`). Tailwind v4. No component library.

## Cursor

Both rules live in `web/app/globals.css`.

- Anything you can click uses `cursor: pointer`: links, enabled buttons, summaries, labels, and radio or tab roles.
- A disabled button, including Send when the question is empty or the coach is not ready, uses `cursor: not-allowed`.

## Ask palette

Hard-coded on the Ask screen. Not the `:root` tokens.

| Role | Hex | Use |
| --- | --- | --- |
| Page | `#f4f8fc` | Background. Nav is `#f7fbff`. |
| Ink | `#1a2b3c` | Body. Headings `#16324a`. |
| Muted | `#5d7286` | Blurb, coach name. Placeholder `#8aa0b3`. Footer `#8aa0b3`. |
| Line | `#d7e6f4` | Cards, composer, idle coach chip. Hover `#b9d4ea`. |
| Blue | `#3b9ae1` | Send and Load notes. Hover `#2f89cc`. |
| Blue text | `#2b7eb8` | Nav wordmark, source titles. Active Vlad label `#1f6aa5`. |
| Blue wash | `#d7ebfb` / `#e7f3fc` | Vlad avatar. “Notes not loaded” banner. |
| Blue border | `#8ec4ef` / `#d5e6f5` | Active Vlad chip. Vlad answer card. Focus ring `#8ec4ef`. |
| Orange | `#e08a3a` | Eyebrow “Your coach”. Active nav link. Starter hover. |
| Orange wash | `#fff6ee` / `#ffe8d2` / `#fff8f1` | Starters. User bubble. Active Nico chip. |
| Orange text | `#8a4e12` / `#6b3d0c` / `#9a5414` | Starters. User bubble. Active Nico label. |
| Nico avatar | `#ffe4c8` / `#c56a1a` | Initial chip. Answer border `#f3ddc4` / `#f0b27a`. |
| Rae text | `#1d6b45` | Active Rae label. |
| Rae wash | `#f4fbf7` / `#d7f0e4` | Active chip. Avatar. |
| Rae border | `#9dcebb` / `#d5efe3` | Active chip. Answer card. |
| Warn banner | `#fff4e8` / `#9a5b16` | Offline. Inline error text `#c56a1a`. |
| Source label | `#7d93a6` | “From the notes”. Divider `#e7eef5`. |

Vlad reads blue. Nico reads orange. Rae reads green. User speech is always the peach bubble.

## Debug and Admin palette

`:root` in `web/app/globals.css`, used as Tailwind colors (`bg-panel`, `text-muted`, `border-line`, …).

| Token | Hex | Use |
| --- | --- | --- |
| background | `#101214` | Page |
| foreground | `#e8e6e1` | Text |
| panel | `#181b1f` | Cards |
| line | `#2a2f36` | Borders |
| muted | `#9aa3ad` | Secondary, mono labels |
| accent | `#7eb8ff` | Active coach, links, citation summary |
| ok | `#3dcc8a` | Healthy pill, seed note |
| bad | `#e85d5d` | Down pill, attack rows, delete |
| warn | `#e6b84c` | Out-of-scope chips, attack ingest |

`Pill` in `debug-console.tsx` is the only shared status chip: mono, rounded-full, 1.5px dot, `border-ok/40` or `border-bad/40`.

## Type

- Ask: sans. Eyebrow `text-xs font-semibold uppercase tracking-[0.18em]`. H1 `text-2xl font-semibold tracking-tight`. Body `text-sm leading-6` or answer `text-[15px] leading-7`.
- Debug and Admin: labels and chips are `font-mono text-[11px]`. Section titles `text-sm font-medium`.
- Nav wordmark: `text-[11px] uppercase tracking-[0.14em]`. Calm nav uses sans; dark nav uses mono.

## Space and layout

- Ask column: `max-w-3xl`, `px-4 py-5 sm:px-6`, sections `mt-3` / `mt-4`, chip gap `gap-2`.
- Thread: `rounded-3xl border bg-white/70`, `px-3 py-4 sm:px-5`, messages `space-y-4`, bubbles `max-w-[85%]`.
- Composer sticks under the thread. Enter sends. Shift+Enter adds a line.
- Debug and Admin: `gap-4 p-4`, two columns from `lg`. Inner previews scroll (`max-h-64` / `max-h-72`).

## Ask patterns

- Coach switcher is a `radiogroup` of pills. One thread per slug. Switching coaches does not mix messages. The reply is stored on the slug that sent the question.
- Empty thread: one prompt plus starter chips (in-scope questions only, plain language, no eval ids).
- User bubble: right, `rounded-2xl rounded-br-md`, peach.
- Coach bubble: left, 8px initial, white card, `rounded-2xl rounded-tl-md`. Vlad border blue, Nico border peach. While tokens are in flight, three `ask-dot` pulses, then the text streams.
- Notes sit under the answer, after a top border, only when the reply is finished and citations exist. Label “From the notes”. Title is `doc title · last heading segment`. Snippet is three lines, markdown `**` stripped. `[n]` in the answer is a blue superscript. Hide injection filenames; show the heading only.
- A refusal is a normal sentence. No score, no “refused” badge.
- Missing notes: blue banner and a `rounded-full` Load button (`POST /api/seed/{slug}`). Offline copy is one sentence.
- Ask calls `POST /api/ask/stream`. Debug and eval stay on JSON `POST /api/ask`.

## Do not

- Put Debug tokens, health pills, or trace JSON on Ask.
- Restyle Debug or Admin into the light palette.
- Add a fourth coach color. Vlad is blue, Nico is orange, Rae is green, the user is peach.
