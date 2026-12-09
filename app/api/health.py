"""Health and project status endpoints (JSON + HTML UI)."""

from __future__ import annotations

import html
import os
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import func, text

from app.config import get_config
from app.core.state import SessionStatus
from app.database import SessionLocal, engine
from app.models import ExperimentSession
from app.services.websocket_manager import ws_manager

router = APIRouter(tags=["health"])

STARTED_AT = time.time()
APP_VERSION = "1.0.0"


def _uptime_seconds() -> int:
    return max(0, int(time.time() - STARTED_AT))


def _format_uptime(seconds: int) -> str:
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def _check_database() -> dict[str, Any]:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True, "label": "Connected", "detail": "PostgreSQL responding"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "label": "Unavailable", "detail": str(exc)[:160]}


def _session_counts() -> dict[str, int]:
    counts = {status.value: 0 for status in SessionStatus}
    total = 0
    try:
        db = SessionLocal()
        try:
            rows = (
                db.query(ExperimentSession.status, func.count(ExperimentSession.id))
                .group_by(ExperimentSession.status)
                .all()
            )
            for status, count in rows:
                counts[str(status)] = int(count)
                total += int(count)
        finally:
            db.close()
    except Exception:  # noqa: BLE001
        return {"total": -1, **{s.value: 0 for s in SessionStatus}}
    return {"total": total, **counts}


def collect_status(request: Request) -> dict[str, Any]:
    config = get_config()
    database = _check_database()
    sessions = _session_counts()
    ws_clients = ws_manager.connection_count()
    api_ok = True
    overall_ok = database["ok"] and api_ok

    host = request.headers.get("host") or request.url.netloc or "localhost"
    scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "http"
    domain = host.split(":")[0]
    origin = f"{scheme}://{host}"

    return {
        "status": "healthy" if overall_ok else "degraded",
        "ok": overall_ok,
        "service": "Multi-Participant Human-AI Experiment Platform",
        "project": config.experiment.name,
        "version": APP_VERSION,
        "domain": domain,
        "origin": origin,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "uptime_seconds": _uptime_seconds(),
        "uptime": _format_uptime(_uptime_seconds()),
        "checks": {
            "api": {"ok": True, "label": "Online", "detail": "FastAPI process running"},
            "database": database,
            "websocket": {
                "ok": True,
                "label": "Ready",
                "detail": f"{ws_clients} active connection{'s' if ws_clients != 1 else ''}",
            },
        },
        "experiment": {
            "participants_per_session": config.experiment.participants_per_session,
            "discussion_rounds": config.experiment.discussion_rounds,
            "round_duration_seconds": config.experiment.round_duration_seconds,
            "voting_enabled": config.experiment.voting_enabled,
            "human_slots_required": config.human_slot_count,
            "results_transition_seconds": config.experiment.results_transition_seconds,
        },
        "sessions": {
            "total": sessions["total"],
            "waiting": sessions.get(SessionStatus.WAITING.value, 0),
            "discussion": sessions.get(SessionStatus.DISCUSSION.value, 0),
            "voting": sessions.get(SessionStatus.VOTING.value, 0),
            "results": sessions.get(SessionStatus.RESULTS.value, 0),
            "completed": sessions.get(SessionStatus.COMPLETED.value, 0),
        },
        "links": {
            "docs": f"{origin}/docs",
            "openapi": f"{origin}/openapi.json",
            "config": f"{origin}/api/config",
            "health_json": f"{origin}/health",
            "status_ui": f"{origin}/status",
        },
        "environment": os.getenv("APP_ENV", "local"),
    }


def _badge(ok: bool) -> str:
    return "ok" if ok else "bad"


def _render_status_page(data: dict[str, Any]) -> str:
    project = html.escape(str(data["project"]))
    domain = html.escape(str(data["domain"]))
    origin = html.escape(str(data["origin"]))
    status = html.escape(str(data["status"]))
    uptime = html.escape(str(data["uptime"]))
    version = html.escape(str(data["version"]))
    environment = html.escape(str(data["environment"]))
    timestamp = html.escape(str(data["timestamp"]))
    overall_class = "healthy" if data["ok"] else "degraded"

    checks_html = []
    for key, check in data["checks"].items():
        checks_html.append(
            f"""
            <article class="check">
              <div class="check-top">
                <span class="dot {_badge(check['ok'])}"></span>
                <h3>{html.escape(key.replace('_', ' ').title())}</h3>
                <span class="pill {_badge(check['ok'])}">{html.escape(check['label'])}</span>
              </div>
              <p>{html.escape(check['detail'])}</p>
            </article>
            """
        )

    exp = data["experiment"]
    sessions = data["sessions"]
    links = data["links"]

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Status · {project}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    :root {{
      --bg: #f4f5f7;
      --ink: #1b2330;
      --muted: #5b6574;
      --card: #ffffff;
      --line: #e1e5eb;
      --blue: #3a68ad;
      --blue-soft: #e7eef9;
      --ok: #1f7a4d;
      --ok-bg: #e8f6ee;
      --bad: #b4372f;
      --bad-bg: #fdeceb;
      --shadow: 0 18px 50px rgba(27, 35, 48, 0.08);
      --radius: 18px;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      font-family: "IBM Plex Sans", system-ui, sans-serif;
      color: var(--ink);
      background:
        radial-gradient(1200px 500px at 10% -10%, #dfeaf8 0%, transparent 55%),
        radial-gradient(900px 400px at 100% 0%, #eef2f7 0%, transparent 45%),
        var(--bg);
    }}
    .wrap {{
      width: min(980px, calc(100% - 2rem));
      margin: 0 auto;
      padding: 2.5rem 0 3.5rem;
    }}
    .hero {{
      display: grid;
      gap: 1.25rem;
      margin-bottom: 1.5rem;
    }}
    .eyebrow {{
      display: inline-flex;
      align-items: center;
      gap: 0.5rem;
      font-family: "IBM Plex Mono", monospace;
      font-size: 0.75rem;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--blue);
      font-weight: 500;
    }}
    h1 {{
      margin: 0.35rem 0 0;
      font-size: clamp(1.8rem, 4vw, 2.6rem);
      line-height: 1.15;
      letter-spacing: -0.03em;
    }}
    .lede {{
      margin: 0;
      max-width: 42rem;
      color: var(--muted);
      line-height: 1.6;
    }}
    .status-banner {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
      padding: 1.1rem 1.25rem;
      border: 1px solid var(--line);
      border-radius: var(--radius);
      background: var(--card);
      box-shadow: var(--shadow);
    }}
    .status-banner.healthy {{ border-color: #c9e8d6; background: linear-gradient(180deg, #fff, #f7fcf9); }}
    .status-banner.degraded {{ border-color: #f3c7c4; background: linear-gradient(180deg, #fff, #fff7f6); }}
    .status-main {{
      display: flex;
      align-items: center;
      gap: 0.85rem;
    }}
    .pulse {{
      width: 14px;
      height: 14px;
      border-radius: 999px;
      background: var(--ok);
      box-shadow: 0 0 0 0 rgba(31, 122, 77, 0.45);
      animation: pulse 2s infinite;
    }}
    .degraded .pulse {{
      background: var(--bad);
      box-shadow: 0 0 0 0 rgba(180, 55, 47, 0.45);
    }}
    @keyframes pulse {{
      0% {{ box-shadow: 0 0 0 0 rgba(31, 122, 77, 0.45); }}
      70% {{ box-shadow: 0 0 0 12px rgba(31, 122, 77, 0); }}
      100% {{ box-shadow: 0 0 0 0 rgba(31, 122, 77, 0); }}
    }}
    .status-label {{
      font-size: 1.05rem;
      font-weight: 600;
      text-transform: capitalize;
    }}
    .meta {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.55rem;
    }}
    .chip {{
      font-family: "IBM Plex Mono", monospace;
      font-size: 0.78rem;
      padding: 0.35rem 0.65rem;
      border-radius: 999px;
      background: var(--blue-soft);
      color: #2b5290;
      border: 1px solid #d3e0f3;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(12, 1fr);
      gap: 1rem;
      margin-top: 1rem;
    }}
    .card {{
      grid-column: span 12;
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: var(--radius);
      padding: 1.2rem 1.25rem;
      box-shadow: var(--shadow);
    }}
    @media (min-width: 760px) {{
      .card.span-5 {{ grid-column: span 5; }}
      .card.span-7 {{ grid-column: span 7; }}
      .card.span-4 {{ grid-column: span 4; }}
      .card.span-8 {{ grid-column: span 8; }}
    }}
    .card h2 {{
      margin: 0 0 0.9rem;
      font-size: 0.92rem;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      color: var(--muted);
      font-weight: 600;
    }}
    .domain {{
      font-family: "IBM Plex Mono", monospace;
      font-size: 1.35rem;
      font-weight: 500;
      word-break: break-all;
    }}
    .domain a {{
      color: var(--blue);
      text-decoration: none;
    }}
    .domain a:hover {{ text-decoration: underline; }}
    .kv {{
      display: grid;
      gap: 0.7rem;
    }}
    .kv-row {{
      display: flex;
      justify-content: space-between;
      gap: 1rem;
      padding-bottom: 0.65rem;
      border-bottom: 1px solid var(--line);
      font-size: 0.95rem;
    }}
    .kv-row:last-child {{ border-bottom: 0; padding-bottom: 0; }}
    .kv-row span {{ color: var(--muted); }}
    .kv-row strong {{ font-weight: 600; text-align: right; }}
    .checks {{
      display: grid;
      gap: 0.75rem;
    }}
    .check {{
      padding: 0.85rem 0.95rem;
      border: 1px solid var(--line);
      border-radius: 14px;
      background: #fbfcfd;
    }}
    .check-top {{
      display: flex;
      align-items: center;
      gap: 0.55rem;
      margin-bottom: 0.35rem;
    }}
    .check h3 {{
      margin: 0;
      flex: 1;
      font-size: 0.95rem;
    }}
    .check p {{
      margin: 0;
      color: var(--muted);
      font-size: 0.88rem;
      line-height: 1.45;
    }}
    .dot {{
      width: 9px;
      height: 9px;
      border-radius: 999px;
      background: var(--ok);
    }}
    .dot.bad {{ background: var(--bad); }}
    .pill {{
      font-family: "IBM Plex Mono", monospace;
      font-size: 0.72rem;
      padding: 0.22rem 0.5rem;
      border-radius: 999px;
      background: var(--ok-bg);
      color: var(--ok);
    }}
    .pill.bad {{
      background: var(--bad-bg);
      color: var(--bad);
    }}
    .stats {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 0.7rem;
    }}
    @media (max-width: 640px) {{
      .stats {{ grid-template-columns: repeat(2, 1fr); }}
    }}
    .stat {{
      padding: 0.85rem;
      border-radius: 14px;
      background: linear-gradient(180deg, #f8fafc, #f3f6fa);
      border: 1px solid var(--line);
    }}
    .stat b {{
      display: block;
      font-size: 1.35rem;
      letter-spacing: -0.03em;
    }}
    .stat span {{
      color: var(--muted);
      font-size: 0.78rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }}
    .links {{
      display: flex;
      flex-wrap: wrap;
      gap: 0.6rem;
    }}
    .links a {{
      display: inline-flex;
      align-items: center;
      padding: 0.55rem 0.85rem;
      border-radius: 999px;
      border: 1px solid var(--line);
      color: var(--ink);
      text-decoration: none;
      font-size: 0.9rem;
      background: #fff;
      transition: border-color 0.15s ease, background 0.15s ease;
    }}
    .links a:hover {{
      border-color: #b7c8e3;
      background: var(--blue-soft);
      color: #2b5290;
    }}
    footer {{
      margin-top: 1.4rem;
      color: var(--muted);
      font-size: 0.82rem;
      display: flex;
      justify-content: space-between;
      gap: 1rem;
      flex-wrap: wrap;
    }}
  </style>
</head>
<body>
  <main class="wrap">
    <section class="hero">
      <div>
        <div class="eyebrow">Platform health</div>
        <h1>{project}</h1>
        <p class="lede">
          Live service status for the multi-participant group decision experiment.
          Domain, infrastructure checks, and current project activity — without exposing participant types.
        </p>
      </div>
      <div class="status-banner {overall_class}">
        <div class="status-main">
          <span class="pulse" aria-hidden="true"></span>
          <div>
            <div class="status-label">{status}</div>
            <div style="color:var(--muted);font-size:0.88rem">All core systems reporting</div>
          </div>
        </div>
        <div class="meta">
          <span class="chip">v{version}</span>
          <span class="chip">{environment}</span>
          <span class="chip">up {uptime}</span>
        </div>
      </div>
    </section>

    <section class="grid">
      <article class="card span-5">
        <h2>Domain</h2>
        <div class="domain"><a href="{origin}">{domain}</a></div>
        <div class="kv" style="margin-top:1rem">
          <div class="kv-row"><span>Origin</span><strong>{origin}</strong></div>
          <div class="kv-row"><span>Checked at (UTC)</span><strong>{timestamp}</strong></div>
        </div>
      </article>

      <article class="card span-7">
        <h2>Service checks</h2>
        <div class="checks">
          {''.join(checks_html)}
        </div>
      </article>

      <article class="card span-8">
        <h2>Experiment configuration</h2>
        <div class="stats">
          <div class="stat"><b>{exp['participants_per_session']}</b><span>Players / session</span></div>
          <div class="stat"><b>{exp['discussion_rounds']}</b><span>Discussion rounds</span></div>
          <div class="stat"><b>{exp['round_duration_seconds']}s</b><span>Round duration</span></div>
          <div class="stat"><b>{exp['human_slots_required']}</b><span>Human slots</span></div>
          <div class="stat"><b>{"On" if exp['voting_enabled'] else "Off"}</b><span>Voting</span></div>
          <div class="stat"><b>{exp['results_transition_seconds']}s</b><span>Results pause</span></div>
        </div>
      </article>

      <article class="card span-4">
        <h2>Session activity</h2>
        <div class="kv">
          <div class="kv-row"><span>Total</span><strong>{sessions['total']}</strong></div>
          <div class="kv-row"><span>Waiting</span><strong>{sessions['waiting']}</strong></div>
          <div class="kv-row"><span>Discussion</span><strong>{sessions['discussion']}</strong></div>
          <div class="kv-row"><span>Voting</span><strong>{sessions['voting']}</strong></div>
          <div class="kv-row"><span>Results</span><strong>{sessions['results']}</strong></div>
          <div class="kv-row"><span>Completed</span><strong>{sessions['completed']}</strong></div>
        </div>
      </article>

      <article class="card">
        <h2>Quick links</h2>
        <div class="links">
          <a href="{html.escape(links['docs'])}">API docs</a>
          <a href="{html.escape(links['health_json'])}">Health JSON</a>
          <a href="{html.escape(links['config'])}">Public config</a>
          <a href="{html.escape(links['openapi'])}">OpenAPI</a>
        </div>
      </article>
    </section>

    <footer>
      <span>MPIB · Center for Humans and Machines · Group Decision Experiment</span>
      <span>Auto-refreshes every 15s</span>
    </footer>
  </main>
  <script>
    setTimeout(function () {{ window.location.reload(); }}, 15000);
  </script>
</body>
</html>
"""


@router.get("/health")
def health_json(request: Request) -> JSONResponse:
    """Machine-readable health probe for load balancers and monitoring."""
    data = collect_status(request)
    code = 200 if data["ok"] else 503
    return JSONResponse(
        status_code=code,
        content={
            "status": "ok" if data["ok"] else "degraded",
            "project": data["project"],
            "domain": data["domain"],
            "version": data["version"],
            "uptime": data["uptime"],
            "checks": {
                name: {"ok": check["ok"], "label": check["label"]}
                for name, check in data["checks"].items()
            },
            "sessions": data["sessions"],
            "ui": data["links"]["status_ui"],
        },
    )


@router.get("/status", response_class=HTMLResponse)
@router.get("/health/ui", response_class=HTMLResponse)
def health_ui(request: Request) -> HTMLResponse:
    """Human-facing status page with domain and project health."""
    data = collect_status(request)
    code = 200 if data["ok"] else 503
    return HTMLResponse(content=_render_status_page(data), status_code=code)
