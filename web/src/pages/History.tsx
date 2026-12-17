import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRightLeft, History as HistoryIcon, LogIn, Search, Settings2, ShieldAlert, Wifi, WifiOff, Workflow, Cpu } from "lucide-react";
import { api, type HubEvent } from "../api";
import { useStore } from "../store";
import { dateTime } from "../format";
import { Button, Card, Empty, PageHeader, Segmented } from "../ui";

const CATS = [
  { value: "", label: "Tudo" }, { value: "device", label: "Dispositivos" }, { value: "audit", label: "Segurança" },
  { value: "share", label: "Arquivos" }, { value: "automation", label: "Automações" }, { value: "system", label: "Sistema" },
];

function iconFor(e: HubEvent) {
  if (e.kind === "device.online" || e.kind === "agent.connected") return <Wifi size={15} className="text-ok" />;
  if (e.kind === "device.offline" || e.kind === "agent.disconnected") return <WifiOff size={15} className="text-muted" />;
  if (e.kind === "device.new") return <Cpu size={15} className="text-accent" />;
  if (e.kind.startsWith("auth.failed") || e.kind.includes("auth_failed") || e.kind.includes("denied")) return <ShieldAlert size={15} className="text-bad" />;
  if (e.kind.startsWith("auth.")) return <LogIn size={15} className="text-accent-2" />;
  if (e.category === "share") return <ArrowRightLeft size={15} className="text-accent" />;
  if (e.category === "automation") return <Workflow size={15} className="text-warn" />;
  if (e.category === "audit") return <Settings2 size={15} className="text-accent-2" />;
  return <HistoryIcon size={15} className="text-muted" />;
}

export function EventRow({ e, compact }: { e: HubEvent; compact?: boolean }) {
  return (
    <div className="flex items-start gap-3 rounded-lg px-2 py-2 hover:bg-panel-2">
      <span className="mt-0.5">{iconFor(e)}</span>
      <div className="min-w-0 flex-1">
        <div className={`text-sm ${compact ? "truncate" : ""}`}>
          {e.device_id ? <Link to={`/dispositivos/${e.device_id}`} className="hover:text-accent">{e.message}</Link> : e.message}
        </div>
        <div className="text-[11px] text-muted">{dateTime(e.ts)}{e.actor && ` · ${e.actor}`}{e.ip && ` · ${e.ip}`}</div>
      </div>
    </div>
  );
}

export default function HistoryPage() {
  const { events: live } = useStore();
  const [cat, setCat] = useState("");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<HubEvent[]>([]);
  const load = (before?: number) => {
    const p = new URLSearchParams({ limit: "150" });
    if (cat) p.set("category", cat);
    if (q) p.set("q", q);
    if (before) p.set("before", String(before));
    return api<HubEvent[]>(`/api/events?${p}`).then((r) => setRows((x) => (before ? [...x, ...r] : r)));
  };
  useEffect(() => { const t = setTimeout(() => load(), 250); return () => clearTimeout(t); }, [cat, q]); // eslint-disable-line
  useEffect(() => { // novos eventos ao vivo
    const top = live[0];
    if (top && (!cat || top.category === cat) && (!q || top.message.toLowerCase().includes(q.toLowerCase())) && top.id && !rows.some((r) => r.id === top.id))
      setRows((x) => [top, ...x]);
  }, [live[0]?.id]); // eslint-disable-line

  return (
    <div className="fade-in">
      <PageHeader title="Histórico" icon={<HistoryIcon size={20} />} subtitle="Registro de atividades: conexões, acessos, transferências e ações sensíveis." />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="overflow-x-auto"><Segmented value={cat} onChange={setCat} options={CATS} /></div>
        <div className="relative min-w-[200px] flex-1">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filtrar mensagens…" className="pl-9" />
        </div>
      </div>
      <Card className="p-2">
        {rows.length ? rows.map((e) => <EventRow key={e.id} e={e} />) : <Empty icon={<HistoryIcon size={22} />} title="Nada por aqui" />}
        {rows.length >= 150 && <div className="p-2 text-center"><Button size="sm" variant="ghost" onClick={() => load(rows[rows.length - 1].ts)}>Carregar mais</Button></div>}
      </Card>
    </div>
  );
}
