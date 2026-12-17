import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, getToken, wsUrl, type Device, type HubEvent, type Me, type Metrics, type Transfer } from "./api";

export interface ScanStatus {
  running: boolean; last_scan: number | null; last_duration: number | null; last_error: string | null;
  networks: string[]; progress: { stage?: string; done?: number; total?: number }; interval: number;
  mdns: boolean; methods: string[];
}
export interface Pairing { id: string; hostname: string; ip: string; platform: Record<string, any>; created: number }
export interface Toast { id: number; level: "info" | "ok" | "error"; message: string }
export interface UiPrefs {
  house_name: string; accent: string; accent2: string; default_theme: "dark" | "light"; menu_hidden: string[];
  dashboard: Record<string, boolean>; pinned_shortcuts: string[]; welcome: string;
}
export const DEFAULT_UI: UiPrefs = {
  house_name: "Minha casa", accent: "#22d3ee", accent2: "#818cf8", default_theme: "dark", menu_hidden: [],
  dashboard: { stats: true, map: true, server: true, activity: true, devices: true, shortcuts: true }, pinned_shortcuts: [], welcome: "",
};

export function applyAccent(p: Pick<UiPrefs, "accent" | "accent2">) {
  const r = document.documentElement.style;
  r.setProperty("--accent", p.accent);
  r.setProperty("--accent-2", p.accent2);
}

interface PinRequest { title: string; description?: string; resolve: (v: string | null) => void }

interface Store {
  me: Me;
  devices: Record<string, Device>;
  deviceList: Device[];
  scan: ScanStatus | null;
  pairings: Pairing[];
  events: HubEvent[];
  transfers: Record<string, Transfer>;
  hubMetrics: Metrics | null;
  connected: boolean;
  ui: UiPrefs;
  setUi: (p: UiPrefs) => void;
  update: any;
  theme: "dark" | "light";
  toggleTheme: () => void;
  toast: (message: string, level?: Toast["level"]) => void;
  toasts: Toast[];
  askPin: (title: string, description?: string) => Promise<string | null>;
  pinRequest: PinRequest | null;
  refreshDevices: () => Promise<void>;
  setTransfer: (t: Transfer) => void;
  can: (role: "operator" | "admin") => boolean;
  guard: <T>(fn: () => Promise<T>, success?: string) => Promise<T | undefined>;
}

const Ctx = createContext<Store | null>(null);
export const useStore = () => useContext(Ctx)!;

const ORDER = { viewer: 0, operator: 1, admin: 2 };

export function StoreProvider({ me, children }: { me: Me; children: ReactNode }) {
  const [devices, setDevices] = useState<Record<string, Device>>({});
  const [scan, setScan] = useState<ScanStatus | null>(null);
  const [pairings, setPairings] = useState<Pairing[]>([]);
  const [events, setEvents] = useState<HubEvent[]>([]);
  const [transfers, setTransfers] = useState<Record<string, Transfer>>({});
  const [hubMetrics, setHubMetrics] = useState<Metrics | null>(null);
  const [ui, setUiState] = useState<UiPrefs>(DEFAULT_UI);
  const [update, setUpdate] = useState<any>(null);
  const setUi = useCallback((p: UiPrefs) => { setUiState(p); applyAccent(p); }, []);
  const [connected, setConnected] = useState(false);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [pinRequest, setPinRequest] = useState<PinRequest | null>(null);
  const [theme, setTheme] = useState<"dark" | "light">(() => (localStorage.getItem("danhub.theme") as any) || "dark");
  const toastId = useRef(0);

  useEffect(() => {
    document.documentElement.classList.toggle("light", theme === "light");
    document.documentElement.classList.toggle("dark", theme === "dark");
    localStorage.setItem("danhub.theme", theme);
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "light" ? "#f3f6fb" : "#070b14");
  }, [theme]);

  const toast = useCallback((message: string, level: Toast["level"] = "info") => {
    const id = ++toastId.current;
    setToasts((t) => [...t.slice(-3), { id, level, message }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), level === "error" ? 6000 : 3500);
  }, []);

  const refreshDevices = useCallback(async () => {
    const list = await api<Device[]>("/api/devices");
    setDevices(Object.fromEntries(list.map((d) => [d.id, d])));
  }, []);

  // Carga inicial
  useEffect(() => {
    refreshDevices().catch(() => {});
    api<ScanStatus>("/api/scan").then(setScan).catch(() => {});
    api<HubEvent[]>("/api/events?limit=60").then(setEvents).catch(() => {});
    api<Transfer[]>("/api/share/transfers").then((ts) => setTransfers(Object.fromEntries(ts.map((t) => [t.id, t])))).catch(() => {});
    api<any>("/api/monitoring").then((m) => setHubMetrics(m.hub.metrics)).catch(() => {});
    api<UiPrefs>("/api/ui").then(setUi).catch(() => {});
    api<any>("/api/update").then(setUpdate).catch(() => {});
  }, [refreshDevices, setUi]);

  // WebSocket em tempo real (reconecta sozinho)
  useEffect(() => {
    let ws: WebSocket | null = null;
    let stopped = false;
    let retry = 1000;
    let ping: number | undefined;
    const connect = () => {
      ws = new WebSocket(wsUrl("/api/ws"));
      ws.onopen = () => {
        ws!.send(JSON.stringify({ token: getToken() }));
        retry = 1000;
        setConnected(true);
        refreshDevices().catch(() => {});
        ping = window.setInterval(() => ws?.readyState === 1 && ws.send(JSON.stringify({ type: "ping" })), 25000);
      };
      ws.onmessage = (ev) => {
        const m = JSON.parse(ev.data);
        switch (m.type) {
          case "hello": setScan(m.scan); setPairings(m.pairings); break;
          case "device.updated": setDevices((d) => ({ ...d, [m.device.id]: { ...m.device, metrics: m.device.metrics ?? d[m.device.id]?.metrics } })); break;
          case "device.removed": setDevices((d) => { const c = { ...d }; delete c[m.id]; return c; }); break;
          case "metrics": setDevices((d) => d[m.device_id] ? { ...d, [m.device_id]: { ...d[m.device_id], metrics: m.metrics, wifi: m.metrics.wifi } } : d); break;
          case "hub.metrics": setHubMetrics(m.metrics); break;
          case "scan.status": setScan(m.status); break;
          case "event": setEvents((e) => [m.event, ...e].slice(0, 200)); break;
          case "transfer.updated": setTransfers((t) => ({ ...t, [m.transfer.id]: { ...t[m.transfer.id], ...m.transfer } })); break;
          case "pairing.request":
            setPairings((p) => [...p.filter((x) => x.id !== m.pairing.id), m.pairing]);
            toast(`Pedido de pareamento: ${m.pairing.hostname}`, "info");
            break;
          case "pairing.closed": setPairings((p) => p.filter((x) => x.id !== m.id)); break;
          case "toast": toast(m.message, m.level ?? "info"); break;
          case "ui.updated": setUi(m.prefs); break;
          case "update.status": setUpdate(m.status); break;
        }
      };
      ws.onclose = () => {
        setConnected(false);
        window.clearInterval(ping);
        if (!stopped) setTimeout(connect, (retry = Math.min(retry * 2, 15000)));
      };
    };
    connect();
    return () => { stopped = true; window.clearInterval(ping); ws?.close(); };
  }, [refreshDevices, toast, setUi]);

  const askPin = useCallback((title: string, description?: string) =>
    new Promise<string | null>((resolve) => setPinRequest({ title, description, resolve: (v) => { setPinRequest(null); resolve(v); } })), []);

  const guard = useCallback(async <T,>(fn: () => Promise<T>, success?: string) => {
    try {
      const r = await fn();
      if (success) toast(success, "ok");
      return r;
    } catch (e: any) {
      toast(e.message ?? String(e), "error");
      return undefined;
    }
  }, [toast]);

  const deviceList = useMemo(() => Object.values(devices).sort((a, b) =>
    Number(b.is_hub) - Number(a.is_hub) || Number(b.online) - Number(a.online) ||
    (a.integration === b.integration ? 0 : a.integration === "integrated" ? -1 : b.integration === "integrated" ? 1 : 0) ||
    ipNum(a.ip) - ipNum(b.ip)), [devices]);

  const value: Store = {
    me, devices, deviceList, scan, pairings, events, transfers, hubMetrics, connected, theme, ui, setUi, update,
    toggleTheme: () => setTheme((t) => (t === "dark" ? "light" : "dark")),
    toast, toasts, askPin, pinRequest, refreshDevices,
    setTransfer: (t) => setTransfers((x) => ({ ...x, [t.id]: t })),
    can: (role) => ORDER[me.role] >= ORDER[role],
    guard,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

function ipNum(ip: string | null) {
  if (!ip) return Number.MAX_SAFE_INTEGER;
  return ip.split(".").reduce((acc, p) => acc * 256 + Number(p), 0);
}
