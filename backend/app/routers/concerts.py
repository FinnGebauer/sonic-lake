"""Copenhagen Concerts endpoints: 48-venue show radar, Google Calendar conflict overlay, RSVPs, and post-gig Seen Live."""

from __future__ import annotations

import datetime
import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

import state_store
from config import get_settings
from deps import get_con
from schemas import (
    ConcertRsvpResponse,
    CopenhagenToursRefreshResponse,
    CopenhagenToursResponse,
    LogAttendedResponse,
)
from text_norm import norm_text

router = APIRouter()

NON_BLOCKING_ALLDAY_RE = re.compile(
    r"\b(geburtstag|birthday|b-?day|fødselsdag|grundlovsdag|holiday|feiertag|helligdag|"
    r"anniversary|jahrestag|mors dag|fars dag|valentine|halloween|juleaften|nytår|påske|pinse)\b",
    re.I,
)


class ConcertRsvpReq(BaseModel):
    show_id: str
    status: Literal["ticket", "interested", "cant_go", "hidden", "clear"]
    artist: str | None = None
    venue: str | None = None
    event_date: str | None = None


class LogAttendedReq(BaseModel):
    show_id: str
    artist: str
    venue: str = ""
    event_date: str = ""
    rating: float | None = None
    notes: str = ""


@router.post("/api/concerts/rsvp", response_model=ConcertRsvpResponse)
def api_concert_rsvp(req: ConcertRsvpReq) -> dict:
    state_store.set_concert_rsvp(
        show_id=req.show_id,
        status=req.status,
        artist=req.artist,
        venue=req.venue,
        event_date=req.event_date,
    )
    return {"ok": True, "show_id": req.show_id, "status": req.status}


@router.post("/api/concerts/log-attended", response_model=LogAttendedResponse)
def api_concerts_log_attended(req: LogAttendedReq) -> dict:
    anorm = norm_text(req.artist)
    state_store.log_seen_live(
        show_id=req.show_id,
        artist=req.artist.strip(),
        artist_norm=anorm,
        venue=req.venue.strip(),
        event_date=req.event_date.strip(),
        rating=req.rating,
        notes=req.notes.strip(),
    )
    return {"ok": True, "show_id": req.show_id, "artist": req.artist, "artist_norm": anorm}


@router.get("/api/copenhagen-tours", response_model=CopenhagenToursResponse)
def api_copenhagen_tours(
    venue: str | None = Query(None),
    include_all: bool = Query(False),
) -> dict:
    settings = get_settings()
    matches_pq = settings.bronze_path("raw_copenhagen_matches.parquet")
    events_pq = settings.bronze_path("raw_copenhagen_events.parquet")
    gcal_pq = settings.bronze_path("raw_gcal_events.parquet")
    if not matches_pq.exists() and not events_pq.exists():
        return {
            "matched_count": 0, "total_matched": 0, "all_count": 0, "wishlist_count": 0,
            "ticket_count": 0, "interested_count": 0, "clash_days": 0,
            "venues": [], "updated_at": None, "calendar_synced_at": None,
            "past_unlogged": [], "matches": [], "all_events": [],
        }

    rsvp_map = state_store.get_concert_rsvp_map()
    seen_live_logged = state_store.get_seen_live_artist_norms()
    seen_live_show_ids = {r["show_id"] for r in state_store.get_seen_live_rows()}
    con = get_con()

    gcal_by_date: dict[str, list[dict]] = {}
    calendar_synced_at = None
    if gcal_pq.exists():
        grows = con.execute(
            """
            select event_date, calendar, title, title_norm, location, all_day,
                   start_time, end_time, evening_conflict, synced_at
            from read_parquet(?)
            """,
            [str(gcal_pq)],
        ).fetchall()
        if grows:
            calendar_synced_at = grows[0][9]
        for gr in grows:
            gcal_by_date.setdefault(gr[0], []).append({
                "calendar": gr[1],
                "title": gr[2],
                "title_norm": gr[3] or "",
                "location": gr[4] or "",
                "all_day": bool(gr[5]),
                "start_time": gr[6] or "",
                "end_time": gr[7] or "",
                "evening_conflict": bool(gr[8]),
            })

    def _calendar_info(ev_date: str, artist_norm: str) -> tuple[str, list[dict], list[dict], dict | None]:
        if not gcal_pq.exists() or not ev_date:
            return "unknown", [], [], None
        slots = [s for s in gcal_by_date.get(ev_date, []) if s["evening_conflict"]]
        if not slots:
            return "free", [], [], None
        on_cal = None
        conflicts: list[dict] = []
        notes: list[dict] = []
        for s in slots:
            tn = s["title_norm"]
            if artist_norm and len(artist_norm) >= 3 and (artist_norm == tn or f" {artist_norm} " in f" {tn} "):
                on_cal = s
            elif s["all_day"] and NON_BLOCKING_ALLDAY_RE.search(s["title"]):
                notes.append(s)
            else:
                conflicts.append(s)
        if on_cal and not conflicts:
            return "on_calendar", [], notes, on_cal
        if on_cal and conflicts:
            return "on_calendar_with_conflict", conflicts, notes, on_cal
        if conflicts:
            return "conflict", conflicts, notes, None
        return "free", [], notes, None

    matches: list[dict] = []
    updated_at = None
    if matches_pq.exists():
        mrows = con.execute(
            """
            select show_id, venue, venue_group, event_date, event_time, title, subtitle,
                   ticket_status, image_url, event_url, ticket_url, matched_artist,
                   artist_norm, match_tier, priority, plays, seen_live,
                   times_seen_live, musicdb_albums, musicdb_favs, is_unheard_rec, crawled_at
            from read_parquet(?)
            """,
            [str(matches_pq)],
        ).fetchall()
        if mrows:
            updated_at = mrows[0][21]
        for r in mrows:
            if venue and r[2].lower() != venue.lower() and r[1].lower() != venue.lower():
                continue
            sid = r[0]
            ev_date = r[3] or ""
            anorm = r[12] or ""
            cal_status, cal_conflicts, cal_notes, cal_match = _calendar_info(ev_date, anorm)
            matches.append({
                "show_id": sid,
                "venue": r[1],
                "venue_group": r[2],
                "event_date": ev_date,
                "event_time": r[4] or "",
                "title": r[5],
                "subtitle": r[6] or "",
                "ticket_status": r[7] or "",
                "image_url": r[8] or "",
                "event_url": r[9],
                "ticket_url": r[10] or r[9],
                "matched_artist": r[11],
                "artist_norm": anorm,
                "match_tier": r[13],
                "priority": int(r[14] or 3),
                "plays": int(r[15] or 0),
                "seen_live": bool(r[16]) or (anorm in seen_live_logged),
                "times_seen_live": int(r[17] or 0) + (1 if (not bool(r[16]) and anorm in seen_live_logged) else 0),
                "musicdb_albums": int(r[18] or 0),
                "musicdb_favs": int(r[19] or 0),
                "is_unheard_rec": bool(r[20]),
                "rsvp_status": rsvp_map.get(sid),
                "calendar_status": cal_status,
                "calendar_conflicts": cal_conflicts,
                "calendar_notes": cal_notes,
                "calendar_match": cal_match,
                "same_night_clashes": [],
            })

    by_date: dict[str, list[dict]] = {}
    for m in matches:
        if m["event_date"] and m["rsvp_status"] != "hidden":
            by_date.setdefault(m["event_date"], []).append(m)
    clash_days = 0
    for group in by_date.values():
        if len({x["venue"] for x in group}) > 1:
            clash_days += 1
            for m in group:
                m["same_night_clashes"] = [
                    {
                        "show_id": o["show_id"],
                        "matched_artist": o["matched_artist"],
                        "venue": o["venue"],
                        "rsvp_status": o["rsvp_status"],
                        "on_calendar": o["calendar_status"] in ("on_calendar", "on_calendar_with_conflict"),
                    }
                    for o in group
                    if o["show_id"] != m["show_id"] and o["venue"] != m["venue"]
                ]

    all_events: list[dict] = []
    all_count = 0
    venue_counts: dict[str, int] = {}
    if events_pq.exists():
        erows = con.execute(
            """
            select venue, venue_group, event_date, event_time, title, subtitle, genre,
                   ticket_status, image_url, event_url, ticket_url, crawled_at
            from read_parquet(?)
            """,
            [str(events_pq)],
        ).fetchall()
        all_count = len(erows)
        if not updated_at and erows:
            updated_at = erows[0][11]
        for r in erows:
            vg = r[1] or r[0]
            venue_counts[vg] = venue_counts.get(vg, 0) + 1
            if include_all:
                if venue and vg.lower() != venue.lower() and (r[0] or "").lower() != venue.lower():
                    continue
                ev_date = r[2] or ""
                cal_status, cal_conflicts, cal_notes, _ = _calendar_info(ev_date, "")
                all_events.append({
                    "venue": r[0],
                    "venue_group": vg,
                    "event_date": ev_date,
                    "event_time": r[3] or "",
                    "title": r[4],
                    "subtitle": r[5] or "",
                    "genre": r[6] or "",
                    "ticket_status": r[7] or "",
                    "image_url": r[8] or "",
                    "event_url": r[9],
                    "ticket_url": r[10] or r[9],
                    "calendar_status": cal_status,
                    "calendar_conflicts": cal_conflicts,
                    "calendar_notes": cal_notes,
                })
    con.close()

    venues = [{"name": k, "count": v} for k, v in sorted(venue_counts.items(), key=lambda x: (-x[1], x[0]))]
    active_matches = [m for m in matches if m["rsvp_status"] != "hidden"]
    wishlist_count = sum(1 for m in active_matches if m["match_tier"] == "wishlist" and not m["seen_live"])
    ticket_count = sum(
        1 for m in active_matches
        if m["rsvp_status"] == "ticket" or m["calendar_status"] in ("on_calendar", "on_calendar_with_conflict")
    )
    interested_count = sum(1 for m in active_matches if m["rsvp_status"] == "interested")

    today_str = datetime.date.today().isoformat()
    cutoff_str = (datetime.date.today() - datetime.timedelta(days=180)).isoformat()
    past_unlogged: list[dict] = []
    for row in state_store.get_concert_rsvp_rows():
        ev_d = (row.get("event_date") or "")[:10]
        if (
            row.get("status") == "ticket"
            and ev_d
            and cutoff_str <= ev_d < today_str
            and row["show_id"] not in seen_live_show_ids
        ):
            past_unlogged.append({
                "show_id": row["show_id"],
                "artist": row.get("artist") or "",
                "venue": row.get("venue") or "",
                "event_date": ev_d,
            })

    return {
        "matched_count": len(active_matches),
        "total_matched": len(matches),
        "all_count": all_count,
        "wishlist_count": wishlist_count,
        "ticket_count": ticket_count,
        "interested_count": interested_count,
        "clash_days": clash_days,
        "venues": venues,
        "updated_at": updated_at,
        "calendar_synced_at": calendar_synced_at,
        "past_unlogged": past_unlogged,
        "matches": matches,
        "all_events": all_events[:400] if include_all else [],
    }


@router.post("/api/copenhagen-tours/refresh", response_model=CopenhagenToursRefreshResponse)
def api_copenhagen_tours_refresh() -> dict:
    import crawl_copenhagen_tours

    try:
        events, matches = crawl_copenhagen_tours.crawl_copenhagen_tours()
        return {"ok": True, "all_count": len(events), "matched_count": len(matches)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Copenhagen tours refresh failed: {exc}") from exc
