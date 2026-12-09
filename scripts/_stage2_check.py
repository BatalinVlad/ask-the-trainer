import http.cookiejar
import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"
_jar = http.cookiejar.CookieJar()
_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_jar))


def call(method: str, path: str, body: dict | None = None, timeout: int = 180) -> dict:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with _opener.open(req, timeout=timeout) as res:
            raw = res.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"{method} {path} -> {exc.code}: {detail}") from exc


health = call("GET", "/health")
print("stage", health.get("stage"), "style_points", health.get("style_points"))

print("seeding...")
call("POST", "/login", {"email": "vlad@ask.local", "password": "ask-the-trainer"})
call("POST", "/session", {"slug": "vlad"})
seed = call("POST", "/seed")
print("chunks", (seed.get("ingest") or {}).get("chunk_count"))
print("style", (seed.get("style_examples") or {}).get("example_count"))

health = call("GET", "/health")
print("after seed style_points", health.get("style_points"))

trainers = call("GET", "/trainers")
vlad = next(t for t in trainers if t["slug"] == "vlad")
call("POST", "/session", {"slug": "vlad"})
asked = call(
    "POST",
    "/ask",
    {"trainer_id": vlad["id"], "question": "Is fasted cardio good for fat loss?"},
)
trace = asked.get("trace") or {}
print("answer", asked.get("answer")[:180] if asked.get("answer") else None)
print("reason", trace.get("reason"), "voice_walled", trace.get("voice_walled"))
print("cite_headings", [c.get("heading_path") for c in asked.get("citations") or []])
print("style_qs", [e.get("question") for e in trace.get("style_examples") or []])
cites_blob = json.dumps(asked.get("citations") or [])
print("style_leaked_into_citations", "question" in cites_blob and "fasted squats" in cites_blob.lower())
