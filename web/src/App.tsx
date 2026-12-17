import { useEffect, useState } from "react";
import { BrowserRouter, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import {
  Activity, Bell, Cpu, FolderSync, Gamepad2, History, LayoutDashboard, LogOut, Menu, MonitorPlay, Moon,
  RefreshCw, Settings, Sun, Workflow, Wifi, WifiOff, X,
} from "lucide-react";
import { api, getToken, setToken, setUnauthorizedHandler, type Me } from "./api";
import { StoreProvider, useStore } from "./store";
import { Button, PinModal, Toasts, Wordmark } from "./ui";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import Devices from "./pages/Devices";
import DeviceDetail from "./pages/DeviceDetail";
import Share from "./pages/Share";
import Screen from "./pages/Screen";
import Control from "./pages/Control";
import Monitoring from "./pages/Monitoring";
import Automations from "./pages/Automations";
import HistoryPage from "./pages/History";
import SettingsPage from "./pages/Settings";

export const NAV = [
  { key: "dashboard", to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { key: "devices", to: "/dispositivos", label: "Dispositivos", icon: Cpu },
  { key: "share", to: "/share", label: "Dan Share", icon: FolderSync },
  { key: "screen", to: "/screen", label: "Dan Screen", icon: MonitorPlay },
  { key: "control", to: "/control", label: "Dan Control", icon: Gamepad2 },
  { key: "monitoring", to: "/monitoramento", label: "Monitoramento", icon: Activity },
  { key: "automations", to: "/automacoes", label: "Automações", icon: Workflow },
  { key: "history", to: "/historico", label: "Histórico", icon: History },
  { key: "settings", to: "/configuracoes", label: "Configurações", icon: Settings },
];
const MOBILE_MAIN = ["/", "/dispositivos", "/share", "/control"];

export default function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const load = () => {
    if (!getToken()) return setMe(null);
    api<Me>("/api/auth/me").then(setMe).catch(() => { setToken(null); setMe(null); });
  };
  useEffect(() => {
    setUnauthorizedHandler(() => { setToken(null); setMe(null); });
    load();
  }, []);
  if (me === undefined) return <div className="grid h-full place-items-center text-muted">Carregando…</div>;
  if (me === null) return <Login onLogin={load} />;
  return (
    <BrowserRouter>
      <StoreProvider me={me}>
        <Shell onLogout={() => { api("/api/auth/logout", { method: "POST" }).catch(() => {}); setToken(null); setMe(null); }} />
      </StoreProvider>
    </BrowserRouter>
  );
}

function Shell({ onLogout }: { onLogout: () => void }) {
  const { me, connected, theme, toggleTheme, scan, pairings, can, guard, ui } = useStore();
  const nav_ = NAV.filter((n) => !ui.menu_hidden.includes(n.key));
  const [drawer, setDrawer] = useState(false);
  const loc = useLocation();
  const nav = useNavigate();
  useEffect(() => setDrawer(false), [loc.pathname]);
  const current = nav_.find((n) => (n.end ? loc.pathname === n.to : loc.pathname.startsWith(n.to)));

  const sidebar = (
    <nav className="flex h-full flex-col gap-1 p-3">
      <div className="mb-4 px-2 pt-2"><Wordmark subtitle={ui.house_name} /></div>
      {nav_.map((n) => (
        <NavLink key={n.to} to={n.to} end={n.end}
          className={({ isActive }) => `group flex items-center gap-3 rounded-[10px] px-3 py-2.5 text-sm transition ${isActive
            ? "bg-accent/10 font-medium text-accent" : "text-muted hover:bg-panel-3 hover:text-text"}`}>
          <n.icon size={18} strokeWidth={1.8} />
          <span className="flex-1">{n.label}</span>
          {n.to === "/configuracoes" && pairings.length > 0 && <span className="grid size-5 place-items-center rounded-full bg-warn text-[10px] font-bold text-black">{pairings.length}</span>}
        </NavLink>
      ))}
      <div className="mt-auto rounded-xl border border-line bg-panel-2 p-3 text-xs">
        <div className="flex items-center justify-between">
          <span className="font-medium">{me.username}</span>
          <span className="text-muted">{me.role_label}</span>
        </div>
        <button onClick={onLogout} className="mt-2 flex items-center gap-1.5 text-muted hover:text-bad"><LogOut size={13} />Sair</button>
      </div>
    </nav>
  );

  return (
    <div className="flex h-full">
      <aside className="hidden w-64 shrink-0 border-r border-line bg-panel/70 backdrop-blur lg:block">{sidebar}</aside>
      {drawer && (
        <div className="fixed inset-0 z-40 bg-black/50 lg:hidden" onClick={() => setDrawer(false)}>
          <aside className="fade-in h-full w-72 border-r border-line bg-panel" onClick={(e) => e.stopPropagation()}>{sidebar}</aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-line bg-bg/80 px-3 backdrop-blur sm:px-5">
          <button className="rounded-lg p-2 text-muted hover:bg-panel-3 lg:hidden" onClick={() => setDrawer(true)} aria-label="Menu"><Menu size={20} /></button>
          <div className="text-sm font-medium lg:hidden">{current?.label ?? "Dan Hub"}</div>
          <div className="ml-auto flex items-center gap-1.5">
            {scan?.running && (
              <div className="hidden items-center gap-2 rounded-full border border-line px-3 py-1 text-xs text-muted sm:flex">
                <span className="h-1.5 w-12 overflow-hidden rounded-full bg-panel-3"><span className="scan-sweep block h-full w-full" /></span>
                Varrendo {scan.progress?.stage ?? ""}
              </div>
            )}
            {can("operator") && (
              <Button size="sm" variant="ghost" title="Varrer a rede agora" onClick={() => guard(() => api("/api/scan", { method: "POST" }), "Varredura iniciada")}
                icon={<RefreshCw size={15} className={scan?.running ? "spin" : ""} />}><span className="hidden sm:inline">Varrer</span></Button>
            )}
            {pairings.length > 0 && can("admin") && (
              <Button size="sm" variant="ghost" onClick={() => nav("/configuracoes")} icon={<Bell size={15} className="text-warn" />} title="Pedidos de pareamento">
                {pairings.length}
              </Button>
            )}
            <span title={connected ? "Tempo real conectado" : "Reconectando…"} className={`grid size-8 place-items-center ${connected ? "text-ok" : "text-warn"}`}>
              {connected ? <Wifi size={16} /> : <WifiOff size={16} />}
            </span>
            <button onClick={toggleTheme} className="grid size-8 place-items-center rounded-lg text-muted hover:bg-panel-3" title="Alternar tema" aria-label="Alternar tema">
              {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
            </button>
          </div>
        </header>
        <main className="min-w-0 flex-1 overflow-y-auto px-3 pb-24 pt-5 sm:px-6 lg:pb-8">
          <div className="mx-auto max-w-[1400px]">
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/dispositivos" element={<Devices />} />
              <Route path="/dispositivos/:id" element={<DeviceDetail />} />
              <Route path="/share" element={<Share />} />
              <Route path="/screen" element={<Screen />} />
              <Route path="/control" element={<Control />} />
              <Route path="/monitoramento" element={<Monitoring />} />
              <Route path="/automacoes" element={<Automations />} />
              <Route path="/historico" element={<HistoryPage />} />
              <Route path="/configuracoes" element={<SettingsPage />} />
              <Route path="*" element={<Dashboard />} />
            </Routes>
          </div>
        </main>
        {/* navegação inferior no celular */}
        <nav className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-line bg-panel/95 pb-[env(safe-area-inset-bottom)] backdrop-blur lg:hidden">
          {nav_.filter((n) => MOBILE_MAIN.includes(n.to)).slice(0, 4).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end}
              className={({ isActive }) => `flex flex-col items-center gap-0.5 py-2 text-[10px] ${isActive ? "text-accent" : "text-muted"}`}>
              <n.icon size={20} strokeWidth={1.8} />{n.label.replace("Dan ", "")}
            </NavLink>
          ))}
          <button onClick={() => setDrawer(true)} className="flex flex-col items-center gap-0.5 py-2 text-[10px] text-muted">
            {drawer ? <X size={20} /> : <Menu size={20} />}Mais
          </button>
        </nav>
      </div>
      <PinModal />
      <Toasts />
    </div>
  );
}
