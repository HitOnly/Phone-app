from __future__ import annotations

import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .registry import due_followups, list_cases, search_cases, summary_report


STYLE = """
body{font:15px system-ui;margin:0;background:#f5f6f8;color:#17202a}
header{background:#17202a;color:white;padding:20px 5vw}
main{max-width:1200px;margin:auto;padding:24px}
form{display:flex;gap:8px;margin:18px 0}input,select,button{padding:10px;border:1px solid #bbb;border-radius:6px}
input{flex:1}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}
.card,.case{background:white;border:1px solid #ddd;border-radius:8px;padding:16px;margin:12px 0}
.meta{color:#5d6d7e;font-size:13px}.status{font-weight:700}a{color:#1261a0}table{width:100%;border-collapse:collapse}
th,td{text-align:left;padding:8px;border-bottom:1px solid #ddd}
"""


def esc(value: object) -> str:
    return html.escape(str(value or ""))


def render_case(case: dict[str, object]) -> str:
    submissions = case.get("submissions", [])
    if isinstance(submissions, list) and submissions:
        latest = submissions[0]
        submission = (
            f"{esc(latest.get('method'))} · {esc(latest.get('external_reference'))} · "
            f"{esc(latest.get('destination'))}"
        )
    else:
        submission = "No submission recorded"
    return f"""
    <article class="case">
      <h3>{esc(case.get('video_title') or case.get('case_key'))}</h3>
      <p class="meta"><span class="status">{esc(case.get('status'))}</span> ·
      {esc(case.get('agency'))} · {esc(case.get('incident_date'))}</p>
      <p>{esc(case.get('incident_summary') or case.get('notes'))}</p>
      <p><a href="{esc(case.get('youtube_url'))}" target="_blank">Open YouTube video</a></p>
      <p class="meta">People: {esc(case.get('people'))} {esc(case.get('victim'))}<br>
      Submission: {submission}<br>Last activity: {esc(case.get('last_activity_at'))}</p>
    </article>
    """


def page(title: str, body: str) -> bytes:
    return f"""<!doctype html><html><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{esc(title)}</title><style>{STYLE}</style></head>
    <body><header><h1>Bodycam Request Registry</h1>
    <nav><a style="color:white" href="/">Dashboard</a> ·
    <a style="color:white" href="/followups">Follow-ups</a> ·
    <a style="color:white" href="/api/report">JSON report</a></nav></header>
    <main>{body}</main></body></html>""".encode("utf-8")


class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        if parsed.path == "/api/report":
            self._json(summary_report())
            return
        if parsed.path == "/api/search":
            self._json(search_cases(params.get("q", [""])[0]))
            return
        if parsed.path == "/followups":
            cases = due_followups()
            body = "<h2>Due follow-ups</h2>" + "".join(
                render_case(case) for case in cases
            )
            self._html(page("Follow-ups", body))
            return

        query = params.get("q", [""])[0]
        cases = search_cases(query, limit=50) if query else list_cases(limit=50)
        report = summary_report()
        cards = "".join(
            f'<div class="card"><strong>{esc(key.replace("_", " ").title())}</strong>'
            f"<div>{esc(value)}</div></div>"
            for key, value in {
                "total_cases": report["total_cases"],
                "due_followups": report["due_followups"],
                **report["statuses"],
            }.items()
        )
        body = f"""
        <div class="cards">{cards}</div>
        <form><input name="q" value="{esc(query)}"
        placeholder="Describe anything you remember: person, agency, incident, request number...">
        <button>Search</button></form>
        <h2>{'Search results' if query else 'Recent cases'}</h2>
        {''.join(render_case(case) for case in cases) or '<p>No matching cases.</p>'}
        """
        self._html(page("Bodycam Registry", body))

    def log_message(self, format: str, *args: object) -> None:
        return

    def _html(self, payload: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, value: object) -> None:
        payload = json.dumps(value, indent=2, default=str).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    server = ThreadingHTTPServer((host, port), DashboardHandler)
    print(f"Dashboard running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
