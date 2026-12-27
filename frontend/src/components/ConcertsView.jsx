import React, { useEffect, useMemo, useState } from "react";
import {
  Ticket,
  Star,
  Ban,
  EyeOff,
  Calendar,
  CalendarCheck,
  AlertTriangle,
  Zap,
  RefreshCw,
  ExternalLink,
  Search,
  Info,
  Undo2,
  CalendarPlus,
  CheckCircle2,
  Compass,
} from "lucide-react";

function buildGCalTemplateUrl(ev) {
  const dClean = (ev.event_date || "").slice(0, 10).replace(/-/g, "");
  if (!dClean) return null;
  const m = (ev.event_time || "20:00").trim().match(/^(\d{1,2})[:.](\d{2})$/);
  const hh = m ? Number(m[1]) : 20;
  const mm = m ? Number(m[2]) : 0;
  const endHh = Math.min(23, hh + 3);
  const pad = n => String(n).padStart(2, "0");
  const dates = `${dClean}T${pad(hh)}${pad(mm)}00/${dClean}T${pad(endHh)}${pad(mm)}00`;
  const title =
    ev.matched_artist && ev.title && ev.title.toLowerCase() !== ev.matched_artist.toLowerCase()
      ? `${ev.matched_artist} (${ev.title})`
      : ev.matched_artist || ev.title || "Concert";
  const params = new URLSearchParams({
    action: "TEMPLATE",
    text: title,
    dates,
    ctz: "Europe/Copenhagen",
    location: `${ev.venue || "Copenhagen"}, Copenhagen`,
    details:
      ev.ticket_url || ev.event_url
        ? `Tickets / Info: ${ev.ticket_url || ev.event_url}\nAdded via Sonic Lake`
        : "Added via Sonic Lake",
  });
  return `https://calendar.google.com/calendar/render?${params.toString()}`;
}

function formatMonthHeading(dateStr) {
  if (!dateStr || dateStr.length < 7) return "Date TBA";
  const [y, m] = dateStr.split("-").map(Number);
  return new Date(y, (m || 1) - 1, 1).toLocaleDateString("en-US", { month: "long", year: "numeric" });
}

function formatDayBadge(dateStr) {
  if (!dateStr || dateStr.length < 10) return { mon: "TBA", day: "--", dow: "" };
  const [y, m, day] = dateStr.split("-").map(Number);
  const d = new Date(y, m - 1, day);
  return {
    mon: d.toLocaleDateString("en-US", { month: "short" }),
    day: String(day).padStart(2, "0"),
    dow: d.toLocaleDateString("en-US", { weekday: "short" }),
  };
}

function daysUntilLabel(dateStr) {
  if (!dateStr || dateStr.length < 10) return "";
  const [y, m, day] = dateStr.split("-").map(Number);
  const target = new Date(y, m - 1, day);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diff = Math.round((target - today) / 86400000);
  if (diff < 0) return "Past";
  if (diff === 0) return "Tonight!";
  if (diff === 1) return "Tomorrow";
  if (diff < 30) return `in ${diff}d`;
  return `in ${Math.round(diff / 7)}w`;
}

export default function ConcertsView({ initialQuery = "", onClearInitialQuery, onJumpToGalaxy }) {
  const [data, setData] = useState(null);
  const [filter, setFilter] = useState("mine"); // 'mine' | 'inbox' | 'hidden' | 'all_venues'
  const [venueFilter, setVenueFilter] = useState("");
  const [query, setQuery] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [ratingDrafts, setRatingDrafts] = useState({});
  const [loggingShowId, setLoggingShowId] = useState(null);

  async function loadConcerts(includeAll = false) {
    const res = await fetch(`/api/copenhagen-tours?include_all=${includeAll}`).then(r => r.json());
    setData(res);
  }

  useEffect(() => {
    loadConcerts(false);
  }, []);

  useEffect(() => {
    if (initialQuery) {
      setQuery(initialQuery);
      setFilter("inbox");
      onClearInitialQuery?.();
    }
  }, [initialQuery]);

  useEffect(() => {
    if (filter === "all_venues" && data && !(data.all_events?.length)) {
      loadConcerts(true);
    }
  }, [filter]);

  async function refreshVenues() {
    setRefreshing(true);
    try {
      await fetch("/api/copenhagen-tours/refresh", { method: "POST" });
      await loadConcerts(filter === "all_venues");
    } finally {
      setRefreshing(false);
    }
  }

  async function setRsvp(ev, nextStatus) {
    const finalStatus = ev.rsvp_status === nextStatus ? "clear" : nextStatus;
    await fetch("/api/concerts/rsvp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        show_id: ev.show_id,
        status: finalStatus,
        artist: ev.matched_artist,
        venue: ev.venue,
        event_date: ev.event_date,
      }),
    });
    await loadConcerts(filter === "all_venues");
  }

  async function logAttendedShow(ev) {
    setLoggingShowId(ev.show_id);
    const rawRating = ratingDrafts[ev.show_id];
    const parsedRating = rawRating !== undefined && rawRating !== "" ? Number(rawRating) : null;
    try {
      await fetch("/api/concerts/log-attended", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          show_id: ev.show_id,
          artist: ev.artist || ev.matched_artist,
          venue: ev.venue || "",
          event_date: ev.event_date || "",
          rating: Number.isFinite(parsedRating) ? parsedRating : null,
        }),
      });
      await loadConcerts(filter === "all_venues");
    } finally {
      setLoggingShowId(null);
    }
  }

  const isTicketedShow = ev => {
    if (ev.rsvp_status === "hidden" || ev.rsvp_status === "cant_go") return false;
    const onCal = ev.calendar_status === "on_calendar" || ev.calendar_status === "on_calendar_with_conflict";
    return ev.rsvp_status === "ticket" || onCal;
  };

  const counts = useMemo(() => {
    const ms = data?.matches || [];
    let mine = 0, tickets = 0, inbox = 0, hidden = 0;
    for (const m of ms) {
      const st = m.rsvp_status;
      if (isTicketedShow(m)) {
        tickets++;
        mine++;
      } else if (st === "hidden" || st === "cant_go") {
        hidden++;
      } else {
        inbox++;
        if (st === "interested") mine++;
      }
    }
    return { mine, tickets, inbox, hidden };
  }, [data]);

  const activeShows = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    if (filter === "all_venues") {
      return (data.all_events || []).filter(ev => {
        if (venueFilter && ev.venue_group !== venueFilter && ev.venue !== venueFilter) return false;
        if (q && !`${ev.title} ${ev.subtitle} ${ev.venue}`.toLowerCase().includes(q)) return false;
        return true;
      });
    }
    return (data.matches || []).filter(ev => {
      const st = ev.rsvp_status;
      const locked = isTicketedShow(ev);
      if (filter === "mine" && !locked && st !== "interested") return false;
      if (filter === "inbox" && (locked || st === "hidden" || st === "cant_go")) return false;
      if (filter === "hidden" && st !== "hidden" && st !== "cant_go") return false;
      if (venueFilter && ev.venue_group !== venueFilter && ev.venue !== venueFilter) return false;
      if (q && !`${ev.matched_artist} ${ev.title} ${ev.subtitle} ${ev.venue}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [data, filter, venueFilter, query]);

  const groupedByMonth = useMemo(() => {
    const groups = [];
    const map = new Map();
    for (const ev of activeShows) {
      const key = ev.event_date ? ev.event_date.slice(0, 7) : "TBA";
      if (!map.has(key)) {
        const g = { key, heading: formatMonthHeading(ev.event_date), items: [] };
        map.set(key, g);
        groups.push(g);
      }
      map.get(key).items.push(ev);
    }
    return groups;
  }, [activeShows]);

  function renderShowCard(ev, idx) {
    const db = formatDayBadge(ev.event_date);
    const locked = isTicketedShow(ev);
    const onCal = ev.calendar_status === "on_calendar" || ev.calendar_status === "on_calendar_with_conflict";
    const isMatched = filter !== "all_venues";
    const st = ev.rsvp_status;
    const hasConflict = ev.calendar_status === "conflict" || ev.calendar_status === "on_calendar_with_conflict";
    const countdown = daysUntilLabel(ev.event_date);

    const cardBorder = locked
      ? "var(--sl-good-border)"
      : st === "interested"
        ? "var(--sl-accent-2-border)"
        : "var(--sl-border)";

    const tierBadge =
      ev.match_tier === "wishlist"
        ? { label: `NEVER SEEN LIVE · ${ev.plays}p`, bg: "var(--sl-accent-soft)", fg: "var(--sl-accent)", bd: "var(--sl-accent-border)" }
        : ev.match_tier === "favorite"
          ? { label: `FAVORITE · ${ev.plays}p`, bg: "var(--sl-accent-2-soft)", fg: "var(--sl-accent-2)", bd: "var(--sl-accent-2-border)" }
          : ev.match_tier === "unheard_rec"
            ? { label: "UNHEARD CRATE REC", bg: "var(--sl-good-soft)", fg: "var(--sl-good)", bd: "var(--sl-good-border)" }
            : ev.match_tier === "heard"
              ? { label: `HEARD · ${ev.plays}p`, bg: "var(--sl-info-soft)", fg: "var(--sl-info)", bd: "var(--sl-info-border)" }
              : null;

    return (
      <div
        key={ev.show_id || `${ev.venue}-${ev.event_date}-${idx}`}
        className="sl-panel p-3.5 flex flex-col justify-between gap-2.5 transition"
        style={{
          borderColor: cardBorder,
          borderStyle: !locked && filter === "mine" ? "dashed" : "solid",
          opacity: st === "cant_go" || st === "hidden" ? 0.65 : 1,
        }}
      >
        <div className="flex gap-3">
          <div
            className="w-12 shrink-0 rounded-lg border flex flex-col items-center justify-center py-1.5 text-center"
            style={{
              background: locked ? "var(--sl-good-soft)" : "var(--sl-surface-2)",
              borderColor: locked ? "var(--sl-good-border)" : "var(--sl-border)",
            }}
          >
            <span className="text-[10px] sl-mono uppercase leading-none" style={{ color: locked ? "var(--sl-good)" : "var(--sl-accent)" }}>
              {db.mon}
            </span>
            <span className="text-base font-bold sl-mono leading-tight mt-0.5">{db.day}</span>
            <span className="text-[9px] sl-mono sl-muted leading-none">{db.dow}</span>
          </div>

          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="sl-display text-base font-semibold truncate" title={ev.matched_artist || ev.title}>
                  {ev.matched_artist || ev.title}
                </div>
                {isMatched && ev.title && ev.title.toLowerCase() !== (ev.matched_artist || "").toLowerCase() && (
                  <div className="text-[11px] sl-muted truncate" title={ev.title}>
                    Bill: {ev.title}
                  </div>
                )}
                {ev.subtitle && (
                  <div className="text-[11px] sl-muted truncate" title={ev.subtitle}>
                    Support: {ev.subtitle}
                  </div>
                )}
              </div>
              <div className="flex flex-col items-end gap-1 shrink-0">
                <span
                  className="text-[10px] sl-mono px-1.5 py-0.5 rounded max-w-[135px] truncate"
                  style={{ background: "var(--sl-surface-2)", border: "1px solid var(--sl-border)" }}
                >
                  {ev.venue}
                </span>
                <div className="flex items-center gap-1.5 sl-mono text-[10px] sl-muted">
                  {ev.event_time && <span>{ev.event_time}</span>}
                  {countdown && <span style={{ color: "var(--sl-accent-2)" }}>{countdown}</span>}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              {locked && (
                <span
                  className="text-[10px] sl-mono px-1.5 py-0 rounded"
                  style={{ background: "var(--sl-good-soft)", color: "var(--sl-good)", border: "1px solid var(--sl-good-border)" }}
                >
                  {onCal ? "On Google Calendar" : "Ticket Confirmed"}
                </span>
              )}
              {tierBadge && (
                <span
                  className="text-[10px] sl-mono px-1.5 py-0 rounded border"
                  style={{ background: tierBadge.bg, color: tierBadge.fg, borderColor: tierBadge.bd }}
                >
                  {tierBadge.label}
                </span>
              )}
              {ev.ticket_status === "sold_out" && (
                <span className="text-[10px] sl-mono px-1.5 py-0 rounded border" style={{ background: "var(--sl-bad-soft)", color: "var(--sl-bad)", borderColor: "var(--sl-bad-border)" }}>
                  Sold Out
                </span>
              )}
              {ev.ticket_status === "few_tickets" && (
                <span className="text-[10px] sl-mono px-1.5 py-0 rounded border" style={{ background: "var(--sl-accent-2-soft)", color: "var(--sl-accent-2)", borderColor: "var(--sl-accent-2-border)" }}>
                  Few Tickets
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Google Calendar Conflicts, Quiet FYI Notes & Same-Night Clashes */}
        <div className="space-y-1 text-[11px]">
          {hasConflict && ev.calendar_conflicts?.length > 0 && (
            <div
              className="flex items-center gap-1.5 px-2 py-1 rounded border"
              style={{ background: "var(--sl-bad-soft)", borderColor: "var(--sl-bad-border)", color: "var(--sl-bad)" }}
            >
              <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
              <span className="truncate">
                Calendar:{" "}
                {ev.calendar_conflicts
                  .map(c => `${c.title}${c.all_day ? " (all day)" : c.start_time ? ` (${c.start_time})` : ""} [${c.calendar}]`)
                  .join(" · ")}
              </span>
            </div>
          )}

          {ev.calendar_status === "free" && (
            <div className="flex items-center gap-1.5 text-[10px] sl-mono sl-muted px-0.5">
              <Calendar className="w-3 h-3" style={{ color: "var(--sl-good)" }} /> Evening free
              {ev.calendar_notes?.length > 0 && <span className="truncate">· FYI: {ev.calendar_notes.map(n => n.title).join(", ")}</span>}
            </div>
          )}

          {ev.calendar_status !== "free" && ev.calendar_notes?.length > 0 && (
            <div className="flex items-center gap-1.5 text-[10px] sl-mono sl-muted px-0.5">
              <Info className="w-3 h-3 shrink-0" />
              <span className="truncate">Note: {ev.calendar_notes.map(n => `${n.title} [${n.calendar}]`).join(" · ")}</span>
            </div>
          )}

          {isMatched && ev.same_night_clashes?.length > 0 && (
            <div
              className="flex items-center gap-1.5 px-2 py-1 rounded border"
              style={{ background: "var(--sl-accent-2-soft)", borderColor: "var(--sl-accent-2-border)", color: "var(--sl-accent-2)" }}
            >
              <Zap className="w-3.5 h-3.5 shrink-0" />
              <span className="truncate">
                Same night:{" "}
                {ev.same_night_clashes
                  .map(c => `${c.matched_artist} (${c.venue})${c.rsvp_status === "ticket" || c.on_calendar ? " 🎟" : ""}`)
                  .join(" · ")}
              </span>
            </div>
          )}
        </div>

        {/* Footer RSVP & Links */}
        <div className="flex flex-wrap items-center justify-between gap-1.5 pt-2 border-t sl-divider text-[11px]">
          {locked ? (
            <div className="flex flex-wrap items-center gap-2">
              {ev.rsvp_status === "ticket" ? (
                <button
                  onClick={() => setRsvp(ev, "clear")}
                  className="flex items-center gap-1 sl-muted hover:text-[var(--sl-text)]"
                  title="Move back to Radar Inbox"
                >
                  <Undo2 className="w-3 h-3" /> Back to Radar
                </button>
              ) : (
                <span className="text-[10px] sl-mono" style={{ color: "var(--sl-good)" }}>
                  Synced from {ev.calendar_match?.calendar || "Google"} Calendar
                </span>
              )}
              {!onCal && ev.event_date && (
                <a
                  href={buildGCalTemplateUrl(ev)}
                  target="_blank"
                  rel="noreferrer"
                  className="sl-btn-ghost flex items-center gap-1 px-2 py-0.5 text-[10px]"
                  style={{ color: "var(--sl-good)", borderColor: "var(--sl-good-border)" }}
                  title="Add event to Google Calendar (Europe/Copenhagen)"
                >
                  <CalendarPlus className="w-3 h-3" /> + Google Cal
                </a>
              )}
            </div>
          ) : isMatched ? (
            <div className="flex items-center gap-1">
              <button
                onClick={() => setRsvp(ev, "ticket")}
                className="sl-btn-ghost flex items-center gap-1 px-2 py-1 hover:text-[var(--sl-good)]"
                title="Bought ticket"
              >
                <Ticket className="w-3 h-3" /> Ticket
              </button>
              <button
                onClick={() => setRsvp(ev, "interested")}
                className="flex items-center gap-1 px-2 py-1 rounded border transition"
                style={
                  st === "interested"
                    ? { background: "var(--sl-accent-2)", borderColor: "var(--sl-accent-2)", color: "#14110F", fontWeight: 600 }
                    : { background: "var(--sl-surface-2)", borderColor: "var(--sl-border)", color: "var(--sl-text-soft)" }
                }
                title="Interested"
              >
                <Star className="w-3 h-3" />
              </button>
              <button
                onClick={() => setRsvp(ev, "cant_go")}
                className="flex items-center gap-1 px-2 py-1 rounded border transition"
                style={
                  st === "cant_go"
                    ? { background: "var(--sl-bad)", borderColor: "var(--sl-bad)", color: "#fff" }
                    : { background: "var(--sl-surface-2)", borderColor: "var(--sl-border)", color: "var(--sl-muted)" }
                }
                title="Can't go"
              >
                <Ban className="w-3 h-3" />
              </button>
              <button
                onClick={() => setRsvp(ev, "hidden")}
                className="flex items-center gap-1 px-2 py-1 rounded border transition"
                style={
                  st === "hidden"
                    ? { background: "var(--sl-surface-hover)", borderColor: "var(--sl-border-strong)", color: "var(--sl-text)" }
                    : { background: "var(--sl-surface-2)", borderColor: "var(--sl-border)", color: "var(--sl-muted)" }
                }
                title="Hide"
              >
                <EyeOff className="w-3 h-3" />
              </button>
            </div>
          ) : (
            <span className="text-[10px] sl-mono sl-muted">{ev.genre || "Copenhagen"}</span>
          )}

          <div className="flex items-center gap-1">
            {isMatched && onJumpToGalaxy && ev.matched_artist && (
              <button
                onClick={() => onJumpToGalaxy(ev.matched_artist)}
                className="sl-btn-ghost p-1 hover:text-[var(--sl-accent)]"
                title={`Locate ${ev.matched_artist} in Galaxy`}
              >
                <Compass className="w-3.5 h-3.5" />
              </button>
            )}
            <a
              href={ev.ticket_url || ev.event_url}
              target="_blank"
              rel="noreferrer"
              className="sl-btn-ghost flex items-center gap-1 px-2.5 py-1 font-medium"
              style={{ color: "var(--sl-accent)" }}
            >
              {locked ? "Info" : "Tickets"} <ExternalLink className="w-3 h-3" />
            </a>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Unified Top Status Strip + Filters */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="sl-pill-bar flex flex-wrap items-center gap-1 p-1 text-xs">
          {[
            ["mine", `Mine (${counts.mine})`, "good"],
            ["inbox", `Radar Inbox (${counts.inbox})`, "accent"],
            ["hidden", `Hidden (${counts.hidden})`, "muted"],
            ["all_venues", `All Venues (${data?.all_count || 0})`, "muted"],
          ].map(([k, lbl, tone]) => {
            const active = filter === k;
            const activeStyle =
              tone === "good"
                ? { background: "var(--sl-good)", color: "var(--sl-good-fg)" }
                : tone === "accent"
                  ? { background: "var(--sl-accent)", color: "var(--sl-accent-fg)" }
                  : { background: "var(--sl-surface-2)", color: "var(--sl-text)" };
            return (
              <button
                key={k}
                onClick={() => setFilter(k)}
                className="px-3 py-1.5 rounded font-medium transition"
                style={active ? activeStyle : { color: "var(--sl-muted)" }}
              >
                {lbl}
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <select
            value={venueFilter}
            onChange={e => setVenueFilter(e.target.value)}
            className="sl-input text-xs px-2.5 py-1.5"
          >
            <option value="">All Venues ({data?.venues?.length || 0})</option>
            {(data?.venues || []).map(v => (
              <option key={v.name} value={v.name}>
                {v.name} ({v.count})
              </option>
            ))}
          </select>

          <div className="relative">
            <Search className="w-3.5 h-3.5 sl-muted absolute left-2.5 top-2" />
            <input
              value={query}
              onChange={e => setQuery(e.target.value)}
              placeholder="Filter artist or venue..."
              className="sl-input text-xs pl-8 pr-3 py-1.5 w-44"
            />
          </div>

          {data?.calendar_synced_at && (
            <span className="text-[11px] sl-mono sl-muted hidden xl:flex items-center gap-1 px-1">
              <CalendarCheck className="w-3.5 h-3.5" style={{ color: "var(--sl-good)" }} />
              GCal {data.calendar_synced_at.slice(5, 10)}
            </span>
          )}

          <button
            onClick={refreshVenues}
            disabled={refreshing}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded font-medium transition disabled:opacity-50"
            style={{ border: "1px solid var(--sl-accent-border)", background: "var(--sl-accent-soft)", color: "var(--sl-accent)" }}
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin" : ""}`} />
            {refreshing ? "Scanning..." : "Refresh Shows"}
          </button>
        </div>
      </div>

      {/* Post-Gig Seen Live Check-In Banner */}
      {data?.past_unlogged?.length > 0 && (
        <div
          className="sl-panel p-3.5 space-y-2 text-xs"
          style={{ borderColor: "var(--sl-accent-2-border)", background: "var(--sl-accent-2-soft)" }}
        >
          <div className="flex items-center gap-2 font-medium" style={{ color: "var(--sl-accent-2)" }}>
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>Post-Gig Check-In — mark attended shows Seen Live ✓:</span>
          </div>
          <div className="space-y-1.5">
            {data.past_unlogged.map(ev => (
              <div key={ev.show_id} className="sl-panel-sub px-3 py-2 flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <span className="font-semibold">{ev.artist}</span>
                  <span className="sl-muted">
                    {" "}
                    · {ev.venue} · {ev.event_date}
                  </span>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <select
                    value={ratingDrafts[ev.show_id] ?? ""}
                    onChange={e => setRatingDrafts(prev => ({ ...prev, [ev.show_id]: e.target.value }))}
                    className="sl-input text-[11px] px-2 py-1"
                  >
                    <option value="">Rating (opt.)</option>
                    {[10, 9.5, 9, 8.5, 8, 7.5, 7, 6, 5].map(r => (
                      <option key={r} value={r}>
                        {r}/10
                      </option>
                    ))}
                  </select>
                  <button
                    disabled={loggingShowId === ev.show_id}
                    onClick={() => logAttendedShow(ev)}
                    className="sl-btn-good px-2.5 py-1 text-[11px] flex items-center gap-1 disabled:opacity-50"
                  >
                    <CheckCircle2 className="w-3 h-3" />
                    {loggingShowId === ev.show_id ? "Saving..." : "Seen Live ✓"}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Compact Chronological Monthly List View */}
      {!data ? (
        <div className="sl-panel py-16 text-center text-xs sl-muted">Loading Copenhagen concert radar...</div>
      ) : !groupedByMonth.length ? (
        <div className="sl-panel py-16 text-center space-y-2">
          <p className="text-sm">No concerts match this view.</p>
          {filter === "mine" && (
            <p className="text-xs sl-muted">
              Switch to <strong>Radar Inbox</strong> and click <strong>Ticket</strong> or <strong>★</strong> on any gig to track it here.
            </p>
          )}
        </div>
      ) : (
        <div className="space-y-5">
          {groupedByMonth.map(group => (
            <section key={group.key} className="space-y-2.5">
              <div className="flex items-center gap-2 px-1">
                <h3
                  className="sl-mono text-xs font-semibold uppercase tracking-wider"
                  style={{ color: filter === "mine" ? "var(--sl-good)" : "var(--sl-accent)" }}
                >
                  {group.heading}
                </h3>
                <span className="text-[10px] sl-mono sl-muted">({group.items.length})</span>
                <div className="flex-1 h-px" style={{ background: "var(--sl-border)" }} />
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                {group.items.map((ev, idx) => renderShowCard(ev, idx))}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
