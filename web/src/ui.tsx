import { useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import {
  Box, Camera, CheckCircle2, Cpu, Gamepad2, HardDrive, Laptop, Loader2, Monitor, Printer, Router, Server,
  Smartphone, Speaker, Tablet, Tv, X, AlertTriangle, Info, Lightbulb, HelpCircle, Lock, CircleDashed,
  Clock3, Wrench, Ban,
} from "lucide-react";
import type { Capability, CapStatus, Device } from "./api";
import { useStore } from "./store";

export function Logo({ size = 34 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" aria-label="Dan Hub">
      <defs>
        <linearGradient id="dh-g" x1="8" y1="6" x2="56" y2="58" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="var(--accent)" />
          <stop offset="1" stopColor="var(--accent-2)" />
        </linearGradient>
      </defs>
      <path d="M32 9 51.9 20.5v23L32 55 12.1 43.5v-23Z" fill="none" stroke="url(#dh-g)" strokeWidth="3.4" strokeLinejoin="round" />
      <path d="M32 32 32 15M32 32 46.7 40.5M32 32 17.3 40.5" stroke="url(#dh-g)" strokeWidth="2.8" strokeLinecap="round" />
      <circle cx="32" cy="32" r="6.4" fill="url(#dh-g)" />
      <circle cx="32" cy="15" r="3.6" fill="var(--accent)" />
      <circle cx="46.7" cy="40.5" r="3.6" fill="var(--accent-2)" />
      <circle cx="17.3" cy="40.5" r="3.6" fill="color-mix(in srgb, var(--accent) 50%, var(--accent-2))" />
    </svg>
  );
}

export function Wordmark({ subtitle = "casa digital" }: { subtitle?: string }) {
  return (
    <div className="flex items-center gap-2.5">
      <Logo />
      <div className="leading-tight">
        <div className="text-[17px] font-bold tracking-tight">Dan <span className="brand-text">Hub</span></div>
        <div className="max-w-[150px] truncate text-[10px] uppercase tracking-[0.18em] text-muted">{subtitle}</div>
      </div>
    </div>
  );
}

type Variant = "primary" | "ghost" | "outline" | "danger" | "subtle";
export function Button({ variant = "outline", size = "md", loading, icon, children, className = "", ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md" | "lg"; loading?: boolean; icon?: ReactNode }) {
  const styles: Record<Variant, string> = {
    primary: "bg-accent text-[#04121a] font-semibold hover:brightness-110 shadow-[0_6px_20px_-8px_var(--accent)]",
    outline: "border border-line bg-panel-2 hover:border-accent/50 hover:bg-panel-3",
    ghost: "hover:bg-panel-3 text-muted hover:text-text",
    subtle: "bg-panel-3 hover:brightness-110",
    danger: "bg-bad/15 text-bad border border-bad/30 hover:bg-bad/25",
  };
  const sizes = { sm: "h-8 px-2.5 text-xs gap-1.5", md: "h-10 px-3.5 text-sm gap-2", lg: "h-12 px-5 text-base gap-2" };
  return (
    <button {...rest} disabled={rest.disabled || loading}
      className={`inline-flex items-center justify-center rounded-[10px] transition select-none disabled:opacity-50 disabled:pointer-events-none ${styles[variant]} ${sizes[size]} ${className}`}>
      {loading ? <Loader2 className="size-4 spin" /> : icon}
      {children}
    </button>
  );
}

export function Card({ children, className = "", hover = false, onClick }: { children: ReactNode; className?: string; hover?: boolean; onClick?: () => void }) {
  return <div onClick={onClick} className={`card ${hover ? "card-hover cursor-pointer" : ""} ${className}`}>{children}</div>;
}

export function PageHeader({ title, subtitle, icon, actions }: { title: string; subtitle?: string; icon?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="flex items-center gap-3">
        {icon && <div className="grid size-10 place-items-center rounded-xl bg-accent/10 text-accent">{icon}</div>}
        <div>
          <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{title}</h1>
          {subtitle && <p className="text-sm text-muted">{subtitle}</p>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function StatusDot({ online, size = 10 }: { online: boolean; size?: number }) {
  return (
    <span className={`inline-block shrink-0 rounded-full ${online ? "dot-pulse bg-ok text-ok" : "bg-muted/50"}`}
      style={{ width: size, height: size }} title={online ? "Online" : "Offline"} />
  );
}

export function Badge({ children, tone = "neutral", className = "" }: { children: ReactNode; tone?: "neutral" | "ok" | "warn" | "bad" | "accent" | "violet"; className?: string }) {
  const tones = {
    neutral: "bg-panel-3 text-muted", ok: "bg-ok/12 text-ok", warn: "bg-warn/12 text-warn", bad: "bg-bad/12 text-bad",
    accent: "bg-accent/12 text-accent", violet: "bg-accent-2/15 text-accent-2",
  };
  return <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-md px-1.5 py-0.5 text-[11px] font-medium ${tones[tone]} ${className}`}>{children}</span>;
}

export const DEVICE_ICONS: Record<string, any> = {
  computer: Monitor, laptop: Laptop, tv: Tv, tvbox: Box, phone: Smartphone, tablet: Tablet, router: Router,
  printer: Printer, speaker: Speaker, console: Gamepad2, nas: HardDrive, camera: Camera, iot: Lightbulb, unknown: HelpCircle,
};

export function DeviceIcon({ device, size = 22, className = "" }: { device: Pick<Device, "type" | "is_hub" | "online">; size?: number; className?: string }) {
  const Icon = device.is_hub ? Server : DEVICE_ICONS[device.type] ?? Cpu;
  return (
    <div className={`grid shrink-0 place-items-center rounded-xl ${device.online ? "bg-accent/10 text-accent" : "bg-panel-3 text-muted"} ${className}`}
      style={{ width: size + 20, height: size + 20 }}>
      <Icon size={size} strokeWidth={1.7} />
    </div>
  );
}

export function IntegrationBadge({ level }: { level: Device["integration"] }) {
  if (level === "integrated") return <Badge tone="ok"><CheckCircle2 size={11} />Integrado</Badge>;
  if (level === "integrable") return <Badge tone="warn"><Wrench size={11} />Integrável</Badge>;
  return <Badge><CircleDashed size={11} />Só identificado</Badge>;
}

const CAP_STYLE: Record<CapStatus, { tone: any; icon: any }> = {
  available: { tone: "ok", icon: CheckCircle2 },
  limited: { tone: "accent", icon: Info },
  setup: { tone: "warn", icon: Wrench },
  pending: { tone: "violet", icon: Clock3 },
  unavailable: { tone: "neutral", icon: Ban },
};

export function CapabilityGrid({ caps }: { caps: Record<string, Capability> }) {
  const list = Object.values(caps);
  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
      {list.map((c) => {
        const S = CAP_STYLE[c.status];
        return (
          <div key={c.key} className="flex gap-3 rounded-xl border border-line bg-panel-2 p-3">
            <S.icon size={18} className={`mt-0.5 shrink-0 ${{ ok: "text-ok", accent: "text-accent", warn: "text-warn", violet: "text-accent-2", neutral: "text-muted" }[S.tone as string]}`} />
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium">{c.name}</span>
                <Badge tone={S.tone}>{c.label}</Badge>
              </div>
              {c.note && <p className="mt-0.5 text-xs text-muted">{c.note}</p>}
              <p className="mt-0.5 text-[10px] uppercase tracking-wide text-muted/70">via {c.via}</p>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function CapabilityChips({ caps, max = 5 }: { caps: Record<string, Capability>; max?: number }) {
  const short: Record<string, string> = {
    monitoring: "Monitor", files: "Arquivos", screen: "Tela", remote_input: "Mouse", volume: "Volume", media: "Mídia",
    navigation: "Navegação", power: "Energia", commands: "Comandos", cast: "Cast", notifications: "Notif.", battery: "Bateria",
  };
  const list = Object.values(caps).filter((c) => c.status === "available" || c.status === "limited").slice(0, max);
  if (!list.length) return <span className="text-xs text-muted">Sem controle ativo</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {list.map((c) => <Badge key={c.key} tone={c.status === "available" ? "ok" : "accent"}>{short[c.key] ?? c.name}</Badge>)}
    </div>
  );
}

export function Meter({ value, label, detail, tone }: { value?: number | null; label: string; detail?: string; tone?: string }) {
  const v = Math.max(0, Math.min(100, value ?? 0));
  if (value === null) detail = detail ?? "não disponível neste aparelho";
  const color = tone ?? (v > 85 ? "var(--bad)" : v > 65 ? "var(--warn)" : "var(--accent)");
  return (
    <div>
      <div className="mb-1 flex items-baseline justify-between text-xs">
        <span className="text-muted">{label}</span>
        <span className="font-mono">{value === null || value === undefined ? "—" : `${Math.round(v)}%`}{detail && <span className="ml-1.5 text-muted">{detail}</span>}</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-panel-3">
        <div className="h-full rounded-full transition-all duration-500" style={{ width: `${v}%`, background: color }} />
      </div>
    </div>
  );
}

export function Sparkline({ data, height = 48, color = "var(--accent)", max }: { data: number[]; height?: number; color?: string; max?: number }) {
  const w = 240;
  if (data.length < 2) return <div style={{ height }} className="grid place-items-center text-xs text-muted">coletando…</div>;
  const top = max ?? Math.max(...data, 1);
  const pts = data.map((v, i) => [(i / (data.length - 1)) * w, height - (v / top) * (height - 4) - 2]);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
  const id = `sg${Math.random().toString(36).slice(2, 8)}`;
  return (
    <svg viewBox={`0 0 ${w} ${height}`} preserveAspectRatio="none" className="w-full" style={{ height }}>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity="0.28" />
          <stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`${d} L${w},${height} L0,${height} Z`} fill={`url(#${id})`} />
      <path d={d} fill="none" stroke={color} strokeWidth="1.8" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
    </svg>
  );
}

export function Modal({ open, onClose, title, children, footer, wide }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 grid place-items-end bg-black/55 backdrop-blur-sm sm:place-items-center" onMouseDown={onClose}>
      <div onMouseDown={(e) => e.stopPropagation()}
        className={`card fade-in max-h-[92vh] w-full overflow-auto rounded-b-none p-5 sm:rounded-b-[14px] ${wide ? "sm:max-w-2xl" : "sm:max-w-md"}`}>
        <div className="mb-4 flex items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button onClick={onClose} className="rounded-lg p-1 text-muted hover:bg-panel-3" aria-label="Fechar"><X size={18} /></button>
        </div>
        {children}
        {footer && <div className="mt-5 flex flex-wrap justify-end gap-2">{footer}</div>}
      </div>
    </div>
  );
}

export function PinModal() {
  const { pinRequest } = useStore();
  const [value, setValue] = useState("");
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => { setValue(""); setTimeout(() => ref.current?.focus(), 50); }, [pinRequest]);
  if (!pinRequest) return null;
  const submit = () => value && pinRequest.resolve(value);
  return (
    <Modal open onClose={() => pinRequest.resolve(null)} title={<span className="flex items-center gap-2"><Lock size={18} className="text-warn" />{pinRequest.title}</span>}
      footer={<><Button variant="ghost" onClick={() => pinRequest.resolve(null)}>Cancelar</Button><Button variant="primary" onClick={submit}>Confirmar</Button></>}>
      {pinRequest.description && <p className="mb-3 text-sm text-muted">{pinRequest.description}</p>}
      <label className="mb-1 block text-xs text-muted">Seu PIN ou senha</label>
      <input ref={ref} type="password" inputMode="text" autoComplete="current-password" value={value}
        onChange={(e) => setValue(e.target.value)} onKeyDown={(e) => e.key === "Enter" && submit()} />
      <p className="mt-2 text-xs text-muted">Ações sensíveis exigem confirmação e ficam registradas no histórico.</p>
    </Modal>
  );
}

export function Toasts() {
  const { toasts } = useStore();
  return (
    <div className="pointer-events-none fixed bottom-20 left-1/2 z-[60] flex w-[min(92vw,420px)] -translate-x-1/2 flex-col gap-2 lg:bottom-6 lg:left-auto lg:right-6 lg:translate-x-0">
      {toasts.map((t) => (
        <div key={t.id} className="card fade-in pointer-events-auto flex items-start gap-2.5 px-3.5 py-3 text-sm shadow-xl">
          {t.level === "error" ? <AlertTriangle size={17} className="mt-0.5 shrink-0 text-bad" /> :
            t.level === "ok" ? <CheckCircle2 size={17} className="mt-0.5 shrink-0 text-ok" /> : <Info size={17} className="mt-0.5 shrink-0 text-accent" />}
          <span>{t.message}</span>
        </div>
      ))}
    </div>
  );
}

export function Empty({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 px-6 py-12 text-center">
      <div className="grid size-12 place-items-center rounded-2xl bg-panel-3 text-muted">{icon}</div>
      <div className="font-medium">{title}</div>
      {children && <div className="max-w-md text-sm text-muted">{children}</div>}
    </div>
  );
}

export function Stat({ label, value, sub, icon, tone = "accent" }: { label: string; value: ReactNode; sub?: ReactNode; icon: ReactNode; tone?: "accent" | "ok" | "muted" | "violet" }) {
  const tones = { accent: "text-accent bg-accent/10", ok: "text-ok bg-ok/10", muted: "text-muted bg-panel-3", violet: "text-accent-2 bg-accent-2/12" };
  return (
    <Card className="p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-xs font-medium uppercase tracking-wide text-muted">{label}</div>
          <div className="mt-1 text-2xl font-semibold tracking-tight">{value}</div>
          {sub && <div className="mt-0.5 text-xs text-muted">{sub}</div>}
        </div>
        <div className={`grid size-10 place-items-center rounded-xl ${tones[tone]}`}>{icon}</div>
      </div>
    </Card>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium text-muted">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-muted">{hint}</span>}
    </label>
  );
}

export function Segmented<T extends string>({ value, onChange, options }: { value: T; onChange: (v: T) => void; options: { value: T; label: ReactNode }[] }) {
  return (
    <div className="inline-flex rounded-[10px] border border-line bg-panel-2 p-0.5">
      {options.map((o) => (
        <button key={o.value} onClick={() => onChange(o.value)}
          className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${value === o.value ? "bg-panel-3 text-text shadow" : "text-muted hover:text-text"}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}
