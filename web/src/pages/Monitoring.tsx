import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Activity, Cpu, Radar, Server } from "lucide-react";
import { api } from "../api";
import { useStore } from "../store";
import { ago, bytes, duration, rate } from "../format";
import { Badge, Card, Empty, Meter, PageHeader, Sparkline } from "../ui";

export default function Monitoring() {
  const { hubMetrics, deviceList, scan } = useStore();
  const [hist, setHist] = useState<any[]>([]);
  useEffect(() => { api("/api/monitoring").then((m) => setHist(m.hub.history)).catch(() => {}); }, []);
  useEffect(() => { if (hubMetrics?.ts) setHist((h) => [...h.slice(-179), hubMetrics]); }, [hubMetrics?.ts]); // eslint-disable-line
  const agents = deviceList.filter((d) => d.agent?.connected && d.metrics);
  const m = hubMetrics;

  return (
    <div className="fade-in">
      <PageHeader title="Monitoramento" icon={<Activity size={20} />} subtitle="Servidor, computadores com agente e saúde da descoberta." />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="space-y-4 p-4 lg:col-span-2">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 font-semibold"><Server size={17} className="text-accent" />Servidor Dan Hub</h2>
            {m?.platform && <span className="text-xs text-muted">{m.platform.system} {m.platform.release} · ligado há {duration(m.boot_time)}</span>}
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <div><Meter label="CPU" value={m?.cpu} /><Sparkline data={hist.map((h) => h.cpu ?? 0)} max={100} /></div>
            <div><Meter label="Memória" value={m?.mem_percent} detail={bytes(m?.mem_total)} tone="var(--accent-2)" /><Sparkline data={hist.map((h) => h.mem_percent)} max={100} color="var(--accent-2)" /></div>
            <div>
              <div className="mb-1 flex justify-between text-xs"><span className="text-muted">Rede</span><span className="font-mono">↓{rate(m?.net_rx_rate)} ↑{rate(m?.net_tx_rate)}</span></div>
              <Sparkline data={hist.map((h) => (h.net_rx_rate || 0) + (h.net_tx_rate || 0))} color="var(--ok)" />
            </div>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {m?.disks.map((x) => <Meter key={x.mount} label={`Disco ${x.mount}`} value={x.percent} detail={`${bytes(x.used)} / ${bytes(x.total)}`} />)}
          </div>
          {m?.temperatures?.length ? <div className="flex flex-wrap gap-2">{m.temperatures.map((t) => <Badge key={t.label}>{t.label}: {Math.round(t.current)}°C</Badge>)}</div> : null}
        </Card>
        <Card className="space-y-3 p-4">
          <h2 className="flex items-center gap-2 font-semibold"><Radar size={17} className="text-accent" />Descoberta</h2>
          <Row k="Redes" v={scan?.networks.join(", ") || "—"} />
          <Row k="Última varredura" v={`${ago(scan?.last_scan)} (${scan?.last_duration ?? "—"} s)`} />
          <Row k="Intervalo" v={`${scan?.interval ?? "—"} s`} />
          <Row k="Dispositivos" v={`${deviceList.filter((d) => d.online).length} online / ${deviceList.length}`} />
          <Row k="mDNS" v={scan?.mdns ? "ativo (contínuo)" : "indisponível"} />
          {scan?.last_error && <p className="rounded-lg bg-bad/10 p-2 text-xs text-bad">{scan.last_error}</p>}
          <div className="flex flex-wrap gap-1.5 pt-1">{scan?.methods.map((x) => <Badge key={x} tone="accent">{x}</Badge>)}</div>
        </Card>
      </div>

      <h2 className="mb-3 mt-6 flex items-center gap-2 font-semibold"><Cpu size={17} className="text-accent" />Computadores com agente</h2>
      {agents.length ? (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {agents.map((d) => (
            <Link key={d.id} to={`/dispositivos/${d.id}`} className="card card-hover space-y-3 p-4">
              <div className="flex items-center justify-between"><span className="font-medium">{d.name}</span><span className="text-xs text-muted">{d.os}</span></div>
              <Meter label="CPU" value={d.metrics!.cpu} />
              <Meter label="Memória" value={d.metrics!.mem_percent} detail={bytes(d.metrics!.mem_total)} tone="var(--accent-2)" />
              {d.metrics!.disks[0] && <Meter label={`Disco ${d.metrics!.disks[0].mount}`} value={d.metrics!.disks[0].percent} />}
              <div className="flex justify-between text-xs text-muted">
                <span>↓ {rate(d.metrics!.net_rx_rate)} · ↑ {rate(d.metrics!.net_tx_rate)}</span>
                <span>{d.wifi ? `Wi‑Fi ${d.wifi.percent}%` : ""} {d.metrics!.battery ? `· 🔋 ${d.metrics!.battery.percent}%` : ""}</span>
              </div>
            </Link>
          ))}
        </div>
      ) : <Card><Empty icon={<Cpu size={22} />} title="Nenhum agente conectado">Instale o agente Dan Hub (ver Configurações → Agentes) para monitorar CPU, memória, discos, processos e temperatura.</Empty></Card>}
    </div>
  );
}

const Row = ({ k, v }: { k: string; v: string }) => (
  <div className="flex justify-between gap-3 text-sm"><span className="text-muted">{k}</span><span className="text-right font-mono text-xs">{v}</span></div>
);
