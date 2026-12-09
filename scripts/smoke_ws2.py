import json
import traceback
import urllib.request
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


join = post("http://127.0.0.1:8000/api/sessions/join", {})
sid, pid = join["session_id"], join["participant_id"]
print("joined", sid, pid, join["status"])

url = f"ws://127.0.0.1:8000/ws/{sid}/{pid}"
print("connecting", url)
try:
    ws = create_connection(url, timeout=5)
    print("connected", ws.connected, ws.status)
    ws.settimeout(5)
    raw = ws.recv()
    print("first frame", raw[:500])
    ws.close()
except Exception:
    traceback.print_exc()
