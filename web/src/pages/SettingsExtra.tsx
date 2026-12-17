import { useEffect, useState } from "react";
import QRCode from "qrcode";
import { Download, Paintbrush, RefreshCw, Smartphone, Tv } from "lucide-react";
import { api } from "../api";
import { DEFAULT_UI, applyAccent, useStore, type UiPrefs } from "../store";
import { bytes, dateTime } from "../format";
import { Badge, Button, Card, Field } from "../ui";

const PRESETS: [string, string, string][] = [
  ["Ciano", "#22d3ee", "#818cf8"], ["Verde", "#34d399", "#22d3ee"], ["Roxo", "#a78bfa", "#f472b6"],
  ["Laranja", "#fb923c", "#facc15"], ["Azul", "#60a5fa", "#a78bfa"], ["Rosa", "#f472b6", "#fb7185"],
];
const MENU = [
  ["devices", "Dispositivos"], ["share", "Dan Share"], ["screen", "Dan Screen"], ["control", "Dan Control"],
  ["monitoring", "Monitoramento"], ["automations", "Automações"], ["history", "Histórico"],
];
const SECTIONS = [
  ["stats", "Números (conectados, integrados, tráfego)"], ["shortcuts", "Atalhos (automações manuais)"],
  ["map", "Mapa da rede"], ["server", "Servidor Dan Hub"], ["activity", "Atividade recente"], ["devices", "Lista de dispositivos"],
];

/** Personalização sem programar: muda na hora em todos os aparelhos conectados. */
export function Personalize() {
  const { ui, guard, can } = useStore();
  const [p, setP] = useState<UiPrefs>(ui);
  useEffect(() => setP(ui), [ui]);
  const preview = (next: UiPrefs) => { setP(next); applyAccent(next); };
  const save = () => guard(() => api("/api/ui", { method: "PUT", body: p }), "Salvo — já aparece em todos os aparelhos");
  const toggle = (list: string[], k: string) => (list.includes(k) ? list.filter((x) => x !== k) : [...list, k]);
  if (!can("admin")) return <Card className="p-4 text-sm text-muted">Somente administradores podem personalizar.</Card>;
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <Card className="space-y-4 p-4">
        <h2 className="flex items-center gap-2 font-semibold"><Paintbrush size={17} className="text-accent" />Identidade</h2>
        <Field label="Nome da casa" hint="Aparece no menu e no topo do Dashboard."><input value={p.house_name} maxLength={40} onChange={(e) => setP({ ...p, house_name: e.target.value })} /></Field>
        <Field label="Mensagem de boas-vindas (opcional)"><input value={p.welcome} maxLength={120} onChange={(e) => setP({ ...p, welcome: e.target.value })} placeholder="Ex.: Bem-vindo à casa do Dan!" /></Field>
        <div>
          <div className="mb-2 text-xs font-medium text-muted">Cores</div>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map(([n, a, b]) => (
              <button key={n} onClick={() => preview({ ...p, accent: a, accent2: b })}
                className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-xs ${p.accent === a ? "border-accent" : "border-line"}`}>
                <span className="size-4 rounded-full" style={{ background: `linear-gradient(135deg, ${a}, ${b})` }} />{n}
              </button>
            ))}
          </div>
          <div className="mt-3 grid grid-cols-2 gap-3">
            <Field label="Cor principal"><input type="color" value={p.accent} onChange={(e) => preview({ ...p, accent: e.target.value })} className="h-10 p-1" /></Field>
            <Field label="Cor secundária"><input type="color" value={p.accent2} onChange={(e) => preview({ ...p, accent2: e.target.value })} className="h-10 p-1" /></Field>
          </div>
        </div>
        <Field label="Tema padrão para novos aparelhos">
          <select value={p.default_theme} onChange={(e) => setP({ ...p, default_theme: e.target.value as any })}>
            <option value="dark">Escuro</option><option value="light">Claro</option>
          </select>
        </Field>
      </Card>
      <Card className="space-y-4 p-4">
        <div>
          <h2 className="mb-2 font-semibold">Itens do menu</h2>
          <div className="grid grid-cols-2 gap-2">
            {MENU.map(([k, label]) => (
              <label key={k} className="flex items-center gap-2 rounded-lg bg-panel-2 px-3 py-2 text-sm">
                <input type="checkbox" checked={!p.menu_hidden.includes(k)} onChange={() => setP({ ...p, menu_hidden: toggle(p.menu_hidden, k) })} />{label}
              </label>
            ))}
          </div>
        </div>
        <div>
          <h2 className="mb-2 font-semibold">Seções do Dashboard</h2>
          <div className="grid gap-2">
            {SECTIONS.map(([k, label]) => (
              <label key={k} className="flex items-center gap-2 rounded-lg bg-panel-2 px-3 py-2 text-sm">
                <input type="checkbox" checked={p.dashboard[k] !== false} onChange={(e) => setP({ ...p, dashboard: { ...p.dashboard, [k]: e.target.checked } })} />{label}
              </label>
            ))}
          </div>
          <p className="mt-2 text-xs text-muted">Atalhos: crie em Automações com o gatilho “Atalho (executar manualmente)”.</p>
        </div>
        <div className="flex gap-2">
          <Button variant="primary" onClick={save}>Salvar para todos</Button>
          <Button variant="ghost" onClick={() => preview({ ...DEFAULT_UI, house_name: p.house_name })}>Restaurar padrão</Button>
        </div>
      </Card>
    </div>
  );
}

/** Baixar e instalar os apps (Android no celular/TV, Windows nos outros PCs). */
export function Apps({ system }: { system: any }) {
  const { deviceList, guard, askPin, can } = useStore();
  const [qr, setQr] = useState("");
  const lanBase = system?.urls?.[0] ?? location.origin;
  const apkUrl = `${lanBase}/app/DanHub.apk`;
  const app = system?.android_app;
  useEffect(() => {
    QRCode.toDataURL(apkUrl, { margin: 1, width: 240, color: { dark: "#0e1729", light: "#ffffff" } }).then(setQr).catch(() => {});
  }, [apkUrl]);
  const tvs = deviceList.filter((d) => d.adb?.state === "device");
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <Card className="space-y-3 p-4">
        <h2 className="flex items-center gap-2 font-semibold"><Smartphone size={17} className="text-accent" />App Android (celular e tablet)</h2>
        {app ? (
          <>
            <div className="flex flex-wrap items-center gap-4">
              {qr && <img src={qr} alt="QR code para baixar o app" className="size-40 rounded-xl" />}
              <div className="space-y-2 text-sm">
                <p>Aponte a câmera do celular para o código, ou abra no navegador do celular:</p>
                <p className="break-all font-mono text-xs text-accent">{apkUrl}</p>
                <Badge tone="ok">versão {app.version} · {bytes(app.size)}</Badge>
              </div>
            </div>
            <ol className="list-decimal space-y-1 pl-5 text-sm text-muted">
              <li>Baixe o arquivo (aceite o aviso de certificado do Dan Hub).</li>
              <li>Toque no arquivo baixado e permita “instalar apps desconhecidos” para o navegador.</li>
              <li>Abra o Dan Hub no celular: ele encontra o Hub sozinho e pede para você conferir a impressão digital.</li>
            </ol>
            <a href="/app/DanHub.apk" className="inline-flex"><Button icon={<Download size={15} />}>Baixar APK aqui</Button></a>
          </>
        ) : (
          <p className="text-sm text-muted">Esta instalação não inclui o APK. Ele vem no instalador gerado pelo GitHub (DanHub-Setup.exe) e também fica na página de Releases do repositório.</p>
        )}
      </Card>
      <Card className="space-y-3 p-4">
        <h2 className="flex items-center gap-2 font-semibold"><Tv size={17} className="text-accent" />TV Box</h2>
        <p className="text-sm text-muted">Instalar sem pendrive: conecte a TV Box via ADB (página do dispositivo → Conectar via ADB) e clique em instalar. O mesmo botão atualiza o app depois.</p>
        {tvs.length ? tvs.map((d) => (
          <div key={d.id} className="flex items-center justify-between rounded-xl border border-line bg-panel-2 p-3">
            <span className="text-sm font-medium">{d.name}</span>
            <Button size="sm" variant="primary" disabled={!can("admin") || !app} onClick={async () => {
              const confirm = await askPin(`Instalar o app em ${d.name}?`, "Leva cerca de 1 minuto. O app abre sozinho na TV ao terminar.");
              if (confirm) await guard(() => api(`/api/devices/${d.id}/adb/install-app`, { body: { confirm } }), `App instalado em ${d.name}`);
            }}>Instalar / atualizar</Button>
          </div>
        )) : <p className="rounded-xl bg-panel-2 p-3 text-sm text-muted">Nenhuma TV conectada via ADB agora. Outras opções: abrir o endereço do APK num navegador da TV (ex.: app “Downloader”) ou copiar o APK por pendrive.</p>}
        <p className="text-xs text-muted">Na TV, o app aparece na lista de apps (ícone Dan Hub). Use “Permitir que o Dan Hub controle este aparelho” e digite o código em Configurações → Agentes.</p>
      </Card>
      <Card className="space-y-2 p-4 xl:col-span-2">
        <h2 className="font-semibold">Outros computadores da casa</h2>
        <p className="text-sm text-muted">Use o mesmo instalador <b>DanHub-Setup.exe</b> e escolha “Apenas ser controlado”. O PC encontra o Hub na rede e mostra um código para você autorizar aqui.</p>
      </Card>
    </div>
  );
}

export function Updates() {
  const { update, guard, can } = useStore();
  const [st, setSt] = useState<any>(update);
  useEffect(() => { if (update) setSt(update); }, [update]);
  useEffect(() => { api("/api/update").then(setSt).catch(() => {}); }, []);
  if (!st) return null;
  return (
    <Card className="max-w-2xl space-y-3 p-4">
      <h2 className="flex items-center gap-2 font-semibold"><RefreshCw size={17} className="text-accent" />Atualizações</h2>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-muted">Versão instalada:</span><Badge tone="accent">{st.current}</Badge>
        {st.latest && <><span className="text-muted">Mais recente:</span><Badge tone={st.update_available ? "warn" : "ok"}>{st.latest.version}</Badge></>}
      </div>
      {!st.supported ? (
        <p className="text-sm text-muted">A atualização automática funciona no app instalado do Windows (DanHub-Setup.exe). Esta execução é de desenvolvimento.</p>
      ) : (
        <>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={st.auto} disabled={!can("admin")}
              onChange={async (e) => { const r = await guard(() => api("/api/update/auto", { method: "PUT", body: { auto: e.target.checked } })); if (r) setSt(r); }} />
            Atualizar automaticamente (verifica a cada 6 horas)
          </label>
          <p className="text-xs text-muted">Última verificação: {dateTime(st.last_check)} {st.state !== "idle" && `· ${({ checking: "verificando", downloading: "baixando", installing: "instalando — o Dan Hub reinicia em instantes" } as any)[st.state]}`}</p>
          {st.error && <p className="rounded-lg bg-bad/10 p-2 text-xs text-bad">{st.error}</p>}
          <div className="flex flex-wrap gap-2">
            <Button disabled={!can("admin")} onClick={async () => { const r = await guard(() => api("/api/update/check", { method: "POST" })); if (r) setSt(r); }}>Verificar agora</Button>
            {st.update_available && <Button variant="primary" disabled={!can("admin")} onClick={async () => { const r = await guard(() => api("/api/update/apply", { method: "POST" }), "Atualizando…"); if (r) setSt(r); }}>Atualizar para {st.latest.version}</Button>}
          </div>
          {st.latest?.notes && <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-lg bg-panel-2 p-3 text-xs text-muted">{st.latest.notes}</pre>}
        </>
      )}
      <p className="text-xs text-muted">Celulares e TVs com o app Dan Hub recebem a versão nova a partir deste Hub e pedem para instalar.</p>
    </Card>
  );
}
