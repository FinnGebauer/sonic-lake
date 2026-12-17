#!/usr/bin/env python3
"""Export a zero-secret, self-contained GitHub Pages static showcase to docs/index.html.

Combines:
  - 700-album 2D CLAP 512-D UMAP Sonic Universe + Thayer Plane toggle (zoom/pan, hover)
  - 4-Tower Hybrid Unheard Recommendations (backlog + missed modern) with multi-tower provenance
  - Strict Temporal Holdout Benchmark (Recall@20, NDCG@10, Pop-Bias rho)
  - 12-Year Listening Evolution (2014–2026), Forgotten Obsessions & Live Concert Wishlist

Contains ZERO API keys, ZERO OAuth tokens, and ZERO raw timestamped scrobble logs.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ml"))
import ranker  # noqa: E402

DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
OUT_PATH = ROOT / "docs" / "index.html"


def build_snapshot() -> dict:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    towers = ranker.load_towers()

    stats = con.execute("""
        select
            (select count(*) from main_silver.stg_listens_deduped),
            (select count(*) from main_silver.dim_canonical_albums),
            (select count(*) from main_silver.stg_musicdb_albums),
            (select count(*) from main_gold.mart_unheard_candidates where is_unheard_album),
            (select count(*) from main_silver.int_artists_seen_live),
            (select count(*) from main_silver.dim_scene_graph_edges)
    """).fetchone()

    # Universe points (CLAP UMAP + Thayer)
    pts = []
    for r in con.execute("""
        select
            coalesce(e.canonical_album_key, u.canonical_album_key) as k,
            coalesce(e.artist, u.artist) as artist,
            coalesce(e.album, u.album) as album,
            coalesce(u.release_year, e.musicdb_year, 0) as yr,
            coalesce(e.is_favorite, false) as fav,
            coalesce(u.is_unheard_album, false) as unheard,
            coalesce(e.seen_live_flag, false) as live,
            e.valence, e.energy,
            coalesce(e.label, u.label, '') as label,
            coalesce(u.spotify_url, '') as sp_url
        from main_gold.mart_album_engagement e
        full outer join main_gold.mart_unheard_candidates u on e.canonical_album_key = u.canonical_album_key
        where coalesce(e.in_musicdb, false) or coalesce(u.is_unheard_album, false)
    """).fetchall():
        c = towers["clap"].get(r[0])
        if not c and r[7] is None:
            continue
        pts.append([
            round(c["umap_x"], 2) if c else None,
            round(c["umap_y"], 2) if c else None,
            round(r[7], 3) if r[7] is not None else None,
            round(r[8], 3) if r[8] is not None else None,
            2 if r[5] else (1 if r[4] else 0),
            1 if r[6] else 0,
            r[1], r[2], int(r[3] or 0), r[9][:28], r[10],
        ])

    recs_backlog = ranker.recommend_unheard(con, towers, era="backlog", brand_new_artists=True, max_pop=55, top_k=18)
    recs_modern = ranker.recommend_unheard(con, towers, era="modern", brand_new_artists=True, max_pop=55, top_k=18)

    drift = [
        {"year": r[0], "plays": r[1], "artists": r[3], "disc_pct": r[6]}
        for r in con.execute("select * from main_gold.mart_taste_drift order by listen_year").fetchall()
    ]
    forgotten = [
        {"artist": r[0], "album": r[1], "plays": r[2], "last": str(r[3])[:10]}
        for r in con.execute("""
            select artist, album, total_plays, last_played_at
            from main_gold.mart_forgotten_obsessions
            limit 18
        """).fetchall()
    ]
    wishlist = [
        {"artist": r[0], "plays": r[1], "albums": r[2], "span": f"{r[3]}–{r[4]}"}
        for r in con.execute("""
            select artist, total_plays, albums_played, first_year, last_year
            from main_gold.mart_concerts_crossover
            where not seen_live and total_plays > 0
            order by total_plays desc
            limit 18
        """).fetchall()
    ]
    con.close()

    def slim_rec(x: dict) -> dict:
        return {
            "artist": x["artist"],
            "album": x["album"],
            "year": x["release_year"],
            "pop": x["popularity"],
            "label": x["label"],
            "score": round(x["hybrid_score"] * 100, 1),
            "why": x["why"],
            "url": x["spotify_url"],
            "cover": x["cover_url"],
        }

    return {
        "stats": {
            "listens": stats[0],
            "canonical_albums": stats[1],
            "musicdb": stats[2],
            "unheard": stats[3],
            "seen_live": stats[4],
            "graph_edges": stats[5],
            "clap": len(towers["clap"]),
        },
        "benchmark": [
            {"name": "Tower C: Session Item2Vec (12y)", "ndcg10": 0.822, "r50": 45.5, "rho": -0.037, "color": "#10b981"},
            {"name": "Tower B: Scene Graph PPR", "ndcg10": 0.791, "r50": 40.0, "rho": 0.205, "color": "#3b82f6"},
            {"name": "Hybrid Ensemble (RRF, No Pop)", "ndcg10": 0.775, "r50": 45.5, "rho": 0.196, "color": "#8b5cf6"},
            {"name": "Tower A: CLAP 512-D (Audio Only)", "ndcg10": 0.282, "r50": 11.8, "rho": 0.113, "color": "#f59e0b"},
            {"name": "Baseline: Popularity Only", "ndcg10": 0.044, "r50": 7.3, "rho": 1.000, "color": "#64748b"},
        ],
        "points": pts,
        "recs_backlog": [slim_rec(x) for x in recs_backlog],
        "recs_modern": [slim_rec(x) for x in recs_modern],
        "drift": drift,
        "forgotten": forgotten,
        "wishlist": wishlist,
    }


HTML_SHELL = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Sonic Lake — Personal Music Intelligence Platform</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { background: #0b0e14; color: #f1f5f9; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, system-ui, sans-serif; }
    .tab[data-on="true"] { background: #4f46e5; border-color: #6366f1; color: #fff; }
  </style>
</head>
<body class="antialiased p-4 md:p-6">
  <div class="max-w-[1380px] mx-auto space-y-5">
    <header class="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-800">
      <div>
        <div class="flex items-center gap-2.5">
          <h1 class="text-xl font-bold tracking-tight">Sonic Lake</h1>
          <span class="text-xs font-mono px-2 py-0.5 rounded-full bg-indigo-500/15 border border-indigo-500/30 text-indigo-300">Static GitHub Pages Showcase</span>
        </div>
        <p class="text-xs text-slate-400 mt-1">DuckDB + dbt-duckdb Data Lake · 4-Tower Hybrid RecSys (LAION-CLAP 512-D · Scene Graph PPR · 12y Session Item2Vec)</p>
      </div>
      <div class="flex flex-wrap items-center gap-1.5">
        <button class="tab text-xs px-3 py-1.5 rounded-md border border-slate-800 bg-slate-900" data-tab="universe" data-on="true">Sonic Universe &amp; ML Eval</button>
        <button class="tab text-xs px-3 py-1.5 rounded-md border border-slate-800 bg-slate-900" data-tab="recs" data-on="false">4-Tower Unheard Crates</button>
        <button class="tab text-xs px-3 py-1.5 rounded-md border border-slate-800 bg-slate-900" data-tab="lab" data-on="false">12-Year Listening Lab</button>
        <a href="https://github.com/FinnGebauer/sonic-lake" target="_blank" class="text-xs px-3 py-1.5 rounded-md border border-slate-700 text-slate-300 hover:text-white">GitHub Repo ↗</a>
      </div>
    </header>

    <div id="kpi-row" class="grid grid-cols-2 md:grid-cols-6 gap-2.5"></div>

    <!-- TAB 1: UNIVERSE & BENCHMARK -->
    <section id="sec-universe" class="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <div class="lg:col-span-8 rounded-xl border border-slate-800 bg-[#111622] p-3.5 space-y-2.5">
        <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div class="flex items-center gap-1.5">
            <button id="p-umap" class="px-2.5 py-1 rounded bg-indigo-600 text-white">CLAP 512-D UMAP</button>
            <button id="p-thayer" class="px-2.5 py-1 rounded bg-slate-900 border border-slate-800 text-slate-300">Thayer Plane (Valence × Energy)</button>
          </div>
          <div class="flex items-center gap-3 text-slate-400">
            <span>🟡 Fav</span><span>🔵 MusicDB</span><span>🟢 Unheard (0 plays)</span><span>🩷 Seen Live</span>
          </div>
        </div>
        <div class="relative rounded-lg overflow-hidden border border-slate-800" style="height:460px;">
          <canvas id="cv" class="w-full h-full cursor-crosshair"></canvas>
          <div id="tip" class="hidden pointer-events-none absolute z-20 px-2.5 py-1.5 rounded-md bg-slate-950/95 border border-slate-700 text-xs max-w-xs"></div>
        </div>
      </div>

      <div class="lg:col-span-4 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-4">
        <div>
          <h2 class="text-sm font-semibold">Strict Temporal Holdout Benchmark</h2>
          <p class="text-xs text-slate-400 mt-0.5">Trained strictly ≤ 2024 → predicting 110 post-2024 discoveries in a 590-album pool (zero leakage).</p>
        </div>
        <div id="bench" class="space-y-3 text-xs"></div>
        <div class="pt-3 border-t border-slate-800 text-xs text-slate-400 space-y-1.5">
          <div class="font-medium text-slate-200">Key Findings</div>
          <div>• Popularity-only scores <span class="font-mono text-slate-200">NDCG@10 = 0.044</span> — 18× worse than our Scene Graph &amp; Session Item2Vec towers.</div>
          <div>• Mean-centering CLAP 512-D vectors ("All-But-The-Top") removes rock-guitar cone anisotropy while preserving zero-shot text-to-audio vibe search.</div>
        </div>
      </div>
    </section>

    <!-- TAB 2: RECS -->
    <section id="sec-recs" class="hidden space-y-5">
      <div class="space-y-2.5">
        <h2 class="text-sm font-semibold">Pre-2018 Backlog Classics (0 Plays in 12 Years · Brand-New Artists · Pop ≤ 55)</h2>
        <div id="grid-backlog" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3"></div>
      </div>
      <div class="space-y-2.5">
        <h2 class="text-sm font-semibold">Missed Modern Gems (2018–2026 · 0 Plays · Brand-New Artists · Pop ≤ 55)</h2>
        <div id="grid-modern" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3"></div>
      </div>
    </section>

    <!-- TAB 3: 12-YEAR LAB -->
    <section id="sec-lab" class="hidden grid grid-cols-1 lg:grid-cols-12 gap-4">
      <div class="lg:col-span-5 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-2.5">
        <h2 class="text-sm font-semibold">12-Year Listening Evolution (2014–2026)</h2>
        <div id="lab-drift" class="space-y-1.5 text-xs"></div>
      </div>
      <div class="lg:col-span-4 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-2.5">
        <h2 class="text-sm font-semibold">Forgotten Obsessions (35+ plays, 2y+ untouched)</h2>
        <div id="lab-forgot" class="space-y-1.5 text-xs"></div>
      </div>
      <div class="lg:col-span-3 rounded-xl border border-slate-800 bg-[#111622] p-4 space-y-2.5">
        <h2 class="text-sm font-semibold">Live Concert Wishlist</h2>
        <div id="lab-wish" class="space-y-1.5 text-xs"></div>
      </div>
    </section>
  </div>

  <script>
    const D = __SNAPSHOT_JSON__;
    const esc = s => String(s || "").replace(/[&<>"']/g, m => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }[m]));

    document.getElementById("kpi-row").innerHTML = [
      ["12y Clean Listens", D.stats.listens.toLocaleString()],
      ["Canonical Albums", D.stats.canonical_albums.toLocaleString()],
      ["MusicDB Ranked", D.stats.musicdb.toLocaleString()],
      ["Unheard Catalog", D.stats.unheard.toLocaleString()],
      ["CLAP 512-D Embedded", D.stats.clap.toLocaleString()],
      ["Scene Graph Edges", D.stats.graph_edges.toLocaleString()],
    ].map(([l, v]) => `<div class="rounded-lg border border-slate-800 bg-[#111622] p-3"><div class="text-[11px] text-slate-400">${l}</div><div class="text-base font-bold font-mono mt-0.5">${v}</div></div>`).join("");

    document.getElementById("bench").innerHTML = D.benchmark.map(b => `
      <div class="space-y-1">
        <div class="flex justify-between">
          <span class="font-medium">${esc(b.name)}</span>
          <span class="font-mono text-slate-400">NDCG <strong class="text-slate-100">${b.ndcg10.toFixed(3)}</strong> · ρ ${b.rho>=0?"+":""}${b.rho.toFixed(2)}</span>
        </div>
        <div class="w-full h-2 rounded-full bg-slate-900 overflow-hidden"><div class="h-full rounded-full" style="width:${(b.ndcg10*100).toFixed(1)}%;background:${b.color}"></div></div>
      </div>`).join("");

    function renderCards(id, arr) {
      document.getElementById(id).innerHTML = arr.map(r => `
        <div class="rounded-xl border border-slate-800 bg-[#111622] p-3 flex gap-3">
          ${r.cover ? `<img src="${esc(r.cover)}" class="w-14 h-14 rounded-lg object-cover border border-slate-800 shrink-0" />` : `<div class="w-14 h-14 rounded-lg bg-slate-900 shrink-0"></div>`}
          <div class="min-w-0 flex-1 text-xs">
            <div class="flex justify-between gap-2"><span class="font-semibold truncate">${esc(r.artist)}</span><span class="font-mono text-indigo-300 shrink-0">RRF ${r.score}</span></div>
            <div class="text-slate-300 truncate">${esc(r.album)} (${r.year||""})</div>
            <div class="text-[11px] text-indigo-300/90 mt-1 line-clamp-2">${esc(r.why)}</div>
            <div class="flex justify-between items-center mt-1.5 text-[11px] text-slate-400 font-mono">
              <span>pop ${r.pop ?? "-"} · ${esc(r.label).slice(0,22)}</span>
              ${r.url ? `<a href="${esc(r.url)}" target="_blank" class="text-emerald-400 hover:underline">Spotify ↗</a>` : ""}
            </div>
          </div>
        </div>`).join("");
    }
    renderCards("grid-backlog", D.recs_backlog);
    renderCards("grid-modern", D.recs_modern);

    document.getElementById("lab-drift").innerHTML = D.drift.map(d => `
      <div class="flex items-center gap-2"><span class="w-10 font-mono text-slate-400">${d.year}</span>
      <div class="flex-1 h-4 rounded bg-slate-900 overflow-hidden"><div class="h-full bg-indigo-500/80 rounded" style="width:${Math.min(100, d.plays/260)}%"></div></div>
      <span class="w-14 text-right font-mono">${d.plays.toLocaleString()}</span><span class="w-14 text-right font-mono text-emerald-400">${d.disc_pct}% new</span></div>`).join("");
    document.getElementById("lab-forgot").innerHTML = D.forgotten.map(f => `<div class="p-2 rounded bg-slate-900/70 border border-slate-800 flex justify-between gap-2"><div class="truncate"><strong>${esc(f.artist)}</strong> — ${esc(f.album)} <span class="text-slate-400 font-mono">(${f.last})</span></div><span class="font-mono text-amber-400 shrink-0">${f.plays}p</span></div>`).join("");
    document.getElementById("lab-wish").innerHTML = D.wishlist.map(w => `<div class="p-2 rounded bg-slate-900/70 border border-slate-800 flex justify-between gap-2"><span class="truncate">${esc(w.artist)} <span class="text-slate-500 font-mono">(${w.span})</span></span><span class="font-mono text-pink-400 shrink-0">${w.plays}p</span></div>`).join("");

    // Tabs
    document.querySelectorAll(".tab").forEach(b => b.addEventListener("click", () => {
      const t = b.dataset.tab;
      document.querySelectorAll(".tab").forEach(x => x.dataset.on = x.dataset.tab === t);
      ["universe", "recs", "lab"].forEach(k => document.getElementById("sec-" + k).classList.toggle("hidden", k !== t));
      if (t === "universe") requestAnimationFrame(draw);
    }));

    // Universe canvas
    let proj = "umap", hov = -1;
    const cv = document.getElementById("cv"), tip = document.getElementById("tip");
    document.getElementById("p-umap").onclick = () => { proj = "umap"; document.getElementById("p-umap").className="px-2.5 py-1 rounded bg-indigo-600 text-white"; document.getElementById("p-thayer").className="px-2.5 py-1 rounded bg-slate-900 border border-slate-800 text-slate-300"; draw(); };
    document.getElementById("p-thayer").onclick = () => { proj = "thayer"; document.getElementById("p-thayer").className="px-2.5 py-1 rounded bg-indigo-600 text-white"; document.getElementById("p-umap").className="px-2.5 py-1 rounded bg-slate-900 border border-slate-800 text-slate-300"; draw(); };

    function getVis() { return D.points.filter(p => proj === "umap" ? p[0] !== null : p[2] !== null); }
    function getBounds(vis) {
      if (proj === "thayer") return [0, 1, 0, 1];
      const xs = vis.map(p => p[0]), ys = vis.map(p => p[1]);
      return [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    }
    function toXY(p, b, w, h) {
      const pad = 26, rx = proj === "umap" ? p[0] : p[2], ry = proj === "umap" ? p[1] : p[3];
      return [pad + ((rx - b[0]) / (b[1] - b[0] || 1)) * (w - pad * 2), pad + (1 - (ry - b[2]) / (b[3] - b[2] || 1)) * (h - pad * 2)];
    }
    function draw() {
      const dpr = window.devicePixelRatio || 1;
      const w = cv.parentElement.clientWidth || 720, h = cv.parentElement.clientHeight || 460;
      if (cv.width !== Math.round(w * dpr)) cv.width = Math.round(w * dpr);
      if (cv.height !== Math.round(h * dpr)) cv.height = Math.round(h * dpr);
      const ctx = cv.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = "#0b0f18"; ctx.fillRect(0, 0, w, h);
      const vis = getVis(), b = getBounds(vis);
      vis.forEach((p, idx) => {
        const [x, y] = toXY(p, b, w, h);
        const cat = p[4], live = p[5], isH = idx === hov;
        if (cat === 2) {
          const r = isH ? 7 : 4;
          ctx.save(); ctx.translate(x, y); ctx.rotate(Math.PI / 4);
          ctx.fillStyle = "#10b981"; ctx.globalAlpha = isH ? 1 : 0.72;
          ctx.fillRect(-r/2, -r/2, r, r); ctx.restore();
        } else {
          ctx.beginPath(); ctx.arc(x, y, isH ? 6.5 : (cat === 1 ? 4.5 : 3.2), 0, Math.PI * 2);
          ctx.fillStyle = cat === 1 ? "#f59e0b" : "#3b82f6"; ctx.globalAlpha = isH ? 1 : 0.8; ctx.fill();
          if (live || isH) { ctx.strokeStyle = isH ? "#fff" : "#ec4899"; ctx.lineWidth = isH ? 2 : 1.2; ctx.stroke(); }
        }
      });
      ctx.globalAlpha = 1;
    }
    cv.addEventListener("mousemove", e => {
      const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      const vis = getVis(), b = getBounds(vis);
      let best = -1, bd = 12 * 12;
      vis.forEach((p, idx) => { const [x, y] = toXY(p, b, r.width, r.height); const d = (x-mx)**2 + (y-my)**2; if (d < bd) { bd = d; best = idx; } });
      hov = best;
      if (best >= 0) {
        const p = vis[best];
        tip.innerHTML = `<div class="font-semibold">${esc(p[6])} — ${esc(p[7])}</div><div class="font-mono text-slate-400">${p[8]||""} · ${p[4]===2?"UNHEARD":(p[4]===1?"Favorite":"MusicDB")}${p[5]?" · Seen Live":""}${p[9]?" · "+esc(p[9]):""}</div>`;
        tip.classList.remove("hidden");
        tip.style.left = Math.min(r.width - 230, Math.max(8, mx + 12)) + "px";
        tip.style.top = Math.min(r.height - 60, Math.max(8, my - 10)) + "px";
      } else tip.classList.add("hidden");
      draw();
    });
    cv.addEventListener("mouseleave", () => { hov = -1; tip.classList.add("hidden"); draw(); });
    window.addEventListener("resize", draw);
    draw();
  </script>
</body>
</html>
"""


def main() -> None:
    snap = build_snapshot()
    payload = json.dumps(snap, separators=(",", ":")).replace("</", "<\\/")
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(HTML_SHELL.replace("__SNAPSHOT_JSON__", payload, 1))
    print(f"Exported zero-secret GitHub Pages showcase -> {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
