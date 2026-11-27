"""
The morning report — the Dashboard's "what changed / what to do" card, mailed.

The card is the one screen that answers "what do I need to look at today", so
the report is that card rather than a second summary invented for email. It is
built by digest.build() through app.build_brief(), the same call the Dashboard
makes, so the mail and the screen can never disagree.

Three groups, in the order the card uses — the one that costs the most money
if ignored sits at the top:

    exits     held positions whose signal has turned Sell-family
    entries   watch-list names that have newly turned Buy-family
    flips     positions sitting close to their next signal change

Earnings ride along when that feature is on.

Separately, each list (Portfolio, Watch list) chooses whether a signal change
also mails the instant it happens — see EMAIL_MODES in app.py. That setting
and this report are independent: the report always covers the whole book.

The HTML mirrors earnings_report.py so the two mails look like siblings.
"""
from __future__ import annotations

from datetime import datetime

import earnings_report

DEFAULT_TIME = "09:00"          # before the 09:30 open
MARKET_TZ = earnings_report.MARKET_TZ

BUY_FAMILY = {"BUY", "STRONG BUY"}
SELL_FAMILY = {"SELL", "STRONG SELL"}

COLOR_BUY = "#12894a"
COLOR_SELL = "#c0392b"
COLOR_HOLD = "#8a6d1f"
COLOR_MUTED = "#666"


def market_now() -> datetime:
    return earnings_report.market_now()


def is_due(send_time: str, last_sent: str, now: datetime | None = None) -> bool:
    """Same rule the earnings report uses, on the New York calendar day."""
    return earnings_report.is_due(send_time, last_sent, now)


def valid_time(raw: str) -> bool:
    """
    True for a real "HH:MM".

    earnings_report.parse_time deliberately never raises — it falls back to
    09:00 — which makes it useless as a validator: a typo would be stored,
    displayed back verbatim, and then quietly send at 09:00 instead. So the
    check is explicit here, and callers refuse the value rather than keep one
    the schedule will not honour.
    """
    try:
        h, m = str(raw).split(":")
        h, m = int(h), int(m)
    except (ValueError, AttributeError):
        return False
    return 0 <= h <= 23 and 0 <= m <= 59


def _colour(signal: str) -> str:
    if signal in BUY_FAMILY:
        return COLOR_BUY
    if signal in SELL_FAMILY:
        return COLOR_SELL
    return COLOR_HOLD


def _money(v: float | None) -> str:
    return "—" if v is None else f"${v:,.0f}"


def _signed(v: float | None, suffix: str = "") -> str:
    if v is None:
        return "—"
    return f"{v:+,.2f}{suffix}" if not suffix else f"{v:+.2f}{suffix}"


def _by_turned(rows: list[dict]) -> list[dict]:
    """
    Most recently turned first.

    Sorts on `turned_at`, not on the `turned` text: that column mixes
    "today", "2 days ago" and "since 2026-09-01", which as strings would
    order alphabetically and put July above September.
    """
    return sorted(rows, key=lambda r: r.get("turned_at") or "", reverse=True)


def _pill(signal: str) -> str:
    return (f'<span style="color:{_colour(signal)};font-weight:bold">'
            f'{signal or "—"}</span>')


def _exits_html(rows: list[dict]) -> str:
    body = ""
    for r in rows:
        colour = COLOR_SELL if (r.get("unrealized") or 0) < 0 else COLOR_BUY
        body += f"""
        <tr>
          <td style="font-weight:bold">{r['symbol']}</td>
          <td>{_pill(r['signal'])}</td>
          <td align="right">{_money(r.get('value'))}</td>
          <td align="right" style="color:{colour}">
            {_signed(r.get('unrealized'))}</td>
          <td style="color:{COLOR_MUTED}">{r.get('turned') or '—'}</td>
        </tr>"""
    return f"""
<h3 style="margin:22px 0 4px;color:{COLOR_SELL}">Held — signal turned negative
  <span style="color:{COLOR_MUTED};font-weight:normal">({len(rows)})</span></h3>
<table>
  <tr><th>Symbol</th><th>Signal</th><th align="right">Value</th>
      <th align="right">Unrealized</th><th>Turned</th></tr>
  {body}
</table>"""


def _entries_html(rows: list[dict]) -> str:
    body = ""
    for r in rows:
        day = r.get("day_change_pct")
        colour = COLOR_SELL if (day or 0) < 0 else COLOR_BUY
        price = "—" if r.get("price") is None else f"{r['price']:.2f}"
        body += f"""
        <tr>
          <td style="font-weight:bold">{r['symbol']}</td>
          <td>{_pill(r['signal'])}</td>
          <td align="right">{price}</td>
          <td align="right" style="color:{colour}">{_signed(day, '%')}</td>
          <td style="color:{COLOR_MUTED}">{r.get('turned') or '—'}</td>
        </tr>"""
    return f"""
<h3 style="margin:22px 0 4px;color:{COLOR_BUY}">Watched — turned positive
  <span style="color:{COLOR_MUTED};font-weight:normal">({len(rows)})</span></h3>
<table>
  <tr><th>Symbol</th><th>Signal</th><th align="right">Price</th>
      <th align="right">Day</th><th>Turned</th></tr>
  {body}
</table>"""


def _flips_html(rows: list[dict]) -> str:
    body = ""
    for r in rows:
        body += f"""
        <tr>
          <td style="font-weight:bold">{r['symbol']}</td>
          <td>{_pill(r['signal'])}</td>
          <td align="right">{_money(r.get('value'))}</td>
          <td align="right">{round((r.get('gap_ratio') or 0) * 100)}%</td>
        </tr>"""
    return f"""
<h3 style="margin:22px 0 4px;color:{COLOR_HOLD}">Close to a signal change
  <span style="color:{COLOR_MUTED};font-weight:normal">({len(rows)})</span></h3>
<table>
  <tr><th>Symbol</th><th>Signal now</th><th align="right">Value</th>
      <th align="right">Gap</th></tr>
  {body}
</table>
<p style="color:{COLOR_MUTED};font-size:12px;margin:6px 0 0">
  Gap is the distance between the engine&rsquo;s two lines as a share of this
  symbol&rsquo;s normal gap. They cross when it reaches zero.</p>"""


def _earnings_html(rows: list[dict]) -> str:
    body = ""
    for r in rows:
        e = r.get("earnings") or {}
        body += f"""
        <tr>
          <td style="font-weight:bold">{r['symbol']}</td>
          <td>{_pill(r['signal'])}</td>
          <td align="right">{_money(r.get('value'))}</td>
          <td>{e.get('text') or e.get('date') or '—'}</td>
        </tr>"""
    return f"""
<h3 style="margin:22px 0 4px">Reporting soon
  <span style="color:{COLOR_MUTED};font-weight:normal">({len(rows)})</span></h3>
<table>
  <tr><th>Symbol</th><th>Signal</th><th align="right">Value</th>
      <th>Earnings</th></tr>
  {body}
</table>"""


def build(brief: dict, now: datetime | None = None) -> tuple[str, str]:
    """
    (subject, html) for one morning report. Called only when there is
    something to say — `brief["total"]` is checked by the caller.
    """
    now = now or market_now()
    # A mail cannot be re-sorted by clicking, so it arrives in the order it is
    # most useful to read: newest change first, widest gap first. The card on
    # screen keeps its own default (value first, closest-to-flip first) because
    # there the columns are sortable.
    exits = _by_turned(brief.get("exits") or [])
    entries = _by_turned(brief.get("entries") or [])
    flips = sorted(brief.get("flips") or [],
                   key=lambda r: r.get("gap_ratio") or 0, reverse=True)
    earn = brief.get("earnings") or []

    bits = []
    if exits:
        bits.append(f"{len(exits)} to exit")
    if entries:
        bits.append(f"{len(entries)} turned positive")
    if flips:
        bits.append(f"{len(flips)} near a flip")
    subject = (f"Morning report — {', '.join(bits) or 'nothing to action'} "
               f"({now.strftime('%a %d %b')})")

    sections = ""
    if exits:
        sections += _exits_html(exits)
    if entries:
        sections += _entries_html(entries)
    if flips:
        sections += _flips_html(flips)
    if earn:
        sections += _earnings_html(earn)

    at_risk = brief.get("at_risk_label")
    risk_line = (f"<p><strong>{at_risk}</strong> in positions signalling "
                 f"exit.</p>" if at_risk else "")

    html = f"""<html><head><style>
body {{ font-family: Arial, sans-serif; margin: 20px; color:#222; }}
h2 {{ color:#1890ff; border-bottom:2px solid #1890ff; padding-bottom:8px; }}
table {{ border-collapse:collapse; width:100%; margin-top:4px; }}
th,td {{ padding:8px; text-align:left; border-bottom:1px solid #ddd; }}
th {{ background:#1890ff; color:#fff; }}
.summary {{ background:#e6f7ff; padding:15px; border-left:4px solid #1890ff;
            margin:20px 0; }}
.note {{ color:#666; font-size:12px; margin-top:24px; }}
</style></head><body>
<h2>What changed &mdash; what to do</h2>
<div class="summary">
  <p><strong>{now.strftime('%A %d %B %Y, %H:%M')} New York</strong></p>
  <p><strong>{brief.get('total', 0)}</strong> item{'' if brief.get('total') == 1 else 's'}
     over the last {brief.get('lookback_days', 5)} sessions.</p>
  {risk_line}
</div>
{sections}
<p class="note">
  The same card that opens the Dashboard, sent each morning. Held positions
  signalling Sell appear whether they turned today or a month ago &mdash; the
  money is exposed either way. Watch-list names appear only when they have
  actually turned, so this stays a list of changes rather than a state dump.
  <br><br>
  Sent by the Premium Market Dashboard. Change the time, or turn this off,
  under Settings &rarr; Morning report.
</p>
</body></html>"""
    return subject, html
