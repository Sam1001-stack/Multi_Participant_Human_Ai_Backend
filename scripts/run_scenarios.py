"""
End-to-end validation of Scenarios A/B/C against a running FastAPI backend.

Requires:
  ALLOW_CONFIG_RELOAD=true on the backend
  Backend at BASE_URL (default http://127.0.0.1:8000)
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any

try:
    from websocket import create_connection
except ImportError:
    import subprocess

    subprocess.check_call([sys.executable, "-m", "pip", "install", "websocket-client"])
    from websocket import create_connection

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def req(method: str, path: str, body: dict | None = None) -> Any:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        f"{BASE}{path}",
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode()
        raise RuntimeError(f"{method} {path} -> {exc.code}: {detail}") from exc


def switch(profile: str) -> dict:
    return req("POST", "/api/admin/switch-config", {"profile": profile})


def join(session_id: str | None = None) -> dict:
    body: dict[str, Any] = {}
    if session_id:
        body["session_id"] = session_id
    return req("POST", "/api/sessions/join", body)


def get_session(session_id: str, participant_id: str) -> dict:
    return req("GET", f"/api/sessions/{session_id}?participant_id={participant_id}")


def participants(session_id: str) -> list:
    return req("GET", f"/api/sessions/{session_id}/participants")


def post_message(session_id: str, participant_id: str, content: str) -> dict:
    return req(
        "POST",
        f"/api/sessions/{session_id}/messages",
        {"participant_id": participant_id, "content": content},
    )


def vote(session_id: str, participant_id: str, round_number: int, candidate_id: str) -> dict:
    return req(
        "POST",
        f"/api/sessions/{session_id}/vote",
        {
            "participant_id": participant_id,
            "round_number": round_number,
            "candidate_id": candidate_id,
        },
    )


def results(session_id: str) -> dict:
    return req("GET", f"/api/sessions/{session_id}/results")


FORBIDDEN_KEYS = {"participant_type", "is_ai", "is_human", "agent_type", "role_type"}


def assert_no_type_leak(payload: Any, path: str = "$") -> None:
    if isinstance(payload, dict):
        for key, value in payload.items():
            if key in FORBIDDEN_KEYS:
                raise AssertionError(f"Type leak at {path}.{key}={value}")
            assert_no_type_leak(value, f"{path}.{key}")
    elif isinstance(payload, list):
        for i, item in enumerate(payload):
            assert_no_type_leak(item, f"{path}[{i}]")


def wait_until(predicate, timeout: float = 40.0, interval: float = 0.4, label: str = "condition"):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise TimeoutError(f"Timed out waiting for {label}. Last={last!r}")


def open_ws(session_id: str, participant_id: str):
    ws_url = BASE.replace("http", "ws") + f"/ws/{session_id}/{participant_id}"
    ws = create_connection(ws_url, timeout=10)
    ws.settimeout(2)
    # Drain initial sync frames.
    try:
        while True:
            ws.recv()
    except Exception:
        pass
    return ws


def pick_other(me: dict, people: list[dict]) -> str:
    for person in people:
        if person["id"] != me["participant_id"]:
            return person["id"]
    raise RuntimeError("No candidate to vote for")


def session_snapshot(humans: list[dict]) -> dict:
    return get_session(humans[0]["session_id"], humans[0]["participant_id"])


def wait_for_round_phase(humans: list[dict], round_number: int, phases: set[str], label: str) -> dict:
    def pred():
        snap = session_snapshot(humans)
        if snap["current_round"] != round_number:
            return False
        if snap["status"] not in phases:
            return False
        return snap

    return wait_until(pred, timeout=60.0, label=label)


def run_human_discussion_and_votes(humans: list[dict], rounds: int = 2) -> dict:
    session_id = humans[0]["session_id"]
    sockets = [open_ws(h["session_id"], h["participant_id"]) for h in humans]

    final = None
    for round_number in range(1, rounds + 1):
        snap = wait_for_round_phase(
            humans,
            round_number,
            {"DISCUSSION", "VOTING"},
            f"discussion/voting round {round_number}",
        )

        if snap["status"] == "DISCUSSION":
            for index, human in enumerate(humans):
                try:
                    post_message(
                        session_id,
                        human["participant_id"],
                        f"Human note from {human['display_name']} in round {round_number} ({index})",
                    )
                except RuntimeError as exc:
                    # Round may end mid-send; continue to voting wait.
                    if "DISCUSSION" not in str(exc) and "discussion" not in str(exc).lower():
                        raise

            snap = wait_for_round_phase(
                humans, round_number, {"VOTING"}, f"voting round {round_number}"
            )

        people = snap["participants"]
        assert_no_type_leak(snap)
        assert len(people) == 3, f"Expected 3 visible players, got {len(people)}"

        for human in humans:
            candidate = pick_other(human, people)
            try:
                vote(session_id, human["participant_id"], round_number, candidate)
            except RuntimeError as exc:
                if "already voted" not in str(exc).lower():
                    raise

        if round_number < rounds:
            wait_until(
                lambda: session_snapshot(humans)["status"] in {"RESULTS", "DISCUSSION"}
                or session_snapshot(humans)["current_round"] > round_number,
                label="results or next discussion",
            )
        else:
            final = wait_until(
                lambda: (
                    session_snapshot(humans)["status"] == "COMPLETED" and results(session_id)
                ),
                timeout=60.0,
                label="completed results",
            )

    for socket in sockets:
        try:
            socket.close()
        except Exception:
            pass

    assert final is not None
    assert_no_type_leak(final)
    assert final.get("decision_maker_display_name"), "Missing final decision maker"
    assert len(final.get("rounds") or []) == rounds
    return final


def scenario_a() -> None:
    print("=== Scenario A: 3 Humans ===")
    cfg = switch("three_humans")
    assert cfg["human_slots_required"] == 3
    first = join()
    session_id = first["session_id"]
    waiting = get_session(session_id, first["participant_id"])
    assert waiting["status"] == "WAITING"
    assert waiting["human_slots_filled"] == 1
    # AI must not appear during waiting.
    assert len(waiting["participants"]) == 1
    assert_no_type_leak(waiting)

    second = join(session_id)
    waiting2 = get_session(session_id, first["participant_id"])
    assert waiting2["human_slots_filled"] == 2
    assert waiting2["status"] == "WAITING"

    third = join(session_id)
    humans = [first, second, third]
    wait_until(
        lambda: get_session(session_id, first["participant_id"])["status"] == "DISCUSSION",
        label="start after third human",
    )
    # Reconnect check: reopen WS for first human (must not wipe participation).
    ws = open_ws(session_id, first["participant_id"])
    ws.close()
    again = get_session(session_id, first["participant_id"])
    assert again["status"] in {"DISCUSSION", "VOTING", "RESULTS", "COMPLETED"}

    final = run_human_discussion_and_votes(humans)
    print("  PASS Scenario A — decision maker:", final["decision_maker_display_name"])


def scenario_b() -> None:
    print("=== Scenario B: 2 Humans + 1 AI ===")
    cfg = switch("two_humans_one_ai")
    assert cfg["human_slots_required"] == 2
    first = join()
    session_id = first["session_id"]
    waiting = get_session(session_id, first["participant_id"])
    assert waiting["status"] == "WAITING"
    assert waiting["human_slots_filled"] == 1
    # AI allocated internally but hidden while waiting.
    assert len(waiting["participants"]) == 1

    second = join(session_id)
    humans = [first, second]
    wait_until(
        lambda: get_session(session_id, first["participant_id"])["status"] == "DISCUSSION",
        label="start after second human",
    )
    started = get_session(session_id, first["participant_id"])
    assert len(started["participants"]) == 3
    assert_no_type_leak(started)

    final = run_human_discussion_and_votes(humans)
    print("  PASS Scenario B — decision maker:", final["decision_maker_display_name"])


def scenario_c() -> None:
    print("=== Scenario C: 1 Human + 2 AI ===")
    cfg = switch("one_human_two_ai")
    assert cfg["human_slots_required"] == 1
    human = join()
    session_id = human["session_id"]
    wait_until(
        lambda: get_session(session_id, human["participant_id"])["status"] == "DISCUSSION",
        label="start after single human",
    )
    started = get_session(session_id, human["participant_id"])
    assert len(started["participants"]) == 3
    assert_no_type_leak(started)

    final = run_human_discussion_and_votes([human])
    print("  PASS Scenario C — decision maker:", final["decision_maker_display_name"])


def main() -> int:
    health = req("GET", "/health")
    assert health.get("status") == "ok"
    print(f"Backend OK at {BASE}")

    scenario_a()
    scenario_b()
    scenario_c()
    # Leave demo-friendly profile active.
    switch("one_human_two_ai")
    print("\nALL SCENARIOS PASSED")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print("FAILED:", exc, file=sys.stderr)
        raise SystemExit(1)
