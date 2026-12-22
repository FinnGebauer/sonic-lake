#!/usr/bin/env python3
"""Google Calendar Conflict Snapshot Builder (Sonic Lake v1.4).

Reads JSON exports produced by the authenticated `gcalendar readonly events` CLI
(e.g. primary + Family calendars), expands multi-day all-day events into exact
`YYYY-MM-DD` date rows, classifies whether each event overlaps a concert evening
(all-day OR starts/ends between 17:00 and 23:59), and writes a clean local
Parquet snapshot to `data/bronze/raw_gcal_events.parquet`.

Privacy: `data/` is strictly gitignored. Calendar data never leaves your machine.
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq
from rich.console import Console

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "pipelines") not in sys.path:
    sys.path.insert(0, str(ROOT / "pipelines"))

from text_norm import norm_text  # noqa: E402

console = Console()
OUT_PATH = ROOT / "data" / "bronze" / "raw_gcal_events.parquet"
CPH_TZ = ZoneInfo("Europe/Copenhagen")


def parse_gcal_json(path: Path, calendar_label: str) -> list[dict]:
    if not path.exists():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("items", [])
    rows: list[dict] = []
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    for ev in items:
        if not isinstance(ev, dict):
            continue
        if ev.get("status") == "cancelled":
            continue

        title = (ev.get("summary") or "(Busy)").strip()
        ev_id = str(ev.get("id") or "")
        loc = (ev.get("location") or "").strip()
        start = ev.get("start") or {}
        end = ev.get("end") or {}

        # Case A: All-day event (end.date is exclusive in Google Calendar!)
        if start.get("date"):
            try:
                d0 = datetime.date.fromisoformat(start["date"][:10])
                d1_excl = datetime.date.fromisoformat((end.get("date") or start["date"])[:10])
            except ValueError:
                continue
            d1_incl = max(d0, d1_excl - datetime.timedelta(days=1))
            # Cap extreme 10-year spanning events at 60 days so they don't flood the table
            span_days = min(60, (d1_incl - d0).days + 1)
            for off in range(span_days):
                d = d0 + datetime.timedelta(days=off)
                rows.append(
                    {
                        "event_date": d.isoformat(),
                        "event_id": ev_id,
                        "calendar": calendar_label,
                        "title": title,
                        "title_norm": norm_text(title),
                        "location": loc,
                        "all_day": True,
                        "start_time": "",
                        "end_time": "",
                        "evening_conflict": True,
                        "synced_at": now_iso,
                    }
                )
        # Case B: Timed event
        elif start.get("dateTime"):
            s_dt_str = str(start["dateTime"])
            e_dt_str = str(end.get("dateTime") or s_dt_str)
            try:
                sdt = datetime.datetime.fromisoformat(s_dt_str.replace("Z", "+00:00")).astimezone(CPH_TZ)
                edt = datetime.datetime.fromisoformat(e_dt_str.replace("Z", "+00:00")).astimezone(CPH_TZ)
            except ValueError:
                continue
            s_date = sdt.date()
            e_date = edt.date()
            s_hm = sdt.strftime("%H:%M")
            e_hm = edt.strftime("%H:%M")

            # Does it touch concert evening hours (17:00–23:59)?
            # Any multi-day timed event, OR event ending after 17:30, OR starting >= 16:30
            if e_date > s_date:
                span = min(30, (e_date - s_date).days + 1)
                for off in range(span):
                    d = s_date + datetime.timedelta(days=off)
                    is_eve = True if off < span - 1 else (edt.hour >= 18 or (edt.hour == 17 and edt.minute >= 30))
                    rows.append(
                        {
                            "event_date": d.isoformat(),
                            "event_id": ev_id,
                            "calendar": calendar_label,
                            "title": title,
                            "title_norm": norm_text(title),
                            "location": loc,
                            "all_day": False,
                            "start_time": s_hm if off == 0 else "00:00",
                            "end_time": e_hm if off == span - 1 else "23:59",
                            "evening_conflict": is_eve,
                            "synced_at": now_iso,
                        }
                    )
            else:
                is_eve = (sdt.hour >= 16 and (sdt.hour > 16 or sdt.minute >= 30)) or (
                    edt.hour >= 18 or (edt.hour == 17 and edt.minute >= 30)
                )
                rows.append(
                    {
                        "event_date": s_date.isoformat(),
                        "event_id": ev_id,
                        "calendar": calendar_label,
                        "title": title,
                        "title_norm": norm_text(title),
                        "location": loc,
                        "all_day": False,
                        "start_time": s_hm,
                        "end_time": e_hm,
                        "evening_conflict": is_eve,
                        "synced_at": now_iso,
                    }
                )
    return rows


def sync_calendar_files(sources: list[tuple[str, Path]]) -> list[dict]:
    all_rows: list[dict] = []
    for label, path in sources:
        parsed = parse_gcal_json(path, label)
        console.print(f"  [green]✓[/green] {label:<18} → [bold]{len(parsed):4d}[/bold] day-slots from {path.name}")
        all_rows.extend(parsed)

    # Deduplicate same (event_date, calendar, title_norm, start_time)
    deduped: list[dict] = []
    seen: set[tuple[str, str, str, str]] = set()
    for r in all_rows:
        k = (r["event_date"], r["calendar"], r["title_norm"], r["start_time"])
        if k not in seen:
            seen.add(k)
            deduped.append(r)

    deduped.sort(key=lambda r: (r["event_date"], r["start_time"], r["calendar"]))
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    schema = pa.schema(
        [
            ("event_date", pa.string()),
            ("event_id", pa.string()),
            ("calendar", pa.string()),
            ("title", pa.string()),
            ("title_norm", pa.string()),
            ("location", pa.string()),
            ("all_day", pa.bool_()),
            ("start_time", pa.string()),
            ("end_time", pa.string()),
            ("evening_conflict", pa.bool_()),
            ("synced_at", pa.string()),
        ]
    )
    pq.write_table(pa.Table.from_pylist(deduped, schema=schema), OUT_PATH, compression="zstd")
    eve_n = sum(1 for r in deduped if r["evening_conflict"])
    console.print(
        f"[bold green]Saved {len(deduped)} calendar day-slots[/bold green] "
        f"({eve_n} evening/all-day slots) → {OUT_PATH}"
    )
    return deduped


def main() -> None:
    parser = argparse.ArgumentParser(description="Sonic Lake — Sync Google Calendar JSON exports to Parquet")
    parser.add_argument(
        "--source",
        action="append",
        required=True,
        help="Calendar source in `Label=/path/to/events.json` format (repeatable)",
    )
    args = parser.parse_args()
    sources: list[tuple[str, Path]] = []
    for s in args.source:
        if "=" in s:
            lbl, p = s.split("=", 1)
            sources.append((lbl.strip(), Path(p.strip())))
        else:
            p = Path(s.strip())
            sources.append((p.stem, p))
    sync_calendar_files(sources)


if __name__ == "__main__":
    main()
