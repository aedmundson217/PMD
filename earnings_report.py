"""
The daily earnings report — one email each morning before the open.

Sweeps the rolling earnings calendar for everything now at T-2, T-1 or T-0
and mails a single summary. Unlike the per-symbol ER badge, this is a push:
you get it without opening the app.

Scheduling is deliberately expressed in **market time**, not machine time. The
send hour is stored as HH:MM in America/New_York, so "09:00" stays 09:00 in
New York whether the machine is on EST, EDT, or somewhere else entirely. A
naive local time would silently drift by an hour twice a year.

The scheduler is the dashboard's existing background refresher, which ticks
every REFRESH_MINUTES. So the mail goes out on the first tick at or after the
send time — not to the second. A `last sent` date (in market time) makes the
send idempotent, so restarting the app ten times before 9am still sends once.

Nothing here reaches the network or the database: app.py supplies the calendar
and the scope, this decides what to say and when.
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

MARKET_TZ = ZoneInfo("America/New_York")

# T-2, T-1 and T-0 — the same sweep the standalone alert script sends.
OFFSETS = (0, 1, 2)

DEFAULT_TIME = "09:00"

OFFSET_TEXT = {0: "today", 1: "in 1 trading day", 2: "in 2 trading days"}
OFFSET_COLOR = {0: "#c62828", 1: "#ef6c00", 2: "#1565c0"}


def market_now() -> datetime:
    return datetime.now(MARKET_TZ)


def parse_time(raw: str) -> tuple[int, int]:
    """'09:00' -> (9, 0). Falls back to the default rather than raising."""
    try:
        h, m = (raw or DEFAULT_TIME).split(":")
        h, m = int(h), int(m)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except (ValueError, AttributeError):
        pass
    return 9, 0


def is_due(send_time: str, last_sent: str, now: datetime | None = None) -> bool:
    """
    True when today's report is owed and has not gone out.

    Both the comparison and the "have we sent today" stamp use market time, so
    a machine in another timezone still sends on the New York calendar day.
    """
    now = now or market_now()
    if now.strftime("%Y-%m-%d") == (last_sent or ""):
        return False
    h, m = parse_time(send_time)
    return (now.hour, now.minute) >= (h, m)


def sweep(calendar: dict, scope: set[str] | None) -> list[dict]:
    """Everything in scope now sitting at T-2, T-1 or T-0, soonest first."""
    out = []
    for sym, info in calendar.items():
        if scope is not None and sym not in scope:
            continue
        if info.get("tminus") not in OFFSETS:
            continue
        out.append({"symbol": sym, **info})
    out.sort(key=lambda r: (r["tminus"], r["symbol"]))
    return out


def build(rows: list[dict], scope_label: str, when_text: dict,
          now: datetime | None = None) -> tuple[str, str]:
    """(subject, html). Called only when there is something to say."""
    now = now or market_now()
    counts = {n: sum(1 for r in rows if r["tminus"] == n) for n in OFFSETS}
    subject = (f"Upcoming earnings — {counts[0]} today, {counts[1]} tomorrow, "
               f"{counts[2]} in 2 days ({now.strftime('%a %d %b')})")

    body = ""
    for r in rows:
        colour = OFFSET_COLOR[r["tminus"]]
        body += f"""
        <tr>
          <td style="font-weight:bold">{r['symbol']}</td>
          <td style="color:{colour};font-weight:bold">
            {OFFSET_TEXT[r['tminus']]}</td>
          <td>{r['date']}</td>
          <td>{when_text.get(r.get('when', ''), '—')}</td>
        </tr>"""

    html = f"""<html><head><style>
body {{ font-family: Arial, sans-serif; margin: 20px; color:#222; }}
h2 {{ color:#1890ff; border-bottom:2px solid #1890ff; padding-bottom:8px; }}
table {{ border-collapse:collapse; width:100%; margin-top:10px; }}
th,td {{ padding:8px; text-align:left; border-bottom:1px solid #ddd; }}
th {{ background:#1890ff; color:#fff; }}
.summary {{ background:#e6f7ff; padding:15px; border-left:4px solid #1890ff;
            margin:20px 0; }}
.note {{ color:#666; font-size:12px; margin-top:24px; }}
</style></head><body>
<h2>Upcoming earnings</h2>
<div class="summary">
  <p><strong>{now.strftime('%A %d %B %Y, %H:%M')} New York</strong></p>
  <p><strong>Reporting today:</strong> {counts[0]} &nbsp;|&nbsp;
     <strong>tomorrow:</strong> {counts[1]} &nbsp;|&nbsp;
     <strong>in 2 trading days:</strong> {counts[2]}</p>
  <p><strong>Scope:</strong> {scope_label}</p>
</div>
<table>
  <tr><th>Symbol</th><th>Reports</th><th>Earnings date</th><th>Timing</th></tr>
  {body}
</table>
<p class="note">
  Counted in <strong>trading days</strong>, with US market holidays excluded.
  Timing comes from the calendar feed and is often unspecified; a
  <em>Before open</em> report will already have happened by the time you read
  a morning email.
  <br><br>
  Sent by the Premium Market Dashboard. Turn this off under
  Settings &rarr; Daily earnings report.
</p>
</body></html>"""
    return subject, html
