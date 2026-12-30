import { useCallback, useEffect, useState } from "react";
import { Activity, AlertTriangle, CheckCircle2, RefreshCw, X, XCircle } from "lucide-react";
import { getSystemStatus } from "../api/client";
import type { SystemStatusResponse } from "../types/api.generated";

interface SystemHealthDrawerProps {
  open: boolean;
  onClose: () => void;
  onStatusLoaded?: (status: SystemStatusResponse) => void;
}

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let idx = 0;
  let n = bytes;
  while (n >= 1024 && idx < units.length - 1) {
    n /= 1024;
    idx += 1;
  }
  return `${n >= 10 || idx === 0 ? n.toFixed(0) : n.toFixed(1)} ${units[idx]}`;
}

function formatUptime(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${r}s`;
  return `${r}s`;
}

function formatRelativeIso(iso: string | null | undefined): string {
  if (!iso) return "missing";
  const ms = Date.now() - Date.parse(iso);
  if (!Number.isFinite(ms)) return iso;
  const mins = Math.floor(ms / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 48) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  return `${days}d ago`;
}

const FRESHNESS_LABELS: Record<string, string> = {
  warehouse_duckdb: "DuckDB Warehouse",
  user_state_sqlite: "SQLite User State",
  vault_albums_parquet: "Owned Vault Index",
  label_radar_parquet: "Label Radar",
  copenhagen_matches_parquet: "Copenhagen Concerts",
  gcal_events_parquet: "Google Calendar",
  bandcamp_fan_parquet: "Bandcamp Collection",
};

export default function SystemHealthDrawer({
  open,
  onClose,
  onStatusLoaded,
}: SystemHealthDrawerProps) {
  const [status, setStatus] = useState<SystemStatusResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getSystemStatus();
      setStatus(data);
      onStatusLoaded?.(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load system status");
    } finally {
      setLoading(false);
    }
  }, [onStatusLoaded]);

  useEffect(() => {
    if (open) {
      void load();
    }
  }, [open, load]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const integrations = status
    ? [
        { label: "DuckDB Warehouse", ok: status.integrations.duckdb_ready },
        { label: "SQLite User State", ok: status.integrations.state_db_ready },
        { label: "Vault Library", ok: status.integrations.vault_library_exists },
        { label: "Spotify API", ok: status.integrations.spotify_configured },
        { label: "ListenBrainz Scrobble", ok: status.integrations.listenbrainz_token_configured },
      ]
    : [];

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end"
      style={{ background: "rgba(4, 6, 12, 0.65)", backdropFilter: "blur(4px)" }}
      onClick={onClose}
    >
      <div
        className="w-full max-w-[460px] h-full flex flex-col border-l sl-divider shadow-2xl overflow-hidden"
        style={{ background: "var(--sl-rail)" }}
        onClick={e => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-4 py-3.5 border-b sl-divider flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <Activity className="w-4 h-4 shrink-0" style={{ color: "var(--sl-accent)" }} />
            <div className="min-w-0">
              <div className="sl-display text-sm font-semibold flex items-center gap-2">
                <span>System Health</span>
                {status && (
                  <span
                    className="sl-mono text-[10px] px-1.5 py-0.5 rounded uppercase"
                    style={
                      status.status === "ok"
                        ? {
                            background: "var(--sl-good-soft)",
                            color: "var(--sl-good)",
                            border: "1px solid var(--sl-good-border)",
                          }
                        : {
                            background: "rgba(245, 158, 11, 0.14)",
                            color: "#fbbf24",
                            border: "1px solid rgba(245, 158, 11, 0.35)",
                          }
                    }
                  >
                    {status.status}
                  </span>
                )}
              </div>
              {status && (
                <div className="sl-mono text-[10px] sl-muted">
                  v{status.version} · uptime {formatUptime(status.uptime_s)}
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              onClick={() => void load()}
              disabled={loading}
              className="sl-btn-ghost p-1.5 disabled:opacity-40"
              title="Refresh diagnostics"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
            <button onClick={onClose} className="sl-btn-ghost p-1.5" title="Close (Esc)">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-4 space-y-5 text-xs">
          {error && (
            <div
              className="p-3 rounded border text-xs"
              style={{
                background: "rgba(239, 68, 68, 0.12)",
                borderColor: "rgba(239, 68, 68, 0.35)",
                color: "#fca5a5",
              }}
            >
              {error}
            </div>
          )}

          {status && (
            <>
              {/* Integrations */}
              <section className="space-y-2">
                <div className="sl-mono text-[10px] uppercase tracking-wider sl-muted">
                  Engine &amp; Integrations
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  {integrations.map(item => (
                    <div
                      key={item.label}
                      className="px-2.5 py-2 rounded border sl-divider flex items-center justify-between gap-2"
                      style={{ background: "var(--sl-surface)" }}
                    >
                      <span className="truncate text-[11px]">{item.label}</span>
                      {item.ok ? (
                        <CheckCircle2 className="w-3.5 h-3.5 shrink-0" style={{ color: "var(--sl-good)" }} />
                      ) : (
                        <XCircle className="w-3.5 h-3.5 shrink-0 sl-muted" />
                      )}
                    </div>
                  ))}
                </div>
              </section>

              {/* Data Freshness */}
              <section className="space-y-2">
                <div className="sl-mono text-[10px] uppercase tracking-wider sl-muted">
                  Data Freshness
                </div>
                <div
                  className="rounded border sl-divider divide-y"
                  style={{ background: "var(--sl-surface)", borderColor: "var(--sl-border)" }}
                >
                  {status.data_freshness.map(item => (
                    <div
                      key={item.name}
                      className="px-3 py-2 flex items-center justify-between gap-2 text-[11px]"
                      style={{ borderColor: "var(--sl-border)" }}
                    >
                      <span className="truncate">{FRESHNESS_LABELS[item.name] || item.name}</span>
                      <span className="sl-mono text-[10px] sl-muted shrink-0">
                        {item.exists
                          ? `${formatBytes(item.size_bytes)} · ${formatRelativeIso(item.updated_at)}`
                          : "not synced"}
                      </span>
                    </div>
                  ))}
                </div>
              </section>

              {/* Recent Warnings & Errors */}
              <section className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="sl-mono text-[10px] uppercase tracking-wider sl-muted">
                    Recent Warnings &amp; Errors ({status.recent_issue_count})
                  </span>
                </div>
                {status.recent_issues.length === 0 ? (
                  <div
                    className="px-3 py-2.5 rounded border sl-divider text-[11px] flex items-center gap-2"
                    style={{ background: "var(--sl-surface)", color: "var(--sl-good)" }}
                  >
                    <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                    <span>Zero warnings or errors since launch.</span>
                  </div>
                ) : (
                  <div className="space-y-1.5 max-h-[220px] overflow-y-auto">
                    {status.recent_issues.map((issue, i) => (
                      <div
                        key={`${issue.timestamp}-${i}`}
                        className="p-2.5 rounded border text-[11px] space-y-1"
                        style={{
                          background: "var(--sl-surface)",
                          borderColor:
                            issue.level === "ERROR"
                              ? "rgba(239, 68, 68, 0.4)"
                              : "rgba(245, 158, 11, 0.35)",
                        }}
                      >
                        <div className="flex items-center justify-between gap-2 sl-mono text-[10px]">
                          <span
                            className="flex items-center gap-1 font-semibold"
                            style={{ color: issue.level === "ERROR" ? "#f87171" : "#fbbf24" }}
                          >
                            <AlertTriangle className="w-3 h-3" />
                            {issue.level} · {issue.logger}
                          </span>
                          <span className="sl-muted">{formatRelativeIso(issue.timestamp)}</span>
                        </div>
                        <div className="text-[11px] leading-snug break-words">{issue.message}</div>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* Runtime Paths */}
              <section className="space-y-2">
                <div className="sl-mono text-[10px] uppercase tracking-wider sl-muted">
                  Runtime Paths
                </div>
                <div
                  className="p-3 rounded border sl-divider space-y-1.5 sl-mono text-[10px] sl-muted break-all"
                  style={{ background: "var(--sl-surface)" }}
                >
                  <div>
                    <span className="text-[var(--sl-text-soft)]">Data:</span> {status.config.data_dir}
                  </div>
                  <div>
                    <span className="text-[var(--sl-text-soft)]">Vault:</span>{" "}
                    {status.config.vault_library_dir}
                  </div>
                  <div>
                    <span className="text-[var(--sl-text-soft)]">Log:</span> {status.log_file}
                  </div>
                </div>
              </section>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
