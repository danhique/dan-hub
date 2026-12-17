import { useNavigate } from "react-router-dom";
import { Server, Wifi } from "lucide-react";
import type { Device } from "./api";
import { ago, duration } from "./format";
import { Badge, Card, CapabilityChips, DEVICE_ICONS, DeviceIcon, IntegrationBadge, StatusDot } from "./ui";

export function DeviceCard({ d }: { d: Device }) {
  const nav = useNavigate();
  return (
    <Card hover onClick={() => nav(`/dispositivos/${d.id}`)} className={`fade-in p-4 ${d.online ? "" : "opacity-70"}`}>
      <div className="flex items-start gap-3">
        <DeviceIcon device={d} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <StatusDot online={d.online} size={8} />
            <span className="truncate font-medium">{d.name}</span>
          </div>
          <div className="mt-0.5 truncate font-mono text-xs text-muted">{d.ip ?? "sem IP"}{d.mac && <span className="hidden sm:inline"> · {d.mac}</span>}</div>
          <div className="mt-0.5 truncate text-xs text-muted">{d.type_label}{d.os ? ` · ${d.os}` : ""}{d.vendor ? ` · ${d.vendor}` : ""}</div>
        </div>
        {d.is_hub ? <Badge tone="violet"><Server size={11} />Hub</Badge> : <IntegrationBadge level={d.integration} />}
      </div>
      {d.metrics && d.agent?.connected && (
        <div className="mt-3 grid grid-cols-3 gap-2 text-center text-[11px]">
          <MiniStat label={d.metrics.cpu === null ? "Bateria" : "CPU"} value={d.metrics.cpu === null ? (d.metrics.battery ? `${d.metrics.battery.percent}%` : "—") : `${Math.round(d.metrics.cpu)}%`} />
          <MiniStat label="RAM" value={`${Math.round(d.metrics.mem_percent)}%`} />
          <MiniStat label={d.wifi ? "Wi‑Fi" : "Ativo há"} value={d.wifi ? `${d.wifi.percent}%` : duration(d.metrics.boot_time)} />
        </div>
      )}
      <div className="mt-3 flex items-center justify-between gap-2">
        <CapabilityChips caps={d.capabilities} max={4} />
        <span className="shrink-0 text-[11px] text-muted">{d.online ? `online ${duration(d.online_since)}` : `visto ${ago(d.last_seen)}`}</span>
      </div>
    </Card>
  );
}

function MiniStat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg bg-panel-2 py-1.5">
      <div className="text-muted">{label}</div>
      <div className="font-mono font-medium">{value}</div>
    </div>
  );
}

/** Mapa radial: Hub no centro, dispositivos ao redor (linha tracejada = offline). */
export function NetworkMap({ devices }: { devices: Device[] }) {
  const nav = useNavigate();
  const hub = devices.find((d) => d.is_hub);
  const others = devices.filter((d) => !d.is_hub).slice(0, 36);
  const rings = others.length > 14 ? [others.slice(0, 14), others.slice(14)] : [others];
  const size = 520;
  const c = size / 2;
  const placed = rings.flatMap((ring, ri) => ring.map((d, i) => {
    const r = ri === 0 ? (rings.length > 1 ? 140 : 190) : 225;
    const a = (i / ring.length) * Math.PI * 2 - Math.PI / 2 + ri * 0.2;
    return { d, x: c + r * Math.cos(a), y: c + r * Math.sin(a) };
  }));
  return (
    <div className="relative mx-auto aspect-square w-full max-w-[520px]">
      <svg viewBox={`0 0 ${size} ${size}`} className="absolute inset-0 h-full w-full">
        <circle cx={c} cy={c} r={190} fill="none" stroke="var(--line)" strokeDasharray="2 6" />
        <circle cx={c} cy={c} r={110} fill="none" stroke="var(--line)" strokeDasharray="2 6" />
        {placed.map(({ d, x, y }) => (
          <line key={d.id} x1={c} y1={c} x2={x} y2={y}
            stroke={d.online ? (d.integration === "integrated" ? "var(--accent)" : "color-mix(in srgb, var(--accent) 35%, transparent)") : "var(--line)"}
            strokeWidth={d.integration === "integrated" && d.online ? 1.8 : 1} strokeDasharray={d.online ? undefined : "4 4"} />
        ))}
      </svg>
      <div className="absolute grid -translate-x-1/2 -translate-y-1/2 place-items-center" style={{ left: "50%", top: "50%" }}>
        <button onClick={() => hub && nav(`/dispositivos/${hub.id}`)}
          className="grid size-[72px] place-items-center rounded-2xl border border-accent/40 bg-panel text-accent shadow-[0_0_40px_-8px_var(--accent)]">
          <Server size={30} strokeWidth={1.6} />
        </button>
        <span className="mt-1 text-[11px] font-semibold">Dan Hub</span>
      </div>
      {placed.map(({ d, x, y }) => {
        const Icon = DEVICE_ICONS[d.type] ?? Wifi;
        return (
          <button key={d.id} onClick={() => nav(`/dispositivos/${d.id}`)} title={`${d.name} — ${d.ip ?? ""}`}
            className="group absolute flex -translate-x-1/2 -translate-y-1/2 flex-col items-center" style={{ left: `${(x / size) * 100}%`, top: `${(y / size) * 100}%` }}>
            <span className={`relative grid size-10 place-items-center rounded-xl border transition group-hover:scale-110 sm:size-11 ${d.online
              ? d.integration === "integrated" ? "border-accent/50 bg-panel text-accent" : "border-line bg-panel text-text"
              : "border-line bg-panel-2 text-muted"}`}>
              <Icon size={19} strokeWidth={1.7} />
              <span className={`absolute -right-0.5 -top-0.5 size-2.5 rounded-full border-2 border-bg ${d.online ? "bg-ok" : "bg-muted"}`} />
            </span>
            <span className="mt-1 max-w-[84px] truncate text-[10px] text-muted group-hover:text-text">{d.name}</span>
          </button>
        );
      })}
    </div>
  );
}
