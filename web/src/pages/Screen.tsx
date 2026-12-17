import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Clock3, Expand, Hand, Loader2, MonitorPlay, MonitorX, ShieldCheck, Smartphone, Square, Tv } from "lucide-react";
import { api, getToken, wsUrl } from "../api";
import { useStore } from "../store";
import { Badge, Button, Card, Empty, Field, PageHeader } from "../ui";

interface Session { id: string; status: "requested" | "active" | "denied" | "ended"; reason: string | null; hostname: string; frames: number }

export default function Screen() {
  const { deviceList, askPin, guard, can } = useStore();
  const [params] = useSearchParams();
  const candidates = deviceList.filter((d) => d.agent?.connected);
  const [dev, setDev] = useState(params.get("device") ?? candidates[0]?.id ?? "");
  const [fps, setFps] = useState(5);
  const [quality, setQuality] = useState(60);
  const [session, setSession] = useState<Session | null>(null);
  const [fpsShown, setFpsShown] = useState(0);
  const img = useRef<HTMLImageElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const ws = useRef<WebSocket | null>(null);
  useEffect(() => { if (!dev && candidates[0]) setDev(candidates[0].id); }, [candidates.length]); // eslint-disable-line
  useEffect(() => () => ws.current?.close(), []);

  const device = deviceList.find((d) => d.id === dev);
  const cap = device?.capabilities.screen;

  const start = async () => {
    const confirm = await askPin("Ver a tela?", `O pedido aparecerá na tela de ${device?.name}. Só começa se alguém clicar em “Permitir” lá.`);
    if (!confirm) return;
    const s = await guard(() => api<Session>("/api/screen/sessions", { body: { device_id: dev, confirm, fps, quality } }));
    if (!s) return;
    setSession(s);
    const sock = new WebSocket(wsUrl(`/api/screen/ws/${s.id}`));
    sock.binaryType = "blob";
    ws.current = sock;
    let count = 0;
    const tick = window.setInterval(() => { setFpsShown(count); count = 0; }, 1000);
    let lastUrl = "";
    sock.onopen = () => sock.send(JSON.stringify({ token: getToken() }));
    sock.onmessage = (ev) => {
      if (typeof ev.data === "string") {
        const m = JSON.parse(ev.data);
        if (m.type === "status") setSession(m.session);
        return;
      }
      const url = URL.createObjectURL(ev.data);
      if (img.current) img.current.src = url;
      if (lastUrl) URL.revokeObjectURL(lastUrl);
      lastUrl = url;
      count++;
    };
    sock.onclose = () => { window.clearInterval(tick); setFpsShown(0); };
  };
  const stop = () => {
    ws.current?.send(JSON.stringify({ type: "stop" }));
    if (session) api(`/api/screen/sessions/${session.id}`, { method: "DELETE" }).catch(() => {});
  };
  const active = session?.status === "active";

  return (
    <div className="fade-in">
      <PageHeader title="Dan Screen" icon={<MonitorPlay size={20} />} subtitle="Visualização de tela com consentimento explícito no aparelho compartilhado." />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[320px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Card className="space-y-3 p-4">
            <Field label="Computador">
              <select value={dev} onChange={(e) => setDev(e.target.value)} disabled={!!session && ["requested", "active"].includes(session.status)}>
                {!candidates.length && <option value="">Nenhum agente conectado</option>}
                {candidates.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </Field>
            {cap && cap.status !== "available" && <p className="rounded-lg bg-warn/10 p-2 text-xs text-warn">{cap.note}</p>}
            <div className="grid grid-cols-2 gap-3">
              <Field label={`Quadros/s: ${fps}`}><input type="range" min={1} max={12} value={fps} onChange={(e) => setFps(+e.target.value)} /></Field>
              <Field label={`Qualidade: ${quality}`}><input type="range" min={30} max={90} step={5} value={quality} onChange={(e) => setQuality(+e.target.value)} /></Field>
            </div>
            {session && ["requested", "active"].includes(session.status) ? (
              <Button variant="danger" className="w-full" icon={<Square size={15} />} onClick={stop}>Encerrar</Button>
            ) : (
              <Button variant="primary" className="w-full" icon={<MonitorPlay size={16} />} disabled={!can("operator") || cap?.status !== "available"} onClick={start}>Solicitar visualização</Button>
            )}
            <div className="flex gap-2 rounded-xl bg-panel-2 p-3 text-xs text-muted">
              <ShieldCheck size={16} className="shrink-0 text-ok" />
              <span>Cada sessão pede autorização na tela do computador (recusa automática em 30 s) e exibe um aviso fixo com botão “Parar” enquanto durar.</span>
            </div>
          </Card>
          <Card className="p-4">
            <h3 className="mb-2 text-sm font-semibold">Próximas etapas</h3>
            <ul className="space-y-2 text-xs text-muted">
              <Roadmap icon={<Hand size={14} />} text="Controle de mouse e teclado, com segundo consentimento" />
              <Roadmap icon={<Clock3 size={14} />} text="WebRTC (vídeo H.264/VP8, menor latência)" />
              <Roadmap icon={<Smartphone size={14} />} text="Tela do celular → computador (app Android, MediaProjection)" />
              <Roadmap icon={<Tv size={14} />} text="Transmitir tela para TV (Google Cast / Miracast)" />
            </ul>
          </Card>
        </div>
        <Card className="overflow-hidden">
          <div className="flex items-center gap-2 border-b border-line px-4 py-2.5 text-sm">
            <span className="font-medium">{session?.hostname ?? device?.name ?? "—"}</span>
            {session && <Badge tone={active ? "ok" : session.status === "requested" ? "warn" : "neutral"}>
              {{ requested: "aguardando consentimento", active: "ao vivo", denied: "recusado", ended: "encerrado" }[session.status]}</Badge>}
            {active && <span className="font-mono text-xs text-muted">{fpsShown} qps</span>}
            {active && <button className="ml-auto rounded p-1 text-muted hover:text-text" onClick={() => box.current?.requestFullscreen?.()} title="Tela cheia"><Expand size={16} /></button>}
          </div>
          <div ref={box} className="grid aspect-video place-items-center bg-black">
            {active ? <img ref={img} alt="Tela remota" className="max-h-full max-w-full object-contain" /> :
              session?.status === "requested" ? <div className="flex flex-col items-center gap-3 text-sm text-white/70"><Loader2 className="spin" />Aguardando “Permitir” no computador…</div> :
                session ? <div className="flex flex-col items-center gap-2 text-sm text-white/70"><MonitorX />{session.reason}</div> :
                  <Empty icon={<MonitorPlay size={22} />} title="Nenhuma sessão">Escolha um computador e solicite a visualização.</Empty>}
          </div>
        </Card>
      </div>
    </div>
  );
}

const Roadmap = ({ icon, text }: { icon: React.ReactNode; text: string }) => (
  <li className="flex items-center gap-2"><span className="text-accent-2">{icon}</span>{text}<Badge tone="violet" className="ml-auto">pendente</Badge></li>
);
