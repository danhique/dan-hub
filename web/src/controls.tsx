import { useEffect, useRef, useState } from "react";
import {
  ArrowDown, ArrowLeft, ArrowRight, ArrowUp, ChevronDown, ChevronUp, FastForward, Home, Menu, Pause, Play, Power,
  PowerOff, RotateCcw, Rewind, SkipBack, SkipForward, Volume1, Volume2, VolumeX, Zap, Undo2, Terminal,
} from "lucide-react";
import { api, type Device } from "./api";
import { useStore } from "./store";
import { Button } from "./ui";

const ok = (d: Device, k: string) => ["available", "limited"].includes(d.capabilities[k]?.status ?? "");

export function VolumeControl({ d }: { d: Device }) {
  const { guard, can } = useStore();
  const [vol, setVol] = useState<{ level: number | null; muted: boolean } | null>(null);
  const timer = useRef<number>();
  const viaAgent = !!d.agent?.connected;
  useEffect(() => {
    if (viaAgent && ok(d, "volume")) api(`/api/devices/${d.id}/volume`).then(setVol).catch(() => {});
  }, [d.id, viaAgent]); // eslint-disable-line
  if (!ok(d, "volume")) return null;
  const send = (body: any) => guard(async () => { const r = await api(`/api/devices/${d.id}/volume`, { body }); if (r.level !== undefined) setVol(r); });
  const disabled = !can("operator");
  return (
    <div className="flex items-center gap-2">
      <Button size="sm" variant="subtle" disabled={disabled} onClick={() => send({ mute: !(vol?.muted) })} title="Silenciar">
        {vol?.muted ? <VolumeX size={16} className="text-bad" /> : <Volume2 size={16} />}
      </Button>
      {viaAgent ? (
        <>
          <input type="range" min={0} max={100} value={vol?.level ?? 0} disabled={disabled} className="flex-1"
            onChange={(e) => {
              const level = Number(e.target.value);
              setVol((v) => ({ muted: v?.muted ?? false, level }));
              window.clearTimeout(timer.current);
              timer.current = window.setTimeout(() => send({ level }), 150);
            }} />
          <span className="w-10 text-right font-mono text-sm">{vol?.level ?? "—"}</span>
        </>
      ) : (
        <>
          <Button size="sm" variant="subtle" disabled={disabled} onClick={() => send({ delta: -5 })}><Volume1 size={16} />−</Button>
          <Button size="sm" variant="subtle" disabled={disabled} onClick={() => send({ delta: 5 })}><Volume2 size={16} />+</Button>
        </>
      )}
    </div>
  );
}

export function MediaButtons({ d }: { d: Device }) {
  const { guard, can } = useStore();
  if (!ok(d, "media")) return null;
  const m = (action: string) => guard(() => api(`/api/devices/${d.id}/media`, { body: { action } }));
  const adbOnly = !d.agent?.connected;
  return (
    <div className="flex flex-wrap items-center gap-2">
      {adbOnly && <Button size="sm" variant="subtle" disabled={!can("operator")} onClick={() => m("rewind")}><Rewind size={16} /></Button>}
      <Button size="sm" variant="subtle" disabled={!can("operator")} onClick={() => m("prev")}><SkipBack size={16} /></Button>
      <Button size="md" variant="primary" disabled={!can("operator")} onClick={() => m("play_pause")} className="px-5"><Play size={16} /><Pause size={16} /></Button>
      <Button size="sm" variant="subtle" disabled={!can("operator")} onClick={() => m("next")}><SkipForward size={16} /></Button>
      {adbOnly && <Button size="sm" variant="subtle" disabled={!can("operator")} onClick={() => m("forward")}><FastForward size={16} /></Button>}
    </div>
  );
}

export function RemotePad({ d }: { d: Device }) {
  const { guard, can } = useStore();
  if (!ok(d, "navigation")) return null;
  const k = (key: string) => guard(() => api(`/api/devices/${d.id}/key`, { body: { key } }));
  const dis = !can("operator");
  const B = ({ id, children, className = "" }: { id: string; children: React.ReactNode; className?: string }) => (
    <button disabled={dis} onClick={() => k(id)}
      className={`grid place-items-center rounded-xl border border-line bg-panel-2 text-text transition active:scale-95 hover:border-accent/50 disabled:opacity-40 ${className}`}>{children}</button>
  );
  return (
    <div className="mx-auto w-full max-w-[260px] select-none">
      <div className="grid grid-cols-3 gap-2">
        <B id="back" className="h-11"><Undo2 size={18} /></B>
        <B id="home" className="h-11"><Home size={18} /></B>
        <B id="menu" className="h-11"><Menu size={18} /></B>
      </div>
      <div className="relative mx-auto my-4 size-[200px] rounded-full border border-line bg-panel-2">
        <button disabled={dis} onClick={() => k("up")} className="absolute left-1/2 top-2 -translate-x-1/2 p-3 text-muted hover:text-accent"><ArrowUp /></button>
        <button disabled={dis} onClick={() => k("down")} className="absolute bottom-2 left-1/2 -translate-x-1/2 p-3 text-muted hover:text-accent"><ArrowDown /></button>
        <button disabled={dis} onClick={() => k("left")} className="absolute left-2 top-1/2 -translate-y-1/2 p-3 text-muted hover:text-accent"><ArrowLeft /></button>
        <button disabled={dis} onClick={() => k("right")} className="absolute right-2 top-1/2 -translate-y-1/2 p-3 text-muted hover:text-accent"><ArrowRight /></button>
        <button disabled={dis} onClick={() => k("ok")}
          className="absolute left-1/2 top-1/2 grid size-20 -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full bg-accent font-bold text-[#04121a] shadow-[0_0_30px_-6px_var(--accent)] active:scale-95">OK</button>
      </div>
      <div className="grid grid-cols-4 gap-2">
        <B id="vol_down" className="h-11"><Volume1 size={18} /></B>
        <B id="vol_up" className="h-11"><Volume2 size={18} /></B>
        <B id="ch_down" className="h-11"><ChevronDown size={18} /></B>
        <B id="ch_up" className="h-11"><ChevronUp size={18} /></B>
        <B id="mute" className="h-11"><VolumeX size={18} /></B>
        <B id="play_pause" className="h-11"><Play size={16} /></B>
        <B id="input" className="h-11 text-[10px] font-semibold">INPUT</B>
        <B id="power" className="h-11 text-bad"><Power size={18} /></B>
      </div>
    </div>
  );
}

export function PowerControls({ d }: { d: Device }) {
  const { guard, askPin, can } = useStore();
  if (!can("operator")) return null;
  const caps = d.capabilities.power;
  const agentPower = d.agent?.connected && d.agent.policy?.allow_power;
  const run = async (action: string, label: string) => {
    let confirm: string | null = null;
    if (action !== "wake") {
      confirm = await askPin(`${label} ${d.name}?`, action === "cancel" ? undefined :
        d.agent?.connected ? "O computador mostrará um aviso e você terá 30 s para cancelar." : undefined);
      if (!confirm) return;
    }
    await guard(() => api(`/api/devices/${d.id}/power`, { body: { action, confirm } }), `${label}: solicitado`);
  };
  return (
    <div className="flex flex-wrap gap-2">
      {d.mac && !d.is_hub && <Button size="sm" variant="subtle" icon={<Zap size={15} className="text-ok" />} onClick={() => run("wake", "Ligar")}>Ligar (WoL)</Button>}
      {agentPower && <>
        <Button size="sm" variant="danger" icon={<PowerOff size={15} />} onClick={() => run("shutdown", "Desligar")}>Desligar</Button>
        <Button size="sm" variant="subtle" icon={<RotateCcw size={15} />} onClick={() => run("restart", "Reiniciar")}>Reiniciar</Button>
        <Button size="sm" variant="ghost" onClick={() => run("cancel", "Cancelar desligamento")}>Cancelar</Button>
      </>}
      {!agentPower && d.adb?.state === "device" && <Button size="sm" variant="subtle" icon={<PowerOff size={15} />} onClick={() => run("sleep", "Standby")}>Standby</Button>}
      {!caps && <span className="text-xs text-muted">Sem controle de energia.</span>}
    </div>
  );
}

export function CommandList({ d }: { d: Device }) {
  const { guard, askPin, can } = useStore();
  const [out, setOut] = useState<{ name: string; stdout: string; stderr: string; returncode: number } | null>(null);
  const cmds = d.agent?.commands ?? [];
  if (!d.agent?.connected) return null;
  if (!cmds.length) return <p className="text-xs text-muted">Nenhum comando liberado. Para liberar, edite <code>[commands]</code> no agent.toml do computador.</p>;
  const run = async (name: string) => {
    const confirm = await askPin(`Executar "${name}"?`, `Será executado em ${d.name} exatamente como definido no agent.toml.`);
    if (!confirm) return;
    const r = await guard(() => api(`/api/devices/${d.id}/command`, { body: { name, confirm } }));
    if (r) setOut({ name, ...r });
  };
  return (
    <div className="space-y-2">
      {cmds.map((c) => (
        <div key={c.name} className="flex items-center gap-3 rounded-xl border border-line bg-panel-2 p-2.5">
          <Terminal size={16} className="text-accent" />
          <div className="min-w-0 flex-1"><div className="font-mono text-sm">{c.name}</div><div className="text-xs text-muted">{c.description}</div></div>
          <Button size="sm" disabled={!can("admin")} onClick={() => run(c.name)}>Executar</Button>
        </div>
      ))}
      {out && (
        <pre className="max-h-56 overflow-auto rounded-xl bg-black/40 p-3 font-mono text-xs text-ok">
          $ {out.name} → código {out.returncode}{"\n"}{out.stdout}{out.stderr && `\n${out.stderr}`}
        </pre>
      )}
    </div>
  );
}
