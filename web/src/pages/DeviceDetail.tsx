import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Battery, FolderSync, Link2, MonitorPlay, Pencil, Plug, Thermometer, Trash2, Unplug, Wifi } from "lucide-react";
import { api, type HubEvent } from "../api";
import { useStore } from "../store";
import { ago, bytes, dateTime, duration, rate } from "../format";
import { Badge, Button, Card, CapabilityGrid, DeviceIcon, Empty, Field, IntegrationBadge, Meter, Modal, Segmented, Sparkline, StatusDot } from "../ui";
import { CommandList, MediaButtons, PowerControls, RemotePad, VolumeControl } from "../controls";
import { EventRow } from "./History";
import { TYPE_OPTIONS } from "./Devices";

type Tab = "overview" | "monitor" | "control" | "history";

export default function DeviceDetail() {
  const { id } = useParams();
  const { devices, can, guard, askPin, toast } = useStore();
  const d = devices[id!];
  const [tab, setTab] = useState<Tab>("overview");
  const [editing, setEditing] = useState(false);
  const nav = useNavigate();
  if (!d) return <Card><Empty icon={<Plug size={22} />} title="Dispositivo não encontrado"><Link to="/dispositivos" className="text-accent">Voltar</Link></Empty></Card>;

  const hasAgent = !!d.agent?.connected;
  const remove = async () => {
    if (!confirm(`Remover "${d.name}" da lista? Ele reaparecerá se for descoberto novamente.`)) return;
    if (await guard(() => api(`/api/devices/${d.id}`, { method: "DELETE" }), "Removido")) nav("/dispositivos");
  };
  const adbConnect = async () => {
    const confirmPin = await askPin("Conectar via ADB?", "O aparelho mostrará um pedido de autorização de depuração — aceite na TV/celular. ADB concede controle amplo do aparelho.");
    if (!confirmPin) return;
    const r = await guard(() => api(`/api/devices/${d.id}/adb/connect`, { body: { confirm: confirmPin } }));
    if (r) toast(r.state === "connected" ? "ADB conectado" : "Aceite o pedido de depuração na tela do aparelho e tente de novo.",
                 r.state === "connected" ? "ok" : "info");
  };

  return (
    <div className="fade-in">
      <button onClick={() => nav(-1)} className="mb-3 flex items-center gap-1 text-sm text-muted hover:text-text"><ArrowLeft size={15} />Voltar</button>
      <Card className="mb-4 p-4 sm:p-5">
        <div className="flex flex-wrap items-start gap-4">
          <DeviceIcon device={d} size={30} />
          <div className="min-w-[180px] flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold">{d.name}</h1>
              {can("operator") && <button onClick={() => setEditing(true)} className="rounded p-1 text-muted hover:text-accent" title="Editar"><Pencil size={15} /></button>}
              <StatusDot online={d.online} />
              <span className="text-sm text-muted">{d.online ? `Online há ${duration(d.online_since)}` : `Offline · visto ${ago(d.last_seen)}`}</span>
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted">
              <span>{d.type_label}</span>{d.os && <span>· {d.os}</span>}{d.model && <span>· {d.model}</span>}
              {d.is_hub ? <Badge tone="violet">Servidor Dan Hub</Badge> : <IntegrationBadge level={d.integration} />}
              {d.agent && <Badge tone={hasAgent ? "ok" : "neutral"}>{hasAgent ? `Agente v${d.agent.version}` : "Agente offline"}</Badge>}
              {d.adb && <Badge tone={d.adb.state === "device" ? "ok" : "warn"}>ADB: {({ device: "conectado", unauthorized: "aguardando autorização", disconnected: "desconectado", offline: "offline" } as any)[d.adb.state] ?? d.adb.state}</Badge>}
            </div>
          </div>
          <div className="flex w-full flex-wrap gap-2 sm:w-auto">
            {hasAgent && d.capabilities.files?.status === "available" && <Button size="sm" icon={<FolderSync size={15} />} onClick={() => nav(`/share?device=${d.id}`)}>Arquivos</Button>}
            {hasAgent && d.capabilities.screen?.status === "available" && <Button size="sm" icon={<MonitorPlay size={15} />} onClick={() => nav(`/screen?device=${d.id}`)}>Ver tela</Button>}
          </div>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2.5 text-sm sm:grid-cols-3 lg:grid-cols-6">
          <Info label="IP" value={d.ip} mono />
          <Info label="MAC" value={d.mac} mono />
          <Info label="Fabricante" value={d.vendor} />
          <Info label="Hostname" value={d.hostname} />
          <Info label="Ligado há" value={d.uptime_since ? duration(d.uptime_since) : null} />
          <Info label="Sinal Wi‑Fi" value={d.wifi ? `${d.wifi.percent}%${d.wifi.ssid ? ` · ${d.wifi.ssid}` : ""}` : null} />
          <Info label="Primeira vez" value={dateTime(d.first_seen)} />
          <Info label="Última vez" value={dateTime(d.last_seen)} />
          <Info label="Origem" value={d.sources.join(", ")} />
        </div>
      </Card>

      <div className="mb-4 overflow-x-auto">
        <Segmented value={tab} onChange={setTab} options={[
          { value: "overview", label: "Capacidades" }, { value: "control", label: "Controle" },
          { value: "monitor", label: "Monitoramento" }, { value: "history", label: "Histórico" }]} />
      </div>

      {tab === "overview" && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <Card className="p-4">
            <h2 className="mb-3 font-semibold">Capacidades identificadas</h2>
            <CapabilityGrid caps={d.capabilities} />
          </Card>
          <div className="space-y-4">
            {d.adb && can("admin") && (
              <Card className="p-4">
                <h2 className="mb-2 font-semibold">Integração ADB (experimental)</h2>
                {!d.adb.installed ? <p className="text-sm text-muted">Instale o Android Platform Tools (adb) no servidor para habilitar o controle desta TV/Android.</p> : (
                  <>
                    <p className="mb-3 text-sm text-muted">Serial <span className="font-mono">{d.adb.serial}</span>. Ative "Depuração ADB/pela rede" nas opções de desenvolvedor do aparelho.</p>
                    {d.adb.state === "device"
                      ? <div className="flex flex-wrap gap-2">
                          <Button size="sm" variant="primary" onClick={async () => {
                            const c = await askPin(`Instalar o app Dan Hub em ${d.name}?`, "O app abre sozinho na TV ao terminar (cerca de 1 minuto).");
                            if (c) await guard(() => api(`/api/devices/${d.id}/adb/install-app`, { body: { confirm: c } }), "App instalado");
                          }}>Instalar app Dan Hub</Button>
                          <Button size="sm" icon={<Unplug size={15} />} onClick={() => guard(() => api(`/api/devices/${d.id}/adb/disconnect`, { method: "POST" }), "Desconectado")}>Desconectar</Button>
                        </div>
                      : <Button size="sm" variant="primary" icon={<Link2 size={15} />} onClick={adbConnect}>Conectar via ADB</Button>}
                  </>
                )}
              </Card>
            )}
            <Card className="p-4">
              <h2 className="mb-2 font-semibold">Serviços e portas</h2>
              <div className="flex flex-wrap gap-1.5">
                {d.services.map((s) => <Badge key={s} tone="accent">{s.replace(/^_|\._tcp$/g, "")}</Badge>)}
                {d.open_ports.map((p) => <Badge key={p}>:{p}</Badge>)}
                {!d.services.length && !d.open_ports.length && <span className="text-sm text-muted">Nenhum serviço anunciado.</span>}
              </div>
              {d.info?.ssdp && <p className="mt-3 text-xs text-muted">UPnP: {d.info.ssdp.friendly_name} {d.info.ssdp.manufacturer && `· ${d.info.ssdp.manufacturer}`} {d.info.ssdp.model && `· ${d.info.ssdp.model}`}</p>}
              {d.info?.netbios && <p className="mt-1 text-xs text-muted">NetBIOS: {d.info.netbios.name} {d.info.netbios.workgroup && `(${d.info.netbios.workgroup})`}</p>}
            </Card>
            {d.notes && <Card className="p-4 text-sm"><h2 className="mb-1 font-semibold">Anotações</h2><p className="whitespace-pre-wrap text-muted">{d.notes}</p></Card>}
            {can("operator") && !d.is_hub && <Button variant="danger" size="sm" icon={<Trash2 size={15} />} onClick={remove}>Remover da lista</Button>}
          </div>
        </div>
      )}

      {tab === "control" && (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <Card className="space-y-5 p-4">
            <Section title="Volume"><VolumeControl d={d} />{!["available", "limited"].includes(d.capabilities.volume?.status ?? "") && <Muted>{d.capabilities.volume?.note ?? "Não disponível."}</Muted>}</Section>
            <Section title="Mídia"><MediaButtons d={d} />{!["available", "limited"].includes(d.capabilities.media?.status ?? "") && <Muted>{d.capabilities.media?.note ?? "Não disponível."}</Muted>}</Section>
            <Section title="Energia"><PowerControls d={d} /></Section>
            {d.agent && <Section title="Comandos autorizados"><CommandList d={d} /></Section>}
          </Card>
          {["available", "limited"].includes(d.capabilities.navigation?.status ?? "") ? (
            <Card className="p-4"><h2 className="mb-3 font-semibold">Controle remoto</h2><RemotePad d={d} /></Card>
          ) : (
            <Card className="p-4"><Empty icon={<Plug size={22} />} title="Navegação indisponível">{d.agent ? "Computadores são controlados por volume, mídia, energia e comandos. Mouse/teclado remoto chega na fase 2." : d.capabilities.navigation?.note ?? "Este dispositivo não oferece navegação por menus."}</Empty></Card>
          )}
        </div>
      )}

      {tab === "monitor" && <DeviceMonitor id={d.id} />}
      {tab === "history" && <DeviceHistory id={d.id} />}
      <EditDevice open={editing} onClose={() => setEditing(false)} id={d.id} />
    </div>
  );
}

function Info({ label, value, mono }: { label: string; value?: string | null; mono?: boolean }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] uppercase tracking-wide text-muted">{label}</div>
      <div className={`truncate ${mono ? "font-mono text-[13px]" : ""}`}>{value || <span className="text-muted">—</span>}</div>
    </div>
  );
}
const Section = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <div><h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">{title}</h3>{children}</div>
);
const Muted = ({ children }: { children: React.ReactNode }) => <p className="text-xs text-muted">{children}</p>;

export function DeviceMonitor({ id }: { id: string }) {
  const { devices } = useStore();
  const d = devices[id];
  const [hist, setHist] = useState<any[]>([]);
  const [procs, setProcs] = useState<any>(null);
  useEffect(() => {
    if (!d?.agent?.connected) return;
    api(`/api/devices/${id}/history`).then(setHist).catch(() => {});
    api(`/api/devices/${id}/processes`).then(setProcs).catch(() => {});
  }, [id, d?.agent?.connected]);
  useEffect(() => {
    if (d?.metrics?.ts) setHist((h) => [...h.slice(-179), { ts: d.metrics!.ts, cpu: d.metrics!.cpu, mem_percent: d.metrics!.mem_percent, net_rx_rate: d.metrics!.net_rx_rate, net_tx_rate: d.metrics!.net_tx_rate }]);
  }, [d?.metrics?.ts]); // eslint-disable-line
  if (!d?.agent?.connected || !d.metrics) {
    return <Card><Empty icon={<Thermometer size={22} />} title="Monitoramento detalhado requer o agente">
      Este dispositivo é monitorado apenas pela rede (presença e serviços). Instale o agente Dan Hub em computadores para ver CPU, memória, discos e processos.
    </Empty></Card>;
  }
  const m = d.metrics;
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
      <Card className="space-y-4 p-4">
        <div>
          <Meter label="CPU" value={m.cpu} detail={`${m.cpu_count ?? ""} núcleos`} />
          <Sparkline data={hist.map((h) => h.cpu ?? 0)} max={100} />
        </div>
        <div>
          <Meter label="Memória" value={m.mem_percent} detail={`${bytes(m.mem_used)} / ${bytes(m.mem_total)}`} tone="var(--accent-2)" />
          <Sparkline data={hist.map((h) => h.mem_percent)} max={100} color="var(--accent-2)" />
        </div>
        <div>
          <div className="mb-1 flex justify-between text-xs"><span className="text-muted">Rede</span><span className="font-mono">↓ {rate(m.net_rx_rate)} · ↑ {rate(m.net_tx_rate)}</span></div>
          <Sparkline data={hist.map((h) => (h.net_rx_rate || 0) + (h.net_tx_rate || 0))} color="var(--ok)" />
        </div>
      </Card>
      <Card className="space-y-3 p-4">
        <h3 className="text-sm font-semibold">Armazenamento</h3>
        {m.disks.map((x) => <Meter key={x.mount} label={x.mount} value={x.percent} detail={`${bytes(x.used)} / ${bytes(x.total)}`} />)}
        <div className="grid grid-cols-2 gap-3 pt-2 text-sm">
          <div className="rounded-xl bg-panel-2 p-3"><div className="flex items-center gap-1.5 text-xs text-muted"><Thermometer size={13} />Temperatura</div>
            <div className="mt-1">{m.temperatures?.length ? m.temperatures.slice(0, 3).map((t) => <div key={t.label} className="text-xs"><span className="font-mono">{Math.round(t.current)}°C</span> <span className="text-muted">{t.label}</span></div>) : <span className="text-xs text-muted">Não suportada neste sistema</span>}</div></div>
          <div className="rounded-xl bg-panel-2 p-3"><div className="flex items-center gap-1.5 text-xs text-muted">{m.battery ? <Battery size={13} /> : <Wifi size={13} />}{m.battery ? "Bateria" : "Wi‑Fi"}</div>
            <div className="mt-1 font-mono">{m.battery ? `${m.battery.percent}% ${m.battery.plugged ? "⚡" : ""}` : m.wifi ? `${m.wifi.percent}%` : "cabo / —"}</div></div>
        </div>
      </Card>
      <Card className="overflow-hidden lg:col-span-2">
        <div className="flex items-center justify-between p-4 pb-2">
          <h3 className="text-sm font-semibold">Processos ({procs?.total ?? "…"})</h3>
          <Button size="sm" variant="ghost" onClick={() => api(`/api/devices/${id}/processes`).then(setProcs)}>Atualizar</Button>
        </div>
        <div className="max-h-96 overflow-auto">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-panel text-left text-xs text-muted"><tr><th className="px-4 py-2">Processo</th><th className="px-2">PID</th><th className="px-2">CPU</th><th className="px-2">Memória</th><th className="hidden px-2 sm:table-cell">Usuário</th></tr></thead>
            <tbody>{procs?.processes.map((p: any) => (
              <tr key={p.pid} className="border-t border-line/60"><td className="px-4 py-1.5">{p.name}</td><td className="px-2 font-mono text-xs text-muted">{p.pid}</td>
                <td className="px-2 font-mono text-xs">{p.cpu.toFixed(1)}%</td><td className="px-2 font-mono text-xs">{bytes(p.mem)}</td><td className="hidden px-2 text-xs text-muted sm:table-cell">{p.user}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

function DeviceHistory({ id }: { id: string }) {
  const [events, setEvents] = useState<HubEvent[] | null>(null);
  useEffect(() => { api(`/api/events?device_id=${id}&limit=150`).then(setEvents); }, [id]);
  return <Card className="p-2">{events?.length ? events.map((e) => <EventRow key={e.id} e={e} />) : <Empty icon={<Plug size={22} />} title="Sem eventos para este dispositivo" />}</Card>;
}

function EditDevice({ open, onClose, id }: { open: boolean; onClose: () => void; id: string }) {
  const { devices, guard } = useStore();
  const d = devices[id];
  const [f, setF] = useState({ custom_name: "", device_type: "", notes: "", adb_serial: "" });
  useEffect(() => { if (d && open) setF({ custom_name: d.custom_name ?? "", device_type: d.type, notes: d.notes ?? "", adb_serial: d.info?.adb_serial ?? "" }); }, [open]); // eslint-disable-line
  const save = async () => { if (await guard(() => api(`/api/devices/${id}`, { method: "PATCH", body: f }), "Salvo")) onClose(); };
  return (
    <Modal open={open} onClose={onClose} title="Editar dispositivo" footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
      <div className="space-y-3">
        <Field label="Nome personalizado" hint={`Nome detectado: ${d?.hostname ?? "—"}`}><input value={f.custom_name} onChange={(e) => setF({ ...f, custom_name: e.target.value })} /></Field>
        <Field label="Tipo" hint="Ao definir manualmente, a detecção automática não altera mais o tipo."><select value={f.device_type} onChange={(e) => setF({ ...f, device_type: e.target.value })}>
          {Object.entries(TYPE_OPTIONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        <Field label="Serial ADB (opcional)" hint="Ex.: 192.168.0.40:5555 — para TVs com porta ADB diferente."><input value={f.adb_serial} onChange={(e) => setF({ ...f, adb_serial: e.target.value })} className="font-mono" /></Field>
        <Field label="Anotações"><textarea rows={3} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
      </div>
    </Modal>
  );
}
