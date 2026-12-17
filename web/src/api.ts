// Cliente HTTP do Dan Hub (token de sessão em localStorage, enviado como Bearer).

export type CapStatus = "available" | "limited" | "setup" | "pending" | "unavailable";
export interface Capability { key: string; name: string; status: CapStatus; label: string; note: string; via: string }
export interface Metrics {
  ts?: number; cpu: number | null; cpu_count?: number; mem_total: number; mem_used: number; mem_percent: number;
  disks: { mount: string; total: number; used: number; percent: number }[];
  net_rx_rate: number; net_tx_rate: number; boot_time?: number;
  temperatures?: { label: string; current: number; high?: number }[] | null;
  battery?: { percent: number; plugged: boolean } | null;
  wifi?: { percent: number; ssid?: string; dbm?: number; rate_mbps?: string } | null;
  process_count?: number; platform?: Record<string, string>;
}
export interface Device {
  id: string; name: string; custom_name: string | null; hostname: string | null; ip: string | null;
  mac: string | null; vendor: string | null; model: string | null; type: string; type_label: string;
  type_locked: boolean; os: string | null; manual: boolean; online: boolean; first_seen: number | null;
  last_seen: number | null; online_since: number | null; sources: string[]; services: string[];
  open_ports: number[]; info: Record<string, any>; notes: string | null; is_hub: boolean;
  integration: "integrated" | "integrable" | "discovered";
  capabilities: Record<string, Capability>;
  agent: null | { connected: boolean; version?: string; platform?: Record<string, any>; policy?: Record<string, any>;
                  commands: { name: string; description: string }[]; last_connected?: number };
  adb: null | { installed: boolean; serial: string; state: string };
  metrics?: Metrics | null; wifi?: Metrics["wifi"]; uptime_since?: number;
}
export interface Transfer {
  id: string; direction: "upload" | "push" | "pull" | "adb"; source: string; target: string; filename: string;
  size: number; transferred: number; status: "running" | "done" | "failed" | "cancelled"; error: string | null;
  created_at: number; created_by: string | null;
}
export interface HubEvent {
  id?: number; ts: number; category: string; kind: string; message: string; actor: string | null;
  ip: string | null; device_id: string | null; data: Record<string, any>;
}
export interface Me { id: string; username: string; role: "viewer" | "operator" | "admin"; role_label: string; has_pin: boolean }

const TOKEN_KEY = "danhub.token";
export const getToken = () => localStorage.getItem(TOKEN_KEY);
export const setToken = (t: string | null) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY));

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

let onUnauthorized: () => void = () => {};
export const setUnauthorizedHandler = (fn: () => void) => { onUnauthorized = fn; };

export async function api<T = any>(path: string, opts: { method?: string; body?: any; raw?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.authorization = `Bearer ${token}`;
  if (opts.body !== undefined) headers["content-type"] = "application/json";
  const res = await fetch(path, {
    method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"),
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 401 && token) onUnauthorized();
  if (!res.ok) {
    let msg = `Erro ${res.status}`;
    try {
      const j = await res.json();
      msg = typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map((d: any) => d.msg).join("; ") : msg;
    } catch { /* corpo não-JSON */ }
    throw new ApiError(res.status, msg);
  }
  return (await res.json()) as T;
}

/** Upload por streaming com progresso e cancelamento (XHR). */
export function uploadFile(file: File, folder: string, onProgress: (loaded: number) => void) {
  const xhr = new XMLHttpRequest();
  const promise = new Promise<any>((resolve, reject) => {
    xhr.open("PUT", `/api/share/upload?path=${encodeURIComponent(folder)}&name=${encodeURIComponent(file.name)}`);
    const token = getToken();
    if (token) xhr.setRequestHeader("authorization", `Bearer ${token}`);
    xhr.upload.onprogress = (e) => onProgress(e.loaded);
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText));
      else {
        let msg = `Erro ${xhr.status}`;
        try { msg = JSON.parse(xhr.responseText).detail; } catch { /* */ }
        reject(new ApiError(xhr.status, msg));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, "Falha de rede"));
    xhr.onabort = () => reject(new ApiError(499, "Cancelado"));
    xhr.send(file);
  });
  return { promise, abort: () => xhr.abort() };
}

export function wsUrl(path: string) {
  return `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${path}`;
}
