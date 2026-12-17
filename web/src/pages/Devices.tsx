import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Cpu, LayoutGrid, List, Plus, Search } from "lucide-react";
import { api } from "../api";
import { useStore } from "../store";
import { ago } from "../format";
import { Button, Card, DeviceIcon, Empty, Field, IntegrationBadge, Modal, PageHeader, Segmented, StatusDot } from "../ui";
import { DeviceCard } from "../components";

export const TYPE_OPTIONS: Record<string, string> = {
  computer: "Computador", laptop: "Notebook", tv: "Smart TV", tvbox: "TV Box", phone: "Smartphone", tablet: "Tablet",
  router: "Roteador", printer: "Impressora", speaker: "Caixa de som", console: "Console", nas: "Armazenamento (NAS)",
  camera: "Câmera", iot: "Dispositivo inteligente", unknown: "Desconhecido",
};

export default function Devices() {
  const { deviceList, can } = useStore();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<"all" | "online" | "offline">("all");
  const [level, setLevel] = useState<"all" | "integrated" | "other">("all");
  const [view, setView] = useState<"grid" | "table">(() => (window.innerWidth > 1100 ? "table" : "grid"));
  const [adding, setAdding] = useState(false);
  const nav = useNavigate();

  const list = useMemo(() => deviceList.filter((d) => {
    if (status !== "all" && d.online !== (status === "online")) return false;
    if (level === "integrated" && d.integration !== "integrated") return false;
    if (level === "other" && d.integration === "integrated") return false;
    const hay = `${d.name} ${d.ip} ${d.mac} ${d.vendor} ${d.type_label} ${d.os} ${d.hostname}`.toLowerCase();
    return hay.includes(q.toLowerCase());
  }), [deviceList, q, status, level]);

  return (
    <div className="fade-in">
      <PageHeader title="Dispositivos" icon={<Cpu size={20} />} subtitle={`${list.length} de ${deviceList.length} · descobertos automaticamente ou cadastrados`}
        actions={can("operator") && <Button variant="primary" icon={<Plus size={16} />} onClick={() => setAdding(true)}>Cadastrar</Button>} />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative min-w-[200px] flex-1">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Buscar por nome, IP, MAC, fabricante…" className="pl-9" />
        </div>
        <Segmented value={status} onChange={setStatus} options={[{ value: "all", label: "Todos" }, { value: "online", label: "Online" }, { value: "offline", label: "Offline" }]} />
        <Segmented value={level} onChange={setLevel} options={[{ value: "all", label: "Qualquer" }, { value: "integrated", label: "Integrados" }, { value: "other", label: "Só identificados" }]} />
        <Segmented value={view} onChange={setView} options={[{ value: "grid", label: <LayoutGrid size={14} /> }, { value: "table", label: <List size={14} /> }]} />
      </div>

      {!list.length ? (
        <Card><Empty icon={<Search size={22} />} title="Nenhum dispositivo encontrado">Ajuste os filtros ou rode uma varredura.</Empty></Card>
      ) : view === "grid" ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">{list.map((d) => <DeviceCard key={d.id} d={d} />)}</div>
      ) : (
        <Card className="overflow-x-auto">
          <table className="w-full min-w-[880px] text-sm">
            <thead className="border-b border-line text-left text-xs uppercase tracking-wide text-muted">
              <tr>{["", "Dispositivo", "IP", "MAC", "Tipo / sistema", "Sinal", "Integração", "Visto"].map((h) => <th key={h} className="px-3 py-2.5 font-medium">{h}</th>)}</tr>
            </thead>
            <tbody>
              {list.map((d) => (
                <tr key={d.id} onClick={() => nav(`/dispositivos/${d.id}`)} className="cursor-pointer border-b border-line/60 last:border-0 hover:bg-panel-2">
                  <td className="w-10 px-3 py-2"><StatusDot online={d.online} size={8} /></td>
                  <td className="px-3 py-2"><div className="flex items-center gap-2.5"><DeviceIcon device={d} size={16} /><div><div className="font-medium">{d.name}</div><div className="text-xs text-muted">{d.vendor ?? d.hostname ?? ""}</div></div></div></td>
                  <td className="px-3 py-2 font-mono text-xs">{d.ip ?? "—"}</td>
                  <td className="px-3 py-2 font-mono text-xs text-muted">{d.mac ?? "—"}</td>
                  <td className="px-3 py-2 text-xs">{d.type_label}<div className="text-muted">{d.os ?? ""}</div></td>
                  <td className="px-3 py-2 text-xs">{d.wifi ? `${d.wifi.percent}%` : <span className="text-muted">—</span>}</td>
                  <td className="px-3 py-2"><IntegrationBadge level={d.integration} /></td>
                  <td className="px-3 py-2 text-xs text-muted">{d.online ? "agora" : ago(d.last_seen)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      <p className="mt-3 text-xs text-muted">
        Intensidade de sinal só é conhecida para computadores com agente (sinal do próprio Wi‑Fi). Para os demais, exigiria a API do roteador — ver Limitações na documentação.
      </p>
      <AddDevice open={adding} onClose={() => setAdding(false)} />
    </div>
  );
}

function AddDevice({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { guard } = useStore();
  const [f, setF] = useState({ name: "", ip: "", device_type: "tv", mac: "" });
  const nav = useNavigate();
  const save = async () => {
    const d = await guard(() => api("/api/devices", { body: { ...f, mac: f.mac || null } }), "Dispositivo cadastrado");
    if (d) { onClose(); nav(`/dispositivos/${d.id}`); }
  };
  return (
    <Modal open={open} onClose={onClose} title="Cadastrar dispositivo"
      footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
      <div className="space-y-3">
        <Field label="Nome"><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="TV da sala" /></Field>
        <Field label="Endereço IP" hint="Dica: reserve um IP fixo para o aparelho no roteador (DHCP estático)."><input value={f.ip} onChange={(e) => setF({ ...f, ip: e.target.value })} placeholder="192.168.0.50" className="font-mono" /></Field>
        <Field label="Tipo"><select value={f.device_type} onChange={(e) => setF({ ...f, device_type: e.target.value })}>
          {Object.entries(TYPE_OPTIONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        <Field label="MAC (opcional)" hint="Permite ligar via Wake-on-LAN."><input value={f.mac} onChange={(e) => setF({ ...f, mac: e.target.value })} placeholder="aa:bb:cc:dd:ee:ff" className="font-mono" /></Field>
      </div>
    </Modal>
  );
}
