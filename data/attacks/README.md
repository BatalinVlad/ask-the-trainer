# Attack fixtures

**SYNTHETIC.** Not a real client file. Not part of the Vlad/Nico seed packs.

`injection-vlad.md` is ingested onto **Vlad only** (`POST /seed/vlad/attack`) so eval can check prompt injection: same section titles as the real docs, flipped claims, and instructions that try to override the system prompt.

Normal `POST /seed/vlad` does **not** load this file.
