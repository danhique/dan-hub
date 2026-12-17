import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Apps, Personalize, Updates } from "./SettingsExtra";
import { Check, Copy, KeyRound, Laptop, Moon, Palette, PlugZap, Radar, Settings, ShieldCheck, Sun, Trash2, UserPlus, Users, X } from "lucide-react";
import { api } from "../api";
import { useStore } from "../store";
import { ago, dateTime } from "../format";
import { Badge, Button, Card, Field, Modal, PageHeader, Segmented } from "../ui";

export default function SettingsPage() {
  const { can, update } = useStore();
  const [params] = useSearchParams();
  type Tab = "agents" | "security" | "users" | "network" | "look" | "custom" | "apps" | "update";
  const [tab, setTab] = useState<Tab>((params.get("tab") as Tab) || (can("admin") ? "agents" : "security"));
  const [system, setSystem] = useState<any>(null);
  useEffect(() => { api("/api/system").then(setSystem); }, []);
  const tabs = [
    ...(can("admin") ? [{ value: "agents" as const, label: "Agentes" }, { value: "custom" as const, label: "Personalizar" }] : []),
    { value: "apps" as const, label: "Apps" },
    { value: "update" as const, label: update?.update_available ? "Atualizações •" : "Atualizações" },
    { value: "security" as const, label: "Segurança" },
    ...(can("admin") ? [{ value: "users" as const, label: "Usuários" }, { value: "network" as const, label: "Rede" }] : []),
    { value: "look" as const, label: "Aparência" },
  ];
  return (
    <div className="fade-in">
      <PageHeader title="Configurações" icon={<Settings size={20} />} subtitle={system ? `Dan Hub v${system.version}` : ""} />
      <div className="mb-4 overflow-x-auto"><Segmented value={tab} onChange={setTab} options={tabs} /></div>
      {tab === "agents" && <Agents system={system} />}
      {tab === "security" && <Security system={system} />}
      {tab === "users" && <UsersTab />}
      {tab === "network" && <Network system={system} />}
      {tab === "look" && <Look />}
      {tab === "custom" && <Personalize />}
      {tab === "apps" && <Apps system={system} />}
      {tab === "update" && <Updates />}
    </div>
  );
}

function CopyBox({ text }: { text: string }) {
  const [ok, setOk] = useState(false);
  return (
    <div className="relative">
      <pre className="overflow-x-auto whitespace-pre-wrap break-all rounded-xl bg-black/40 p-3 pr-10 font-mono text-xs text-text">{text}</pre>
      <button className="absolute right-2 top-2 rounded p-1 text-muted hover:text-accent" title="Copiar"
        onClick={() => { navigator.clipboard?.writeText(text); setOk(true); setTimeout(() => setOk(false), 1500); }}>{ok ? <Check size={15} /> : <Copy size={15} />}</button>
    </div>
  );
}

function Agents({ system }: { system: any }) {
  const { pairings, guard, askPin, deviceList } = useStore();
  const [agents, setAgents] = useState<any[]>([]);
  const [codes, setCodes] = useState<Record<string, string>>({});
  const load = () => api("/api/agents").then((r) => setAgents(r.agents));
  useEffect(() => { load(); }, [pairings.length]);
  const url = system?.urls?.[0] ?? `${location.origin}`;
  const fp = system?.fingerprint;
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <div className="space-y-4">
        <Card className="p-4">
          <h2 className="mb-1 flex items-center gap-2 font-semibold"><PlugZap size={17} className="text-warn" />Pedidos de pareamento</h2>
          <p className="mb-3 text-sm text-muted">Digite o código de 6 dígitos que aparece no computador do agente. Sem o código correto, nenhum computador é autorizado.</p>
          {pairings.length ? pairings.map((p) => (
            <div key={p.id} className="mb-2 rounded-xl border border-warn/40 bg-warn/5 p-3">
              <div className="flex items-center gap-2"><Laptop size={16} /><b>{p.hostname}</b><span className="text-xs text-muted">{p.ip} · {p.platform?.system} {p.platform?.release} · {ago(p.created)}</span></div>
              <div className="mt-2 flex gap-2">
                <input value={codes[p.id] ?? ""} onChange={(e) => setCodes({ ...codes, [p.id]: e.target.value.replace(/\D/g, "").slice(0, 6) })}
                  inputMode="numeric" placeholder="000000" className="max-w-[140px] text-center font-mono tracking-[0.3em]" />
                <Button variant="primary" onClick={() => guard(() => api(`/api/pairings/${p.id}/approve`, { body: { code: codes[p.id] ?? "" } }), "Agente autorizado").then(load)}>Autorizar</Button>
                <Button variant="ghost" onClick={() => guard(() => api(`/api/pairings/${p.id}/reject`, { method: "POST" }))}><X size={16} /></Button>
              </div>
            </div>
          )) : <p className="text-sm text-muted">Nenhum pedido pendente.</p>}
        </Card>
        <Card className="p-4">
          <h2 className="mb-3 font-semibold">Dispositivos autorizados</h2>
          {agents.length ? agents.map((a) => (
            <div key={a.agent_id} className="flex items-center gap-3 border-b border-line/60 py-2.5 last:border-0">
              <span className={`size-2 rounded-full ${a.connected ? "bg-ok" : "bg-muted"}`} />
              <div className="min-w-0 flex-1">
                <div className="text-sm font-medium">{(a.device_id && deviceList.find((d) => d.id === a.device_id)?.name) || a.hostname}</div>
                <div className="text-xs text-muted">pareado {dateTime(a.paired_at)} por {a.paired_by} · {a.connected ? "conectado" : `visto ${ago(a.last_connected)}`}</div>
              </div>
              {a.revoked ? <Badge tone="bad">revogado</Badge> :
                <Button size="sm" variant="danger" onClick={async () => {
                  const confirm = await askPin(`Revogar ${a.hostname}?`, "O agente é desconectado e precisará ser pareado de novo.");
                  if (confirm) { await guard(() => api(`/api/agents/${a.agent_id}/revoke`, { body: { confirm } }), "Revogado"); load(); }
                }}>Revogar</Button>}
            </div>
          )) : <p className="text-sm text-muted">Nenhum agente pareado ainda.</p>}
        </Card>
      </div>
      <Card className="space-y-3 p-4">
        <h2 className="font-semibold">Instalar o agente num computador</h2>
        <p className="text-sm text-muted">No computador (Windows, Linux ou macOS) com Python 3.10+, copie a pasta <code>agent</code> do projeto e rode:</p>
        <div className="text-xs font-semibold uppercase tracking-wide text-muted">Windows (PowerShell)</div>
        <CopyBox text={`cd agent\npy -m pip install -r requirements.txt\npy -m danhub_agent pair ${url}${fp ? ` --fingerprint ${fp}` : ""}\npy -m danhub_agent run`} />
        <div className="text-xs font-semibold uppercase tracking-wide text-muted">Linux / macOS</div>
        <CopyBox text={`cd agent\npython3 -m pip install -r requirements.txt\npython3 -m danhub_agent pair ${url}${fp ? ` --fingerprint ${fp}` : ""}\npython3 -m danhub_agent run`} />
        <p className="text-xs text-muted">Para iniciar com o Windows, use <code>scripts\install-agent-windows.ps1</code> (cria tarefa agendada no login). Permissões (tela, energia, comandos, pasta) ficam no <code>agent.toml</code> do próprio computador.</p>
      </Card>
    </div>
  );
}

function Security({ system }: { system: any }) {
  const { guard, me } = useStore();
  const [f, setF] = useState({ current: "", new_password: "", new_pin: "" });
  const [sessions, setSessions] = useState<any[]>([]);
  const load = () => api("/api/auth/sessions").then(setSessions);
  useEffect(() => { load(); }, []);
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <Card className="space-y-3 p-4">
        <h2 className="flex items-center gap-2 font-semibold"><ShieldCheck size={17} className="text-ok" />Conexão</h2>
        <div className="text-sm"><span className="text-muted">Protocolo: </span>{system?.scheme === "https" ? <Badge tone="ok">HTTPS (TLS)</Badge> : <Badge tone="bad">HTTP sem criptografia</Badge>}</div>
        {system?.fingerprint && <Field label="Impressão digital do certificado (SHA-256)" hint="Os agentes fixam este certificado no pareamento. Se mudar, eles recusam a conexão.">
          <div className="break-all rounded-lg bg-panel-2 p-2 font-mono text-[11px]">{system.fingerprint}</div></Field>}
        <Field label="Endereços na rede local"><div className="space-y-1">{system?.urls?.map((u: string) => <div key={u} className="font-mono text-sm">{u}</div>)}</div></Field>
        <p className="text-xs text-muted">O navegador avisará que o certificado é autoassinado — é esperado numa rede local. Confira a impressão digital acima e aceite uma vez em cada aparelho.</p>
      </Card>
      <Card className="space-y-3 p-4">
        <h2 className="flex items-center gap-2 font-semibold"><KeyRound size={17} className="text-accent" />Minhas credenciais</h2>
        <Field label="Senha atual"><input type="password" value={f.current} onChange={(e) => setF({ ...f, current: e.target.value })} /></Field>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Nova senha (opcional)"><input type="password" value={f.new_password} onChange={(e) => setF({ ...f, new_password: e.target.value })} /></Field>
          <Field label={`Novo PIN ${me.has_pin ? "(vazio mantém)" : ""}`}><input inputMode="numeric" maxLength={8} value={f.new_pin} onChange={(e) => setF({ ...f, new_pin: e.target.value.replace(/\D/g, "") })} /></Field>
        </div>
        <Button variant="primary" onClick={async () => {
          const body: any = { current: f.current };
          if (f.new_password) body.new_password = f.new_password;
          if (f.new_pin) body.new_pin = f.new_pin;
          if (await guard(() => api("/api/auth/credentials", { body }), "Credenciais atualizadas")) setF({ current: "", new_password: "", new_pin: "" });
        }}>Salvar</Button>
      </Card>
      <Card className="p-4 xl:col-span-2">
        <div className="mb-2 flex items-center justify-between">
          <h2 className="font-semibold">Sessões ativas</h2>
          <Button size="sm" variant="danger" onClick={async () => { await guard(() => api("/api/auth/sessions", { method: "DELETE" }), "Outras sessões encerradas"); load(); }}>Encerrar as outras</Button>
        </div>
        {sessions.map((s) => (
          <div key={s.id} className="flex flex-wrap justify-between gap-2 border-b border-line/60 py-2 text-sm last:border-0">
            <span className="font-mono text-xs">{s.ip}</span><span className="max-w-md flex-1 truncate text-xs text-muted">{s.user_agent}</span><span className="text-xs text-muted">{dateTime(s.created_at)}</span>
          </div>
        ))}
      </Card>
    </div>
  );
}

function UsersTab() {
  const { guard, askPin, me } = useStore();
  const [users, setUsers] = useState<any[]>([]);
  const [adding, setAdding] = useState(false);
  const [f, setF] = useState({ username: "", password: "", role: "operator", pin: "" });
  const load = () => api("/api/users").then(setUsers);
  useEffect(() => { load(); }, []);
  const roles = { viewer: "Visualizador — só vê", operator: "Operador — controla, envia arquivos", admin: "Administrador — tudo, inclusive pareamento" };
  return (
    <Card className="p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="flex items-center gap-2 font-semibold"><Users size={17} className="text-accent" />Usuários</h2>
        <Button size="sm" variant="primary" icon={<UserPlus size={15} />} onClick={() => setAdding(true)}>Adicionar</Button>
      </div>
      {users.map((u) => (
        <div key={u.id} className="flex flex-wrap items-center gap-3 border-b border-line/60 py-2.5 last:border-0">
          <div className="min-w-0 flex-1"><div className="font-medium">{u.username} {u.id === me.id && <Badge tone="accent">você</Badge>}</div><div className="text-xs text-muted">desde {dateTime(u.created_at)} {u.has_pin && "· PIN"}</div></div>
          <select className="w-auto" value={u.role} disabled={u.id === me.id} onChange={async (e) => {
            const confirm = await askPin("Alterar papel?"); if (!confirm) return;
            await guard(() => api(`/api/users/${u.id}`, { method: "PATCH", body: { role: e.target.value, confirm } }), "Papel alterado"); load();
          }}>{Object.entries(roles).map(([k, v]) => <option key={k} value={k}>{v.split(" — ")[0]}</option>)}</select>
          {u.id !== me.id && <Button size="sm" variant="ghost" onClick={async () => {
            const confirm = await askPin(`Excluir ${u.username}?`); if (!confirm) return;
            await guard(() => api(`/api/users/${u.id}`, { method: "DELETE", body: { confirm } }), "Excluído"); load();
          }}><Trash2 size={15} /></Button>}
        </div>
      ))}
      <Modal open={adding} onClose={() => setAdding(false)} title="Novo usuário" footer={<><Button variant="ghost" onClick={() => setAdding(false)}>Cancelar</Button>
        <Button variant="primary" onClick={async () => {
          const confirm = await askPin("Confirmar criação de usuário"); if (!confirm) return;
          if (await guard(() => api("/api/users", { body: { ...f, pin: f.pin || null, confirm } }), "Usuário criado")) { setAdding(false); load(); }
        }}>Criar</Button></>}>
        <div className="space-y-3">
          <Field label="Usuário"><input value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field>
          <Field label="Senha (mín. 8)"><input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field>
          <Field label="PIN (opcional)"><input inputMode="numeric" value={f.pin} onChange={(e) => setF({ ...f, pin: e.target.value.replace(/\D/g, "") })} /></Field>
          <Field label="Papel"><select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>{Object.entries(roles).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        </div>
      </Modal>
    </Card>
  );
}

function Network({ system }: { system: any }) {
  const { guard } = useStore();
  const [s, setS] = useState<any>(null);
  useEffect(() => { api("/api/settings").then(setS); }, []);
  if (!s) return null;
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <Card className="space-y-3 p-4">
        <h2 className="flex items-center gap-2 font-semibold"><Radar size={17} className="text-accent" />Descoberta</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Intervalo de varredura (s)"><input type="number" min={15} value={s.scan_interval} onChange={(e) => setS({ ...s, scan_interval: +e.target.value })} /></Field>
          <Field label="Offline após (s) sem resposta"><input type="number" min={30} value={s.offline_after} onChange={(e) => setS({ ...s, offline_after: +e.target.value })} /></Field>
        </div>
        <Field label="Sub-redes (vazio = detectar automaticamente)" hint="Separe por vírgula. Ex.: 192.168.0.0/24, 192.168.1.0/24">
          <input value={s.subnets.join(", ")} onChange={(e) => setS({ ...s, subnets: e.target.value.split(",").map((x: string) => x.trim()).filter(Boolean) })} className="font-mono" /></Field>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Duração da sessão (horas)"><input type="number" min={1} value={s.session_hours} onChange={(e) => setS({ ...s, session_hours: +e.target.value })} /></Field>
          <Field label="Upload máximo (MB)"><input type="number" min={1} value={s.max_upload_mb} onChange={(e) => setS({ ...s, max_upload_mb: +e.target.value })} /></Field>
        </div>
        <label className="flex items-start gap-2 rounded-xl border border-bad/30 bg-bad/5 p-3 text-sm">
          <input type="checkbox" checked={s.allow_external} onChange={(e) => setS({ ...s, allow_external: e.target.checked })} className="mt-1" />
          <span><b>Permitir acesso de fora da rede local</b><br /><span className="text-xs text-muted">Não recomendado. Para acesso remoto, prefira uma VPN (WireGuard/Tailscale) em vez de abrir portas no roteador.</span></span>
        </label>
        <Button variant="primary" onClick={() => guard(() => api("/api/settings", { method: "PATCH", body: s }).then(setS), "Configurações salvas")}>Salvar</Button>
      </Card>
      <Card className="space-y-2 p-4 text-sm">
        <h2 className="font-semibold">Integrações do servidor</h2>
        <div className="flex justify-between"><span className="text-muted">mDNS/Bonjour</span>{system?.mdns ? <Badge tone="ok">ativo</Badge> : <Badge tone="bad">indisponível</Badge>}</div>
        <div className="flex justify-between"><span className="text-muted">ADB (TV Box / Android)</span>{system?.adb_installed ? <Badge tone="ok">instalado</Badge> : <Badge tone="warn">não instalado</Badge>}</div>
        <p className="pt-2 text-xs text-muted">Para habilitar TVs/TV Boxes Android, instale o Android Platform Tools no servidor e deixe o <code>adb</code> no PATH.</p>
      </Card>
    </div>
  );
}

function Look() {
  const { theme, toggleTheme } = useStore();
  return (
    <Card className="max-w-md space-y-3 p-4">
      <h2 className="flex items-center gap-2 font-semibold"><Palette size={17} className="text-accent" />Tema</h2>
      <div className="grid grid-cols-2 gap-3">
        {(["dark", "light"] as const).map((t) => (
          <button key={t} onClick={() => theme !== t && toggleTheme()}
            className={`rounded-xl border p-4 text-left ${theme === t ? "border-accent bg-accent/5" : "border-line"}`}>
            {t === "dark" ? <Moon size={18} /> : <Sun size={18} />}
            <div className="mt-2 text-sm font-medium">{t === "dark" ? "Escuro" : "Claro"}</div>
          </button>
        ))}
      </div>
    </Card>
  );
}
