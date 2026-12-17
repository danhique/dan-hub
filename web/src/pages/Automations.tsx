import { useEffect, useState } from "react";
import { ArrowRight, Pencil, Play, Plus, Trash2, Workflow, Zap } from "lucide-react";
import { api } from "../api";
import { useStore } from "../store";
import { ago } from "../format";
import { Badge, Button, Card, Empty, Field, Modal, PageHeader } from "../ui";

interface Rule { id: string; name: string; enabled: number; trigger: any; actions: any[]; last_run: number | null; run_count: number }
interface Meta { triggers: Record<string, string>; actions: Record<string, { label: string; fields: string[]; sensitive: boolean }> }

const TEMPLATES = [
  { name: "Registrar quando um aparelho sair da rede", trigger: { type: "device.offline" }, actions: [{ type: "log", message: "{device} ficou offline ({ip})" }] },
  { name: "Avisar novos dispositivos", trigger: { type: "device.new" }, actions: [{ type: "notify", message: "Novo aparelho na rede: {device} ({ip})" }] },
  { name: "Encaminhar uploads da pasta 'ParaPC'", trigger: { type: "file.uploaded", folder: "ParaPC" }, actions: [{ type: "share.send", device_id: "" }] },
];

export default function Automations() {
  const { guard, can } = useStore();
  const [rules, setRules] = useState<Rule[]>([]);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [edit, setEdit] = useState<Partial<Rule> | null>(null);
  const load = () => api<Rule[]>("/api/automations").then(setRules);
  useEffect(() => { load(); api<Meta>("/api/automations/meta").then(setMeta); }, []);

  return (
    <div className="fade-in">
      <PageHeader title="Automações" icon={<Workflow size={20} />} subtitle="Gatilho → ações. Atalhos manuais aparecem também no Dan Control."
        actions={can("operator") && <Button variant="primary" icon={<Plus size={16} />} onClick={() => setEdit({ name: "", trigger: { type: "manual" }, actions: [{ type: "log", message: "" }], enabled: 1 })}>Nova</Button>} />
      {rules.length ? (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {rules.map((r) => (
            <Card key={r.id} className="p-4">
              <div className="flex items-start gap-3">
                <div className={`grid size-10 place-items-center rounded-xl ${r.enabled ? "bg-accent/10 text-accent" : "bg-panel-3 text-muted"}`}>{r.trigger.type === "manual" ? <Zap size={18} /> : <Workflow size={18} />}</div>
                <div className="min-w-0 flex-1">
                  <div className="font-medium">{r.name}</div>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs">
                    <Badge tone="accent">{meta?.triggers[r.trigger.type] ?? r.trigger.type}{r.trigger.folder ? ` · /${r.trigger.folder}` : ""}{r.trigger.every_minutes ? ` · ${r.trigger.every_minutes} min` : ""}</Badge>
                    <ArrowRight size={12} className="text-muted" />
                    {r.actions.map((a, i) => <Badge key={i} tone={meta?.actions[a.type]?.sensitive ? "warn" : "neutral"}>{meta?.actions[a.type]?.label ?? a.type}</Badge>)}
                  </div>
                  <div className="mt-1.5 text-xs text-muted">Executada {r.run_count}× · última {ago(r.last_run)}</div>
                </div>
                <input type="checkbox" checked={!!r.enabled} disabled={!can("operator")} title="Ativa"
                  onChange={async (e) => { await guard(() => api(`/api/automations/${r.id}`, { method: "PATCH", body: { enabled: e.target.checked } })); load(); }} />
              </div>
              {can("operator") && (
                <div className="mt-3 flex gap-2">
                  <Button size="sm" variant="subtle" icon={<Play size={14} />} onClick={async () => { await guard(() => api(`/api/automations/${r.id}/run`, { method: "POST" }), "Executada"); load(); }}>Executar</Button>
                  <Button size="sm" variant="ghost" icon={<Pencil size={14} />} onClick={() => setEdit(r)}>Editar</Button>
                  <Button size="sm" variant="ghost" icon={<Trash2 size={14} />} onClick={async () => { if (confirm("Excluir automação?")) { await guard(() => api(`/api/automations/${r.id}`, { method: "DELETE" })); load(); } }}>Excluir</Button>
                </div>
              )}
            </Card>
          ))}
        </div>
      ) : (
        <Card className="p-4">
          <Empty icon={<Workflow size={22} />} title="Nenhuma automação">Comece por um modelo:</Empty>
          {can("operator") && <div className="mx-auto grid max-w-2xl gap-2">{TEMPLATES.map((t) => (
            <button key={t.name} onClick={() => setEdit({ ...t, enabled: 1 })} className="flex items-center gap-3 rounded-xl border border-line bg-panel-2 p-3 text-left text-sm hover:border-accent/50"><Plus size={16} className="text-accent" />{t.name}</button>
          ))}</div>}
        </Card>
      )}
      {edit && meta && <Editor rule={edit} meta={meta} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); load(); }} />}
    </div>
  );
}

function Editor({ rule, meta, onClose, onSaved }: { rule: Partial<Rule>; meta: Meta; onClose: () => void; onSaved: () => void }) {
  const { deviceList, guard, askPin } = useStore();
  const [r, setR] = useState<any>(JSON.parse(JSON.stringify(rule)));
  const setTrig = (k: string, v: any) => setR({ ...r, trigger: { ...r.trigger, [k]: v } });
  const setAct = (i: number, k: string, v: any) => setR({ ...r, actions: r.actions.map((a: any, j: number) => (j === i ? { ...a, [k]: v } : a)) });
  const agents = deviceList.filter((d) => d.agent);
  const save = async () => {
    let confirm: string | null = null;
    if (r.actions.some((a: any) => meta.actions[a.type]?.sensitive)) {
      confirm = await askPin("Salvar automação com ação sensível?", "Desligar/reiniciar e comandos exigem administrador e confirmação.");
      if (!confirm) return;
    }
    const body = { name: r.name, enabled: !!r.enabled, trigger: r.trigger, actions: r.actions, confirm };
    const ok = await guard(() => (r.id ? api(`/api/automations/${r.id}`, { method: "PUT", body }) : api("/api/automations", { body })), "Automação salva");
    if (ok) onSaved();
  };
  const deviceSelect = (value: string, onChange: (v: string) => void, list = deviceList, optional = false) => (
    <select value={value ?? ""} onChange={(e) => onChange(e.target.value)}>
      <option value="">{optional ? "Qualquer dispositivo" : "Escolha…"}</option>
      {list.map((d) => <option key={d.id} value={d.id}>{d.name} ({d.ip})</option>)}
    </select>
  );
  return (
    <Modal open wide onClose={onClose} title={r.id ? "Editar automação" : "Nova automação"}
      footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
      <div className="space-y-4">
        <Field label="Nome"><input value={r.name} onChange={(e) => setR({ ...r, name: e.target.value })} /></Field>
        <div className="rounded-xl border border-line p-3">
          <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-accent">Quando</div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Gatilho"><select value={r.trigger.type} onChange={(e) => setR({ ...r, trigger: { type: e.target.value } })}>
              {Object.entries(meta.triggers).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
            {r.trigger.type.startsWith("device.") || r.trigger.type === "agent.connected" ? <Field label="Dispositivo">{deviceSelect(r.trigger.device_id, (v) => setTrig("device_id", v || undefined), deviceList, true)}</Field> : null}
            {r.trigger.type === "file.uploaded" && <Field label="Somente na pasta" hint="Vazio = qualquer pasta"><input value={r.trigger.folder ?? ""} onChange={(e) => setTrig("folder", e.target.value || undefined)} placeholder="ParaPC" /></Field>}
            {r.trigger.type === "schedule" && <Field label="A cada (minutos)"><input type="number" min={1} value={r.trigger.every_minutes ?? 60} onChange={(e) => setTrig("every_minutes", +e.target.value)} /></Field>}
          </div>
        </div>
        <div className="rounded-xl border border-line p-3">
          <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-accent">Então</div>
          <div className="space-y-3">
            {r.actions.map((a: any, i: number) => {
              const m = meta.actions[a.type];
              return (
                <div key={i} className="rounded-lg bg-panel-2 p-3">
                  <div className="flex gap-2">
                    <select value={a.type} onChange={(e) => setR({ ...r, actions: r.actions.map((x: any, j: number) => (j === i ? { type: e.target.value } : x)) })}>
                      {Object.entries(meta.actions).map(([k, v]) => <option key={k} value={k}>{v.label}{v.sensitive ? " 🔒" : ""}</option>)}
                    </select>
                    {r.actions.length > 1 && <Button size="sm" variant="ghost" onClick={() => setR({ ...r, actions: r.actions.filter((_: any, j: number) => j !== i) })}><Trash2 size={14} /></Button>}
                  </div>
                  <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {m?.fields.includes("device_id") && <Field label="Dispositivo">{deviceSelect(a.device_id, (v) => setAct(i, "device_id", v), ["share.send", "command"].includes(a.type) ? agents : deviceList)}</Field>}
                    {m?.fields.includes("message") && <Field label="Mensagem" hint="Variáveis: {device} {ip} {file}"><input value={a.message ?? ""} onChange={(e) => setAct(i, "message", e.target.value)} /></Field>}
                    {m?.fields.includes("level") && <Field label="Volume (0–100)"><input type="number" min={0} max={100} value={a.level ?? ""} onChange={(e) => setAct(i, "level", e.target.value === "" ? undefined : +e.target.value)} /></Field>}
                    {m?.fields.includes("mute") && <Field label="Mudo"><select value={a.mute === undefined ? "" : String(a.mute)} onChange={(e) => setAct(i, "mute", e.target.value === "" ? undefined : e.target.value === "true")}><option value="">Não alterar</option><option value="true">Silenciar</option><option value="false">Reativar som</option></select></Field>}
                    {a.type === "media" && <Field label="Ação"><select value={a.action ?? "play_pause"} onChange={(e) => setAct(i, "action", e.target.value)}><option value="play_pause">Reproduzir/pausar</option><option value="next">Próxima</option><option value="prev">Anterior</option><option value="stop">Parar</option></select></Field>}
                    {a.type === "power" && <Field label="Ação"><select value={a.action ?? "shutdown"} onChange={(e) => setAct(i, "action", e.target.value)}><option value="shutdown">Desligar</option><option value="restart">Reiniciar</option><option value="sleep">Suspender</option></select></Field>}
                    {a.type === "adb.key" && <Field label="Tecla"><select value={a.key ?? "home"} onChange={(e) => setAct(i, "key", e.target.value)}>{["home", "back", "ok", "play_pause", "mute", "vol_up", "vol_down", "power", "sleep", "wakeup"].map((k) => <option key={k}>{k}</option>)}</select></Field>}
                    {a.type === "command" && <Field label="Comando (nome no agent.toml)"><select value={a.name ?? ""} onChange={(e) => setAct(i, "name", e.target.value)}><option value="">Escolha…</option>{(deviceList.find((d) => d.id === a.device_id)?.agent?.commands ?? []).map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}</select></Field>}
                  </div>
                </div>
              );
            })}
            {r.actions.length < 10 && <Button size="sm" variant="ghost" icon={<Plus size={14} />} onClick={() => setR({ ...r, actions: [...r.actions, { type: "log", message: "" }] })}>Adicionar ação</Button>}
          </div>
        </div>
      </div>
    </Modal>
  );
}
