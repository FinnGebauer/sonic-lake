/**
 * Typed HTTP client backed by auto-generated FastAPI OpenAPI interfaces.
 * Any schema rename in Python (`backend/app/schemas.py`) -> `make gen-types`
 * -> TypeScript flags every affected frontend caller at compile time.
 */

import type {
  CopenhagenToursResponse,
  HealthResponse,
  MusicDbResponse,
  PreviewResponse,
  ScrobbleRequest,
  ShutdownResponse,
  SystemStatusResponse,
  TriageReq,
  TriageResponse,
  VaultLibraryResponse,
  VaultRescanResponse,
  VaultScrobbleResponse,
} from "../types/api.generated";

export class ApiError extends Error {
  status: number;
  path: string;

  constructor(path: string, status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.path = path;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body?.detail) detail = body.detail;
    } catch {
      // ignore non-JSON error body
    }
    throw new ApiError(path, res.status, detail);
  }
  return (await res.json()) as T;
}

export function getHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/health");
}

export function getSystemStatus(): Promise<SystemStatusResponse> {
  return requestJson<SystemStatusResponse>("/api/system/status");
}

export function getVaultAlbums(): Promise<VaultLibraryResponse> {
  return requestJson<VaultLibraryResponse>("/api/vault/albums");
}

export function rescanVault(): Promise<VaultRescanResponse> {
  return requestJson<VaultRescanResponse>("/api/vault/rescan", { method: "POST" });
}

export function scrobbleVaultTrack(payload: ScrobbleRequest): Promise<VaultScrobbleResponse> {
  return requestJson<VaultScrobbleResponse>("/api/vault/scrobble", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function getCopenhagenTours(includeAll = false): Promise<CopenhagenToursResponse> {
  return requestJson<CopenhagenToursResponse>(
    `/api/copenhagen-tours?include_all=${includeAll ? "true" : "false"}`
  );
}

export function getPreview(key: string, artist?: string, album?: string): Promise<PreviewResponse> {
  const qs = new URLSearchParams({ key });
  if (artist) qs.set("artist", artist);
  if (album) qs.set("album", album);
  return requestJson<PreviewResponse>(`/api/preview?${qs.toString()}`);
}

export function postTriage(payload: TriageReq): Promise<TriageResponse> {
  return requestJson<TriageResponse>("/api/triage", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function postShutdown(): Promise<ShutdownResponse> {
  return requestJson<ShutdownResponse>("/api/shutdown", { method: "POST" });
}

export function getMusicDb(): Promise<MusicDbResponse> {
  return requestJson<MusicDbResponse>("/api/musicdb");
}
