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
  MapPin,
  Info,
  Radar,
  Undo2,
} from "lucide-react";

function formatMonthHeading(dateStr) {
  if (!dateStr || dateStr.length < 7) return "Date TBA";
  const [y, m] = dateStr.split("-").map(Number);
  const d = new Date(y, (m || 1) - 1, 1);
  return d.toLocaleDateString("en-US", { month: "long", year: "numeric" });
}

function formatMonthShort(ym) {
  if (!ym || ym.length < 7) return "TBA";
  const [y, m] = ym.split("-").map(Number);
  const d = new Date(y, (m || 1) - 1, 1);
  return d.toLocaleDateString("en-US", { month: "short" });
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
  const wks = Math.round(diff / 7);
  return `in ${wks}w`;
}

export default function ConcertsView() {
  const [data, setData] = useState(null);
  const [wishlist, setWishlist] = useState([]);
  const [activeOnlyWishlist, setActiveOnlyWishlist] = useState(true);

  // Top-level mode: 'calendar' (My Concert Calendar: purchased tickets!) vs 'radar' (Show Discovery!)
  const [mode, setMode] = useState("radar"); // 'radar' | 'calendar'
  const [includeInterestedInCal, setIncludeInterestedInCal] = useState(false);

  // Radar sub-filters
  const [radarFilter, setRadarFilter] = useState("inbox"); // 'inbox' | 'interested' | 'hidden' | 'all_venues'
  const [venueFilter, setVenueFilter] = useState("");
  const [query, setQuery] = useState("");
  const [refreshing, setRefreshing] = useState(false);

  async function loadConcerts(includeAll = false) {
    const qs = new URLSearchParams({ include_all: String(includeAll) });
    const res = await fetch(`/api/copenhagen-tours?${qs}`).then(r => r.json());
    setData(res);
  }

  useEffect(() => {
    loadConcerts(false);
    fetch("/api/listening-lab")
      .then(r => r.json())
      .then(d => setWishlist(d?.live_wishlist || []))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (mode === "radar" && radarFilter === "all_venues" && data && !(data.all_events?.length)) {
      loadConcerts(true);
    }
  }, [mode, radarFilter]);

  async function refreshVenues() {
    setRefreshing(true);
    try {
      await fetch("/api/copenhagen-tours/refresh", { method: "POST" });
      await loadConcerts(mode === "radar" && radarFilter === "all_venues");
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
    await loadConcerts(mode === "radar" && radarFilter === "all_venues");
  }

  const isTicketedShow = ev => {
    if (ev.rsvp_status === "hidden" || ev.rsvp_status === "cant_go") return false;
    const onCal = ev.calendar_status === "on_calendar" || ev.calendar_status === "on_calendar_with_conflict";
    return ev.rsvp_status === "ticket" || onCal;
  };

  const counts = useMemo(() => {
    const ms = data?.matches || [];
    let tickets = 0, inbox = 0, interested = 0, hidden = 0;
    for (const m of ms) {
      const st = m.rsvp_status;
      if (isTicketedShow(m)) {
        tickets++;
      } else if (st === "hidden" || st === "cant_go") {
        hidden++;
      } else {
        inbox++;
        if (st === "interested") interested++;
      }
    }
    return { tickets, inbox, interested, hidden };
  }, [data]);

  const calendarShows = useMemo(() => {
    if (!data) return [];
    return (data.matches || []).filter(ev => {
      if (isTicketedShow(ev)) return true;
      if (includeInterestedInCal && ev.rsvp_status === "interested") return true;
      return false;
    });
  }, [data, includeInterestedInCal]);

  const radarShows = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    if (radarFilter === "all_venues") {
      return (data.all_events || []).filter(ev => {
        if (venueFilter && ev.venue_group !== venueFilter && ev.venue !== venueFilter) return false;
        if (q && !`${ev.title} ${ev.subtitle} ${ev.venue}`.toLowerCase().includes(q)) return false;
        return true;
      });
    }
    return (data.matches || []).filter(ev => {
      const st = ev.rsvp_status;
      // Shows with purchased tickets (or on Google Calendar) live cleanly in My Concert Calendar!
      if (isTicketedShow(ev)) return false;
      if (radarFilter === "inbox" && (st === "hidden" || st === "cant_go")) return false;
      if (radarFilter === "interested" && st !== "interested") return false;
      if (radarFilter === "hidden" && st !== "hidden" && st !== "cant_go") return false;
      if (venueFilter && ev.venue_group !== venueFilter && ev.venue !== venueFilter) return false;
      if (q && !`${ev.matched_artist} ${ev.title} ${ev.subtitle} ${ev.venue}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [data, radarFilter, venueFilter, query]);

  const activeList = mode === "calendar" ? calendarShows : radarShows;

  const groupedByMonth = useMemo(() => {
    const groups = [];
    const map = new Map();
    for (const ev of activeList) {
      const key = ev.event_date ? ev.event_date.slice(0, 7) : "TBA";
      if (!map.has(key)) {
        const g = { key, heading: formatMonthHeading(ev.event_date), items: [] };
        map.set(key, g);
        groups.push(g);
      }
      map.get(key).items.push(ev);
    }
    return groups;
  }, [activeList]);

  const calMonthSummary = useMemo(() => {
    const map = new Map();
    for (const ev of calendarShows) {
      if (!ev.event_date) continue;
      const ym = ev.event_date.slice(0, 7);
      const entry = map.get(ym) || { ym, tickets: 0, interested: 0 };
      if (isTicketedShow(ev)) entry.tickets++;
      else entry.interested++;
      map.set(ym, entry);
    }
    return Array.from(map.values());
  }, [calendarShows]);

  const visibleWishlist = useMemo(() => {
    return activeOnlyWishlist ? wishlist.filter(w => !w.ended) : wishlist;
  }, [wishlist, activeOnlyWishlist]);

  return (
    <div className="space-y-4">
      {/* Top Mode Switcher: My Concert Calendar vs Show Radar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1.5 rounded-lg bg-[#111622] border border-slate-800 p-1 text-xs">
          <button
            onClick={() => setMode("calendar")}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md font-medium transition ${
              mode === "calendar" ? "bg-emerald-600 text-white" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Ticket className="w-3.5 h-3.5" /> My Concert Calendar
            <span className={`text-[10px] font-mono px-1.5 py-0 rounded-full ${
              mode === "calendar" ? "bg-emerald-950/70 text-emerald-100" : "bg-emerald-500/15 text-emerald-300"
            }`}>
              {counts.tickets}
            </span>
          </button>
          <button
            onClick={() => setMode("radar")}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md font-medium transition ${
              mode === "radar" ? "bg-pink-600 text-white" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Radar className="w-3.5 h-3.5" /> Show Radar
            <span className={`text-[10px] font-mono px-1.5 py-0 rounded-full ${
              mode === "radar" ? "bg-pink-950/70 text-pink-100" : "bg-pink-500/15 text-pink-300"
            }`}>
              {counts.inbox}
            </span>
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {data?.calendar_synced_at && (
            <span className="text-[11px] font-mono px-2.5 py-1 rounded-md bg-slate-900 border border-slate-800 text-slate-400 flex items-center gap-1.5">
              <CalendarCheck className="w-3.5 h-3.5 text-emerald-400" />
              Google Calendar synced {data.calendar_synced_at.slice(0, 10)}
            </span>
          )}
          <button
            onClick={refreshVenues}
            disabled={refreshing}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-pink-500/40 bg-pink-500/10 hover:bg-pink-500/20 disabled:opacity-50 text-pink-200 font-medium transition"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? "animate-spin" : ""}`} />
            {refreshing ? "Scanning 48 Venues..." : "Refresh Shows"}
          </button>
        </div>
      </div>

      {/* Mode A: MY CONCERT CALENDAR */}
      {mode === "calendar" ? (
        <div className="space-y-4">
          <div className="rounded-xl border border-emerald-500/25 bg-[#111622] p-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold flex items-center gap-2">
                <CalendarCheck className="w-4 h-4 text-emerald-400" /> My Concert Calendar
              </h2>
              <p className="text-xs text-slate-400 mt-0.5">
                Every show you&apos;ve marked <strong>Ticket</strong> (plus shows already detected on your Google Calendars) moves right here.
              </p>
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={includeInterestedInCal}
                onChange={e => setIncludeInterestedInCal(e.target.checked)}
                className="accent-amber-500"
              />
              Overlay ⭐ Interested shows ({counts.interested})
            </label>
          </div>

          {/* Month Count Strip */}
          {calMonthSummary.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              {calMonthSummary.map(m => (
                <div key={m.ym} className="px-3 py-1.5 rounded-lg bg-[#111622] border border-slate-800 flex items-center gap-2 font-mono">
                  <span className="text-slate-300">{formatMonthShort(m.ym)} {m.ym.slice(2, 4)}</span>
                  {m.tickets > 0 && (
                    <span className="text-[11px] px-1.5 py-0 rounded bg-emerald-500/20 text-emerald-300">
                      {m.tickets} 🎟
                    </span>
                  )}
                  {m.interested > 0 && (
                    <span className="text-[11px] px-1.5 py-0 rounded bg-amber-500/20 text-amber-300">
                      +{m.interested} ⭐
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}

          {!groupedByMonth.length ? (
            <div className="rounded-xl border border-slate-800 bg-[#111622] py-16 text-center space-y-2">
              <p className="text-sm text-slate-300">Your Concert Calendar is empty right now.</p>
              <p className="text-xs text-slate-500">
                Switch to <strong>Show Radar</strong> and click <strong>Ticket</strong> on any gig you&apos;re going to — it&apos;ll move straight here.
              </p>
            </div>
          ) : (
            <div className="space-y-5">
              {groupedByMonth.map(group => (
                <section key={group.key} className="space-y-2.5">
                  <div className="flex items-center gap-2 px-1">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-emerald-300/90">{group.heading}</h3>
                    <span className="text-[10px] font-mono text-slate-500">({group.items.length})</span>
                    <div className="flex-1 h-px bg-slate-800/80" />
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                    {group.items.map(ev => {
                      const db = formatDayBadge(ev.event_date);
                      const locked = isTicketedShow(ev);
                      const onCal = ev.calendar_status === "on_calendar" || ev.calendar_status === "on_calendar_with_conflict";
                      const countdown = daysUntilLabel(ev.event_date);

                      return (
                        <div
                          key={ev.show_id}
                          className={`rounded-xl border p-4 flex flex-col justify-between gap-3 transition ${
                            locked
                              ? "border-emerald-500/50 bg-emerald-950/15"
                              : "border-amber-500/40 border-dashed bg-amber-950/10"
                          }`}
                        >
                          <div className="flex gap-3">
                            <div className={`w-13 px-2 shrink-0 rounded-lg border flex flex-col items-center justify-center py-1.5 text-center ${
                              locked ? "bg-emerald-950/50 border-emerald-500/40" : "bg-slate-950 border-amber-500/30"
                            }`}>
                              <span className="text-[10px] font-mono uppercase text-emerald-300 leading-none">{db.mon}</span>
                              <span className="text-lg font-bold font-mono text-white leading-tight mt-0.5">{db.day}</span>
                              <span className="text-[9px] font-mono text-slate-400 leading-none">{db.dow}</span>
                            </div>

                            <div className="min-w-0 flex-1 space-y-1">
                              <div className="flex items-start justify-between gap-2">
                                <div className="text-sm font-semibold text-white truncate">{ev.matched_artist}</div>
                                {countdown && (
                                  <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-900 border border-slate-700 text-cyan-300 shrink-0">
                                    {countdown}
                                  </span>
                                )}
                              </div>
                              <div className="text-xs text-slate-300 flex items-center gap-1.5">
                                <MapPin className="w-3 h-3 text-slate-400 shrink-0" />
                                <span className="truncate">{ev.venue}</span>
                                {ev.event_time && <span className="font-mono text-slate-400">· {ev.event_time}</span>}
                              </div>
                              {ev.subtitle && (
                                <div className="text-[11px] text-slate-400 truncate">Support: {ev.subtitle}</div>
                              )}
                              <div className="flex flex-wrap items-center gap-1.5 pt-1">
                                {locked ? (
                                  <span className="text-[10px] font-mono px-1.5 py-0 rounded bg-emerald-500/20 text-emerald-200 border border-emerald-500/40">
                                    {onCal ? "On Google Calendar" : "Ticket Confirmed"}
                                  </span>
                                ) : (
                                  <span className="text-[10px] font-mono px-1.5 py-0 rounded bg-amber-500/15 text-amber-200 border border-amber-500/40">
                                    Tentative · Interested
                                  </span>
                                )}
                                {ev.plays > 0 && (
                                  <span className="text-[10px] font-mono text-slate-400">{ev.plays}p</span>
                                )}
                              </div>
                            </div>
                          </div>

                          {ev.calendar_conflicts?.length > 0 && (
                            <div className="flex items-center gap-1.5 px-2 py-1 rounded-md bg-rose-500/10 border border-rose-500/30 text-[11px] text-rose-200">
                              <AlertTriangle className="w-3.5 h-3.5 shrink-0 text-rose-400" />
                              <span className="truncate">
                                Also on calendar: {ev.calendar_conflicts.map(c => c.title).join(" · ")}
                              </span>
                            </div>
                          )}

                          {ev.calendar_notes?.length > 0 && (
                            <div className="flex items-center gap-1.5 text-[10px] font-mono text-slate-400 px-0.5">
                              <Info className="w-3 h-3 text-slate-500 shrink-0" />
                              <span className="truncate">
                                Note: {ev.calendar_notes.map(n => `${n.title} [${n.calendar}]`).join(" · ")}
                              </span>
                            </div>
                          )}

                          <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-800/80 text-[11px]">
                            {locked ? (
                              ev.rsvp_status === "ticket" ? (
                                <button
                                  onClick={() => setRsvp(ev, "clear")}
                                  className="flex items-center gap-1 text-slate-400 hover:text-slate-200"
                                  title="Move back to Show Radar"
                                >
                                  <Undo2 className="w-3 h-3" /> Move back to Radar
                                </button>
                              ) : (
                                <span className="text-[10px] font-mono text-emerald-400/80">
                                  Synced from {ev.calendar_match?.calendar || "Google"} Calendar
                                </span>
                              )
                            ) : (
                              <button
                                onClick={() => setRsvp(ev, "ticket")}
                                className="flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-600 hover:bg-emerald-500 text-white font-medium"
                              >
                                <Ticket className="w-3 h-3" /> Confirm Ticket
                              </button>
                            )}
                            <a
                              href={ev.event_url || ev.ticket_url}
                              target="_blank"
                              rel="noreferrer"
                              className="flex items-center gap-1 text-slate-300 hover:text-white"
                            >
                              Show Info <ExternalLink className="w-3 h-3" />
                            </a>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </section>
              ))}
            </div>
          )}
        </div>
      ) : (
        /* Mode B: SHOW RADAR (Un-ticketed Discovery) */
        <div className="space-y-4">
          {/* Filter & Search Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-[#111622] px-4 py-2.5 text-xs">
            <div className="flex flex-wrap items-center gap-1.5">
              {[
                ["inbox", `Radar Inbox (${counts.inbox})`],
                ["interested", `⭐ Interested (${counts.interested})`],
                ["hidden", `Can't Go / Hidden (${counts.hidden})`],
                ["all_venues", `All 48 Venues (${data?.all_count || 0})`],
              ].map(([k, lbl]) => (
                <button
                  key={k}
                  onClick={() => setRadarFilter(k)}
                  className={`px-2.5 py-1 rounded-md border transition ${
                    radarFilter === k
                      ? k === "interested"
                        ? "bg-amber-600 border-amber-500 text-white"
                        : "bg-pink-600 border-pink-500 text-white"
                      : "bg-slate-900 border-slate-800 text-slate-300 hover:border-slate-700"
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                value={venueFilter}
                onChange={e => setVenueFilter(e.target.value)}
                className="text-xs px-2.5 py-1.5 rounded-md bg-slate-950 border border-slate-800 text-slate-200 focus:outline-none focus:border-pink-500"
              >
                <option value="">All Venues ({data?.venues?.length || 0})</option>
                {(data?.venues || []).map(v => (
                  <option key={v.name} value={v.name}>
                    {v.name} ({v.count})
                  </option>
                ))}
              </select>
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2" />
                <input
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  placeholder="Filter artist or venue..."
                  className="text-xs pl-8 pr-3 py-1.5 rounded-md bg-slate-950 border border-slate-800 text-slate-100 w-48 focus:outline-none focus:border-pink-500"
                />
              </div>
            </div>
          </div>

          {/* 2-Column Layout: Month-Grouped Radar (9 cols) + Touring Wishlist (3 cols) */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
            <div className="lg:col-span-9 space-y-5">
              {!data ? (
                <div className="py-16 text-center text-xs text-slate-400">Loading Copenhagen concert radar...</div>
              ) : !groupedByMonth.length ? (
                <div className="rounded-xl border border-slate-800 bg-[#111622] py-14 text-center text-xs text-slate-400">
                  No concerts in this view right now.
                </div>
              ) : (
                groupedByMonth.map(group => (
                  <section key={group.key} className="space-y-2.5">
                    <div className="flex items-center gap-2 px-1">
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">{group.heading}</h3>
                      <span className="text-[10px] font-mono text-slate-500">({group.items.length})</span>
                      <div className="flex-1 h-px bg-slate-800/80" />
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      {group.items.map((ev, idx) => {
                        const db = formatDayBadge(ev.event_date);
                        const isMatched = radarFilter !== "all_venues";
                        const st = ev.rsvp_status;
                        const hasConflict = ev.calendar_status === "conflict" || ev.calendar_status === "on_calendar_with_conflict";

                        const borderCls = st === "interested"
                          ? "border-amber-500/50 bg-amber-950/10"
                          : st === "cant_go" || st === "hidden"
                            ? "border-slate-800/60 bg-slate-950/50 opacity-65"
                            : "border-slate-800 bg-[#111622] hover:border-slate-700";

                        const tierBadge =
                          ev.match_tier === "wishlist"
                            ? { label: `NEVER SEEN LIVE · ${ev.plays}p`, cls: "bg-pink-500/15 text-pink-300 border-pink-500/35" }
                            : ev.match_tier === "favorite"
                              ? { label: `FAVORITE · ${ev.plays}p`, cls: "bg-amber-500/15 text-amber-300 border-amber-500/35" }
                              : ev.match_tier === "unheard_rec"
                                ? { label: "UNHEARD CRATE REC", cls: "bg-emerald-500/15 text-emerald-300 border-emerald-500/35" }
                                : ev.match_tier === "heard"
                                  ? { label: `HEARD · ${ev.plays}p`, cls: "bg-indigo-500/15 text-indigo-300 border-indigo-500/35" }
                                  : null;

                        return (
                          <div key={ev.show_id || `${ev.venue}-${ev.event_date}-${idx}`} className={`rounded-xl border p-3.5 flex flex-col justify-between gap-2.5 transition ${borderCls}`}>
                            <div className="flex gap-3">
                              <div className="w-12 shrink-0 rounded-lg bg-slate-950 border border-slate-800 flex flex-col items-center justify-center py-1.5 text-center">
                                <span className="text-[10px] font-mono uppercase text-cyan-400 leading-none">{db.mon}</span>
                                <span className="text-base font-bold font-mono text-slate-100 leading-tight mt-0.5">{db.day}</span>
                                <span className="text-[9px] font-mono text-slate-500 leading-none">{db.dow}</span>
                              </div>

                              <div className="min-w-0 flex-1 space-y-1">
                                <div className="flex items-start justify-between gap-2">
                                  <div className="min-w-0">
                                    <div className="text-sm font-semibold text-slate-100 truncate" title={ev.matched_artist || ev.title}>
                                      {ev.matched_artist || ev.title}
                                    </div>
                                    {isMatched && ev.title && ev.title.toLowerCase() !== (ev.matched_artist || "").toLowerCase() && (
                                      <div className="text-[11px] text-slate-400 truncate" title={ev.title}>
                                        Bill: {ev.title}
                                      </div>
                                    )}
                                    {ev.subtitle && (
                                      <div className="text-[11px] text-slate-400 truncate" title={ev.subtitle}>
                                        Support: {ev.subtitle}
                                      </div>
                                    )}
                                  </div>
                                  <div className="flex flex-col items-end gap-1 shrink-0">
                                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-200 max-w-[130px] truncate">
                                      {ev.venue}
                                    </span>
                                    {ev.event_time && (
                                      <span className="text-[10px] font-mono text-slate-500">{ev.event_time}</span>
                                    )}
                                  </div>
                                </div>

                                <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                                  {tierBadge && (
                                    <span className={`text-[10px] font-mono px-1.5 py-0 rounded border ${tierBadge.cls}`}>
                                      {tierBadge.label}
                                    </span>
                                  )}
                                  {ev.ticket_status === "sold_out" && (
                                    <span className="text-[10px] font-mono px-1.5 py-0 rounded bg-rose-500/15 text-rose-300 border border-rose-500/35">
                                      Sold Out
                                    </span>
                                  )}
                                  {ev.ticket_status === "few_tickets" && (
                                    <span className="text-[10px] font-mono px-1.5 py-0 rounded bg-amber-500/15 text-amber-200 border border-amber-500/35">
                                      Few Tickets
                                    </span>
                                  )}
                                </div>
                              </div>
                            </div>

                            {/* Google Calendar + Non-Blocking Notes + Same-Night Clashes */}
                            <div className="space-y-1 text-[11px]">
                              {hasConflict && ev.calendar_conflicts?.length > 0 && (
                                <div className="flex items-center gap-1.5 px-2 py-1 rounded-md bg-rose-500/10 border border-rose-500/30 text-rose-200">
                                  <AlertTriangle className="w-3.5 h-3.5 shrink-0 text-rose-400" />
                                  <span className="truncate">
                                    Calendar:{" "}
                                    {ev.calendar_conflicts
                                      .map(c => `${c.title}${c.all_day ? " (all day)" : c.start_time ? ` (${c.start_time})` : ""} [${c.calendar}]`)
                                      .join(" · ")}
                                  </span>
                                </div>
                              )}

                              {ev.calendar_status === "free" && (
                                <div className="flex items-center gap-1.5 text-[10px] font-mono text-slate-500 px-0.5">
                                  <Calendar className="w-3 h-3 text-emerald-500/70" /> Evening free
                                  {ev.calendar_notes?.length > 0 && (
                                    <span className="text-slate-500 truncate">
                                      · FYI: {ev.calendar_notes.map(n => n.title).join(", ")}
                                    </span>
                                  )}
                                </div>
                              )}

                              {isMatched && ev.same_night_clashes?.length > 0 && (
                                <div className="flex items-center gap-1.5 px-2 py-1 rounded-md bg-amber-500/10 border border-amber-500/30 text-amber-200">
                                  <Zap className="w-3.5 h-3.5 shrink-0 text-amber-400" />
                                  <span className="truncate">
                                    Same night:{" "}
                                    {ev.same_night_clashes
                                      .map(c => `${c.matched_artist} (${c.venue})${c.rsvp_status === "ticket" || c.on_calendar ? " 🎟" : ""}`)
                                      .join(" · ")}
                                  </span>
                                </div>
                              )}
                            </div>

                            {/* Actions / RSVP Footer */}
                            <div className="flex flex-wrap items-center justify-between gap-1.5 pt-2 border-t border-slate-800/80 text-[11px]">
                              {isMatched ? (
                                <div className="flex items-center gap-1">
                                  <button
                                    onClick={() => setRsvp(ev, "ticket")}
                                    className="flex items-center gap-1 px-2 py-1 rounded border border-slate-800 bg-slate-900/90 text-slate-300 hover:border-emerald-500/70 hover:bg-emerald-500/15 hover:text-emerald-200 transition"
                                    title="Bought ticket — moves show to My Concert Calendar!"
                                  >
                                    <Ticket className="w-3 h-3" /> Ticket
                                  </button>
                                  <button
                                    onClick={() => setRsvp(ev, "interested")}
                                    className={`flex items-center gap-1 px-2 py-1 rounded border transition ${
                                      st === "interested"
                                        ? "bg-amber-600 border-amber-400 text-white font-medium"
                                        : "border-slate-800 bg-slate-900/90 text-slate-300 hover:border-amber-500/60 hover:text-amber-200"
                                    }`}
                                    title="Interested"
                                  >
                                    <Star className="w-3 h-3" />
                                  </button>
                                  <button
                                    onClick={() => setRsvp(ev, "cant_go")}
                                    className={`flex items-center gap-1 px-2 py-1 rounded border transition ${
                                      st === "cant_go"
                                        ? "bg-rose-700 border-rose-500 text-white font-medium"
                                        : "border-slate-800 bg-slate-900/90 text-slate-400 hover:border-rose-500/60 hover:text-rose-200"
                                    }`}
                                    title="Can't go (clash / busy)"
                                  >
                                    <Ban className="w-3 h-3" />
                                  </button>
                                  <button
                                    onClick={() => setRsvp(ev, "hidden")}
                                    className={`flex items-center gap-1 px-2 py-1 rounded border transition ${
                                      st === "hidden"
                                        ? "bg-slate-700 border-slate-500 text-white"
                                        : "border-slate-800 bg-slate-900/90 text-slate-500 hover:text-slate-200"
                                    }`}
                                    title="Not interested / Hide"
                                  >
                                    <EyeOff className="w-3 h-3" />
                                  </button>
                                </div>
                              ) : (
                                <span className="text-[10px] font-mono text-slate-500">{ev.genre || "Copenhagen"}</span>
                              )}

                              <a
                                href={ev.ticket_url || ev.event_url}
                                target="_blank"
                                rel="noreferrer"
                                className="flex items-center gap-1 px-2.5 py-1 rounded bg-slate-900 border border-slate-700 hover:border-pink-500/60 text-pink-300 hover:text-pink-200 font-medium"
                              >
                                Tickets <ExternalLink className="w-3 h-3" />
                              </a>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </section>
                ))
              )}
            </div>

            {/* Right Side Rail: Touring-Only Live Wishlist */}
            <aside className="lg:col-span-3 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-2.5 lg:sticky lg:top-20">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">Live Wishlist</h3>
                <button
                  onClick={() => setActiveOnlyWishlist(v => !v)}
                  className={`text-[10px] font-mono px-2 py-0.5 rounded border transition ${
                    activeOnlyWishlist
                      ? "border-emerald-500/60 bg-emerald-500/15 text-emerald-300"
                      : "border-slate-700 bg-slate-900 text-slate-400"
                  }`}
                  title="Hide disbanded bands & deceased artists"
                >
                  {activeOnlyWishlist ? "Touring Only" : "All Acts"}
                </button>
              </div>
              <p className="text-[11px] text-slate-400">
                Most-played artists you&apos;ve never seen live yet.
              </p>
              <div className="max-h-[620px] overflow-y-auto space-y-1.5 pr-1 text-xs">
                {visibleWishlist.slice(0, 40).map(w => (
                  <div
                    key={w.artist}
                    className={`p-2 rounded-lg border flex items-center justify-between gap-2 ${
                      w.ended ? "bg-slate-950/60 border-slate-800/60 opacity-60" : "bg-slate-900/70 border-slate-800"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="font-medium truncate flex items-center gap-1.5">
                        <span className="truncate">{w.artist}</span>
                        {w.ended && (
                          <span className="text-[9px] font-mono px-1 rounded bg-slate-800 text-slate-400 shrink-0">
                            {w.artist_type === "Person" ? "Deceased" : "Ended"}
                          </span>
                        )}
                      </div>
                      <div className="text-[10px] font-mono text-slate-500">{w.span} · {w.albums} albums</div>
                    </div>
                    <span className="font-mono text-pink-400 text-[11px] shrink-0">{w.plays}p</span>
                  </div>
                ))}
              </div>
            </aside>
          </div>
        </div>
      )}
    </div>
  );
}
