import { useEffect, useState } from "react";
import { Cast, Gamepad2, Play, Zap } from "lucide-react";
import { api } from "../api";
import { useStore } from "../store";
import { Badge, Button, Card, DeviceIcon, Empty, PageHeader, StatusDot } from "../ui";
import { MediaButtons, PowerControls, RemotePad, VolumeControl } from "../controls";

const CONTROL = ["volume", "media", "navigation", "power"];
const usable = (s?: string) => s === "available" || s === "limited";

export default function Control() {
  const { deviceList, guard, can } = useStore();
  const controllable = deviceList.filter((d) => CONTROL.some((k) => usable(d.capabilities[k]?.status)) && (d.agent?.connected || d.adb?.state === "device" || d.capabilities.power?.status === "limited"));
  const [sel, setSel] = useState<string>("");
  const [shortcuts, setShortcuts] = useState<any[]>([]);
  useEffect(() => { if (!sel && controllable[0]) setSel(controllable[0].id); }, [controllable.length]); // eslint-disable-line
  useEffect(() => { api<any[]>("/api/automations").then((a) => setShortcuts(a.filter((x) => x.trigger.type === "manual" && x.enabled))).catch(() => {}); }, []);
  const d = deviceList.find((x) => x.id === sel);
  const casts = deviceList.filter((x) => x.capabilities.cast);

  return (
    <div className="fade-in">
      <PageHeader title="Dan Control" icon={<Gamepad2 size={20} />} subtitle="Controle remoto universal dos aparelhos compatíveis." />
      {shortcuts.length > 0 && (
        <div className="mb-4 flex flex-wrap gap-2">
          {shortcuts.map((s) => (
            <Button key={s.id} variant="subtle" icon={<Zap size={15} className="text-warn" />} disabled={!can("operator")}
              onClick={() => guard(() => api(`/api/automations/${s.id}/run`, { method: "POST" }), `Atalho “${s.name}” executado`)}>{s.name}</Button>
          ))}
        </div>
      )}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[300px_minmax(0,1fr)]">
        <Card className="p-2">
          <div className="px-2 pb-2 pt-1 text-xs font-semibold uppercase tracking-wide text-muted">Dispositivos de saída</div>
          {controllable.length ? controllable.map((x) => (
            <button key={x.id} onClick={() => setSel(x.id)}
              className={`flex w-full items-center gap-3 rounded-xl p-2 text-left transition ${sel === x.id ? "bg-accent/10" : "hover:bg-panel-2"}`}>
              <DeviceIcon device={x} size={18} />
              <div className="min-w-0 flex-1"><div className="truncate text-sm font-medium">{x.name}</div>
                <div className="text-xs text-muted">{x.agent?.connected ? "Agente" : x.adb?.state === "device" ? "ADB" : "Rede (WoL)"}</div></div>
              <StatusDot online={x.online} size={8} />
            </button>
          )) : <Empty icon={<Gamepad2 size={22} />} title="Nada controlável ainda">Instale o agente nos computadores ou conecte TVs/TV Boxes via ADB (página do dispositivo).</Empty>}
        </Card>
        {d ? (
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            <Card className="space-y-5 p-5">
              <div className="flex items-center gap-3"><DeviceIcon device={d} /><div><div className="font-semibold">{d.name}</div><div className="text-xs text-muted">{d.type_label} · {d.ip}</div></div></div>
              {usable(d.capabilities.volume?.status) && <Block title="Volume"><VolumeControl d={d} /></Block>}
              {usable(d.capabilities.media?.status) && <Block title="Reprodução"><MediaButtons d={d} /></Block>}
              <Block title="Energia"><PowerControls d={d} /></Block>
            </Card>
            <Card className="p-5">
              {usable(d.capabilities.navigation?.status) ? <><Block title="Navegação"><RemotePad d={d} /></Block></> :
                <Empty icon={<Gamepad2 size={22} />} title="Sem navegação por menus">{d.agent ? "Computadores são controlados por volume, mídia e energia. Mouse/teclado remoto chega na fase 2." : d.capabilities.navigation?.note}</Empty>}
            </Card>
          </div>
        ) : <Card><Empty icon={<Gamepad2 size={22} />} title="Selecione um dispositivo" /></Card>}
      </div>
      <Card className="mt-4 p-4">
        <h2 className="mb-1 flex items-center gap-2 font-semibold"><Cast size={17} className="text-accent" />Transmitir conteúdo</h2>
        <p className="mb-3 text-sm text-muted">Receptores detectados na rede. O envio de mídia por Google Cast e DLNA está planejado para a próxima fase; hoje você pode enviar arquivos para TV Boxes via ADB pelo Dan Share.</p>
        <div className="flex flex-wrap gap-2">
          {casts.length ? casts.map((c) => <Badge key={c.id} tone="violet"><Play size={11} />{c.name} — {c.capabilities.cast.note.split(".")[0].replace("Detectado: ", "")}</Badge>)
            : <span className="text-sm text-muted">Nenhum receptor Cast/DLNA/AirPlay encontrado.</span>}
        </div>
      </Card>
    </div>
  );
}

const Block = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <div><h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">{title}</h3>{children}</div>
);
