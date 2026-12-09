import json
import urllib.request

try:
    from websocket import create_connection
except ImportError:
    import subprocess, sys

    subprocess.check_call([sys.executable, "-m", "pip", "install", "websocket-client"])
    from websocket import create_connection


def post(url: str, body: dict):
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def get(url: str):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


join = post("http://127.0.0.1:8000/api/sessions/join", {})
print("JOIN", join)
sid, pid = join["session_id"], join["participant_id"]

session = get(f"http://127.0.0.1:8000/api/sessions/{sid}?participant_id={pid}")
print(
    "SESSION",
    session["status"],
    "round",
    session.get("current_round"),
    "ends",
    session.get("round_ends_at"),
    "msgs",
    len(session.get("messages") or []),
)

ws = create_connection(f"ws://127.0.0.1:8000/ws/{sid}/{pid}")
events = []
ws.settimeout(2)
try:
    while True:
        events.append(json.loads(ws.recv()))
except Exception:
    pass
print("WS events", [e["type"] for e in events])
for e in events:
    if e["type"] in ("session_state", "round_started"):
        p = e["payload"]
        print(
            e["type"],
            {
                "status": p.get("status"),
                "current_round": p.get("current_round"),
                "round_ends_at": p.get("round_ends_at"),
                "duration_seconds": p.get("duration_seconds"),
                "ends_at": p.get("ends_at"),
                "round_number": p.get("round_number"),
            },
        )

msg = post(
    f"http://127.0.0.1:8000/api/sessions/{sid}/messages",
    {"participant_id": pid, "content": "Hello from integration test"},
)
print("MSG", msg["content"])

ws.settimeout(3)
got = False
try:
    while True:
        ev = json.loads(ws.recv())
        print("WS after msg", ev["type"])
        if ev["type"] == "new_message":
            print("  content", ev["payload"].get("content"))
            got = True
            break
except Exception as ex:
    print("ws wait", ex)

ws.close()
print("OK" if got else "FAIL missing new_message")
