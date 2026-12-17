import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Activity, ArrowRight, CheckCircle2, Cpu, LayoutDashboard, Network, PlugZap, Power, Radar, Zap } from "lucide-react";
import { useStore } from "../store";
import { ago, bytes, rate } from "../format";
import { Badge, Button, Card, Empty, Meter, PageHeader, Stat } from "../ui";
import { DeviceCard, NetworkMap } from "../components";
import { EventRow } from "./History";

export default function Dashboard() {
  const { deviceList, scan, events, hubMetrics, pairings, can, ui, guard } = useStore();
  const show = (k: string) => ui.dashboard[k] !== false;
  const [shortcuts, setShortcuts] = useState<any[]>([]);
  useEffect(() => {
    api<any[]>("/api/automations").then((a) => setShortcuts(a.filter((x) => x.trigger.type === "manual" && x.enabled))).catch(() => {});
  }, []);
  const online = deviceList.filter((d) => d.online).length;
  const offline = deviceList.length - online;
  const integrated = deviceList.filter((d) => d.integration === "integrated").length;
  const agents = deviceList.filter((d) => d.agent?.connected).length;

  return (
    <div className="fade-in">
      <PageHeader title={ui.house_name || "Dashboard"} icon={<LayoutDashboard size={20} />}
        subtitle={scan?.networks.length ? `Rede ${scan.networks.join(", ")} · última varredura ${ago(scan.last_scan)}` : "Preparando descoberta da rede…"} />

      {pairings.length > 0 && can("admin") && (
        <Link to="/configuracoes" className="card mb-4 flex items-center gap-3 border-warn/40 bg-warn/5 p-3.5 text-sm">
          <PlugZap className="text-warn" size={20} />
          <span className="flex-1"><b>{pairings.length}</b> computador(es) pedindo pareamento — confirme o código para autorizar.</span>
          <ArrowRight size={16} />
        </Link>
      )}

      {ui.welcome && <p className="mb-4 text-sm text-muted">{ui.welcome}</p>}
      {show("shortcuts") && shortcuts.length > 0 && (
        <div className="mb-4 flex flex-wrap gap-2">
          {shortcuts.map((s) => (
            <Button key={s.id} variant="subtle" icon={<Zap size={15} className="text-warn" />} disabled={!can("operator")}
              onClick={() => guard(() => api(`/api/automations/${s.id}/run`, { method: "POST" }), `“${s.name}” executado`)}>{s.name}</Button>
          ))}
        </div>
      )}

      {show("stats") && <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Conectados" value={online} sub={`de ${deviceList.length} conhecidos`} icon={<CheckCircle2 size={20} />} tone="ok" />
        <Stat label="Desconectados" value={offline} sub="vistos anteriormente" icon={<Power size={20} />} tone="muted" />
        <Stat label="Integrados" value={integrated} sub={`${agents} agente(s) ativo(s)`} icon={<PlugZap size={20} />} tone="violet" />
        <Stat label="Tráfego do Hub" value={<span className="text-lg">↓ {rate(hubMetrics?.net_rx_rate)}</span>}
          sub={`↑ ${rate(hubMetrics?.net_tx_rate)}`} icon={<Network size={20} />} />
      </div>}

      <div className="mt-4 grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
        {show("map") && <Card className="p-4">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="font-semibold">Mapa da rede</h2>
            <div className="flex gap-1.5">
              <Badge tone="accent">— integrado</Badge><Badge>- - offline</Badge>
            </div>
          </div>
          {deviceList.length ? <NetworkMap devices={deviceList} /> :
            <Empty icon={<Radar size={22} />} title="Procurando dispositivos…">A primeira varredura leva alguns segundos.</Empty>}
        </Card>}
        <div className="flex flex-col gap-4">
          {show("server") && <Card className="p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="flex items-center gap-2 font-semibold"><Cpu size={16} className="text-accent" />Servidor Dan Hub</h2>
              <Link to="/monitoramento" className="text-xs text-accent">Detalhes</Link>
            </div>
            <div className="space-y-3">
              <Meter label="CPU" value={hubMetrics?.cpu} />
              <Meter label="Memória" value={hubMetrics?.mem_percent} detail={hubMetrics ? `${bytes(hubMetrics.mem_used)} / ${bytes(hubMetrics.mem_total)}` : ""} />
              {hubMetrics?.disks?.[0] && <Meter label={`Disco ${hubMetrics.disks[0].mount}`} value={hubMetrics.disks[0].percent} detail={bytes(hubMetrics.disks[0].total)} />}
            </div>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {scan?.methods.map((m) => <Badge key={m} tone="accent">{m}</Badge>)}
            </div>
          </Card>}
          {show("activity") && <Card className="flex min-h-0 flex-1 flex-col p-4">
            <div className="mb-2 flex items-center justify-between">
              <h2 className="flex items-center gap-2 font-semibold"><Activity size={16} className="text-accent" />Atividade recente</h2>
              <Link to="/historico" className="text-xs text-accent">Histórico</Link>
            </div>
            <div className="-mx-1 max-h-80 overflow-y-auto">
              {events.slice(0, 12).map((e, i) => <EventRow key={e.id ?? i} e={e} compact />)}
              {!events.length && <p className="p-3 text-sm text-muted">Nenhum evento ainda.</p>}
            </div>
          </Card>}
        </div>
      </div>

      {show("devices") && <>
      <div className="mt-6 mb-3 flex items-center justify-between">
        <h2 className="font-semibold">Dispositivos</h2>
        <Link to="/dispositivos" className="flex items-center gap-1 text-sm text-accent">Ver todos <ArrowRight size={14} /></Link>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {deviceList.slice(0, 9).map((d) => <DeviceCard key={d.id} d={d} />)}
      </div>
      </>}
    </div>
  );
}
