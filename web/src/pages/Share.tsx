import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ArrowDownToLine, ChevronRight, Play, File, FileArchive, FileAudio, FileImage, FileText, FileVideo, Folder, FolderPlus,
  FolderSync, HardDrive, Home, Package, Pencil, Send, Trash2, Upload, X, ArrowRightLeft, CheckCircle2, XCircle, Ban, Loader2,
} from "lucide-react";
import { api, uploadFile, type Transfer } from "../api";
import { useStore } from "../store";
import { bytes, dateTime } from "../format";
import { Badge, Button, Card, Empty, Field, Modal, PageHeader, Segmented } from "../ui";

interface Item { name: string; path: string; is_dir: boolean; size: number | null; modified: number; kind?: string }
const KIND_ICON: Record<string, any> = { folder: Folder, image: FileImage, video: FileVideo, audio: FileAudio, document: FileText, archive: FileArchive, apk: Package, file: File };

export default function Share() {
  const [params] = useSearchParams();
  const [side, setSide] = useState<"hub" | "device">(params.get("device") ? "device" : "hub");
  return (
    <div className="fade-in">
      <PageHeader title="Dan Share" icon={<FolderSync size={20} />} subtitle="Arquivos entre seus aparelhos, direto pela rede local — sem nuvem." />
      <div className="mb-4"><Segmented value={side} onChange={setSide} options={[{ value: "hub", label: "Pasta do Hub" }, { value: "device", label: "Pasta de um computador" }]} /></div>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        {side === "hub" ? <HubBrowser /> : <DeviceBrowser initial={params.get("device")} />}
        <Transfers />
      </div>
    </div>
  );
}

function Breadcrumb({ path, onNav, root }: { path: string; onNav: (p: string) => void; root: string }) {
  const parts = path ? path.split("/") : [];
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-1 text-sm">
      <button onClick={() => onNav("")} className="flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-panel-3"><Home size={14} />{root}</button>
      {parts.map((p, i) => (
        <span key={i} className="flex items-center gap-1"><ChevronRight size={14} className="text-muted" />
          <button onClick={() => onNav(parts.slice(0, i + 1).join("/"))} className="rounded px-1.5 py-0.5 hover:bg-panel-3">{p}</button></span>
      ))}
    </div>
  );
}

function FileRow({ it, checked, onCheck, onOpen, actions }: { it: Item; checked: boolean; onCheck: () => void; onOpen: () => void; actions?: React.ReactNode }) {
  const Icon = KIND_ICON[it.is_dir ? "folder" : it.kind ?? "file"] ?? File;
  return (
    <div className={`group flex items-center gap-3 border-b border-line/60 px-3 py-2 last:border-0 ${checked ? "bg-accent/5" : "hover:bg-panel-2"}`}>
      <input type="checkbox" checked={checked} onChange={onCheck} aria-label={`Selecionar ${it.name}`} />
      <button onClick={onOpen} className="flex min-w-0 flex-1 items-center gap-3 text-left">
        <Icon size={20} className={it.is_dir ? "text-accent" : "text-muted"} strokeWidth={1.7} />
        <span className="truncate text-sm">{it.name}</span>
      </button>
      <span className="hidden w-24 text-right font-mono text-xs text-muted sm:block">{it.is_dir ? "" : bytes(it.size)}</span>
      <span className="hidden w-32 text-right text-xs text-muted md:block">{dateTime(it.modified)}</span>
      <div className="flex w-16 justify-end opacity-100 sm:opacity-0 sm:group-hover:opacity-100">{actions}</div>
    </div>
  );
}

function HubBrowser() {
  const { guard, can, deviceList, transfers } = useStore();
  const [path, setPath] = useState("");
  const [data, setData] = useState<{ items: Item[]; disk: { total: number; free: number } } | null>(null);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [uploads, setUploads] = useState<{ id: string; name: string; size: number; loaded: number; abort: () => void; error?: string }[]>([]);
  const [modal, setModal] = useState<null | "folder" | "send" | { rename: Item }>(null);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const load = useCallback(() => api(`/api/share/list?path=${encodeURIComponent(path)}`).then((d) => { setData(d); setSel(new Set()); }).catch(() => setPath("")), [path]);
  useEffect(() => { load(); }, [load]);
  // atualiza quando algo termina de chegar ao Hub
  const doneCount = useMemo(() => Object.values(transfers).filter((t) => t.status === "done" && (t.direction === "pull" || t.direction === "upload")).length, [transfers]);
  useEffect(() => { load(); }, [doneCount]); // eslint-disable-line

  const startUploads = (files: FileList | File[]) => {
    for (const file of Array.from(files)) {
      const id = Math.random().toString(36).slice(2);
      const up = uploadFile(file, path, (loaded) => setUploads((u) => u.map((x) => (x.id === id ? { ...x, loaded } : x))));
      setUploads((u) => [...u, { id, name: file.name, size: file.size, loaded: 0, abort: up.abort }]);
      up.promise.then(() => { setUploads((u) => u.filter((x) => x.id !== id)); load(); })
        .catch((e) => setUploads((u) => u.map((x) => (x.id === id ? { ...x, error: e.message } : x))));
    }
  };
  const toggle = (p: string) => setSel((s) => { const n = new Set(s); n.has(p) ? n.delete(p) : n.add(p); return n; });
  const download = async (p: string) => {
    const r = await guard(() => api("/api/share/download-token", { body: { paths: [p] } }));
    if (r) { const a = document.createElement("a"); a.href = r.url; a.download = ""; document.body.appendChild(a); a.click(); a.remove(); }
  };
  const del = async () => {
    if (!confirm(`Excluir ${sel.size} item(ns) do Hub?`)) return;
    await guard(() => api("/api/share/delete", { body: { paths: [...sel] } }), "Excluído");
    load();
  };
  const selectedFiles = data?.items.filter((i) => sel.has(i.path) && !i.is_dir) ?? [];
  const targets = deviceList.filter((d) => ["available", "limited"].includes(d.capabilities.files?.status ?? "") && d.online && (!d.is_hub || d.agent?.connected));

  return (
    <Card className={`flex min-h-[420px] flex-col ${drag ? "border-accent" : ""}`}
      onClick={undefined}>
      <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); if (can("operator")) startUploads(e.dataTransfer.files); }} className="flex flex-1 flex-col">
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <Breadcrumb path={path} onNav={setPath} root="Hub" />
          <div className="ml-auto flex flex-wrap gap-2">
            {can("operator") && <>
              <input ref={input} type="file" multiple hidden onChange={(e) => { e.target.files && startUploads(e.target.files); e.target.value = ""; }} />
              <Button size="sm" variant="primary" icon={<Upload size={15} />} onClick={() => input.current?.click()}>Enviar</Button>
              <Button size="sm" icon={<FolderPlus size={15} />} onClick={() => setModal("folder")}>Pasta</Button>
            </>}
          </div>
        </div>
        {sel.size > 0 && (
          <div className="flex flex-wrap items-center gap-2 border-b border-line bg-accent/5 px-3 py-2 text-sm">
            <span className="font-medium">{sel.size} selecionado(s)</span>
            <div className="ml-auto flex gap-2">
              {selectedFiles.length > 0 && can("operator") && <Button size="sm" icon={<Send size={15} />} onClick={() => setModal("send")}>Enviar para…</Button>}
              {selectedFiles.length === 1 && <Button size="sm" icon={<ArrowDownToLine size={15} />} onClick={() => download(selectedFiles[0].path)}>Baixar</Button>}
              {can("operator") && <Button size="sm" variant="danger" icon={<Trash2 size={15} />} onClick={del}>Excluir</Button>}
            </div>
          </div>
        )}
        {uploads.map((u) => (
          <div key={u.id} className="flex items-center gap-3 border-b border-line px-3 py-2 text-sm">
            <Upload size={16} className="text-accent" />
            <div className="min-w-0 flex-1">
              <div className="flex justify-between gap-2"><span className="truncate">{u.name}</span><span className="font-mono text-xs text-muted">{u.error ?? `${Math.round((u.loaded / Math.max(u.size, 1)) * 100)}%`}</span></div>
              <div className="mt-1 h-1 rounded-full bg-panel-3"><div className={`h-full rounded-full ${u.error ? "bg-bad" : "bg-accent"}`} style={{ width: `${(u.loaded / Math.max(u.size, 1)) * 100}%` }} /></div>
            </div>
            <button onClick={() => { u.abort(); setUploads((x) => x.filter((y) => y.id !== u.id)); }} className="text-muted hover:text-bad" title="Cancelar"><X size={16} /></button>
          </div>
        ))}
        <div className="flex-1">
          {data?.items.length ? data.items.map((it) => (
            <FileRow key={it.path} it={it} checked={sel.has(it.path)} onCheck={() => toggle(it.path)}
              onOpen={() => (it.is_dir ? setPath(it.path) : download(it.path))}
              actions={can("operator") && <button onClick={() => setModal({ rename: it })} className="rounded p-1 text-muted hover:text-accent" title="Renomear"><Pencil size={14} /></button>} />
          )) : <Empty icon={<Upload size={22} />} title="Pasta vazia">Arraste arquivos para cá ou use “Enviar”. No celular, abra o Dan Hub no navegador e envie fotos e documentos.</Empty>}
        </div>
        {data && <div className="flex items-center gap-2 border-t border-line px-3 py-2 text-xs text-muted"><HardDrive size={13} />{bytes(data.disk.free)} livres de {bytes(data.disk.total)}</div>}
      </div>
      <NameModal open={modal === "folder"} title="Nova pasta" initial="" onClose={() => setModal(null)}
        onSave={async (name) => { if (await guard(() => api("/api/share/folder", { body: { path, name } }))) { setModal(null); load(); } }} />
      {modal && typeof modal === "object" && (
        <NameModal open title="Renomear" initial={modal.rename.name} onClose={() => setModal(null)}
          onSave={async (name) => { if (await guard(() => api("/api/share/rename", { body: { path: modal.rename.path, name } }))) { setModal(null); load(); } }} />
      )}
      <Modal open={modal === "send"} onClose={() => setModal(null)} title={`Enviar ${selectedFiles.length} arquivo(s) para…`}>
        {targets.length ? <div className="space-y-2">{targets.map((d) => (
          <button key={d.id} onClick={async () => {
            if (await guard(() => api("/api/share/send", { body: { paths: selectedFiles.map((f) => f.path), device_id: d.id } }), `Enviando para ${d.name}`)) { setModal(null); setSel(new Set()); }
          }} className="flex w-full items-center gap-3 rounded-xl border border-line bg-panel-2 p-3 text-left hover:border-accent/50">
            <Send size={16} className="text-accent" /><div className="flex-1"><div className="text-sm font-medium">{d.name}</div><div className="text-xs text-muted">{d.capabilities.files?.note}</div></div>
          </button>))}
          {targets.filter((d) => d.capabilities.cast?.status === "available" && d.agent?.connected).map((d) => (
            <button key={d.id + "-open"} onClick={async () => {
              if (await guard(() => api("/api/share/send", { body: { paths: selectedFiles.map((f) => f.path), device_id: d.id, open: true } }), `Enviando e abrindo em ${d.name}`)) { setModal(null); setSel(new Set()); }
            }} className="flex w-full items-center gap-3 rounded-xl border border-accent/40 bg-accent/5 p-3 text-left hover:border-accent">
              <Play size={16} className="text-accent" /><div className="flex-1"><div className="text-sm font-medium">Enviar e abrir em {d.name}</div><div className="text-xs text-muted">Vídeo, foto ou música aparece na tela do aparelho</div></div>
            </button>))}
          </div>
          : <p className="text-sm text-muted">Nenhum dispositivo online com transferência de arquivos ativa. Instale o agente nos computadores ou conecte TVs/Android via ADB. Celulares podem baixar pelo navegador.</p>}
      </Modal>
    </Card>
  );
}

function DeviceBrowser({ initial }: { initial: string | null }) {
  const { deviceList, guard, can } = useStore();
  const agents = deviceList.filter((d) => d.agent?.connected);
  const [dev, setDev] = useState(initial && agents.some((a) => a.id === initial) ? initial : agents[0]?.id ?? "");
  const [path, setPath] = useState("");
  const [data, setData] = useState<{ items: Item[]; root: string } | null>(null);
  const [err, setErr] = useState("");
  const [sel, setSel] = useState<Set<string>>(new Set());
  useEffect(() => { if (!dev && agents[0]) setDev(agents[0].id); }, [agents.length]); // eslint-disable-line
  useEffect(() => {
    if (!dev) return;
    setErr("");
    api(`/api/share/device/${dev}/list?path=${encodeURIComponent(path)}`).then((d) => { setData(d); setSel(new Set()); }).catch((e) => { setErr(e.message); setData(null); });
  }, [dev, path]);
  if (!agents.length) return <Card><Empty icon={<FolderSync size={22} />} title="Nenhum computador com agente conectado">Instale e pareie o agente Dan Hub para navegar na pasta compartilhada de um computador.</Empty></Card>;
  const files = data?.items.filter((i) => sel.has(i.path) && !i.is_dir) ?? [];
  return (
    <Card className="flex min-h-[420px] flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
        <select value={dev} onChange={(e) => { setDev(e.target.value); setPath(""); }} className="w-auto">
          {agents.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
        <Breadcrumb path={path} onNav={setPath} root="Compartilhada" />
        {files.length > 0 && can("operator") && (
          <Button size="sm" variant="primary" className="ml-auto" icon={<ArrowRightLeft size={15} />}
            onClick={async () => { if (await guard(() => api(`/api/share/device/${dev}/fetch`, { body: { paths: files.map((f) => f.path) } }), "Trazendo para o Hub (Recebidos)")) setSel(new Set()); }}>
            Trazer {files.length} para o Hub
          </Button>
        )}
      </div>
      {data && <div className="border-b border-line px-3 py-1.5 font-mono text-[11px] text-muted">{data.root}{path && `/${path}`}</div>}
      <div className="flex-1">
        {err ? <Empty icon={<XCircle size={22} />} title="Não foi possível listar">{err}</Empty> :
          data?.items.length ? data.items.map((it) => (
            <FileRow key={it.path} it={{ ...it, kind: kindOf(it.name) }} checked={sel.has(it.path)}
              onCheck={() => setSel((s) => { const n = new Set(s); n.has(it.path) ? n.delete(it.path) : n.add(it.path); return n; })}
              onOpen={() => it.is_dir && setPath(it.path)} />
          )) : <Empty icon={<Folder size={22} />} title="Pasta vazia">Coloque arquivos na pasta compartilhada do computador (definida no agent.toml).</Empty>}
      </div>
    </Card>
  );
}

function kindOf(name: string) {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  if (["jpg", "jpeg", "png", "gif", "webp", "heic"].includes(ext)) return "image";
  if (["mp4", "mkv", "avi", "mov", "webm"].includes(ext)) return "video";
  if (["mp3", "wav", "flac", "ogg", "m4a"].includes(ext)) return "audio";
  if (["pdf", "doc", "docx", "txt", "xlsx", "pptx", "md"].includes(ext)) return "document";
  return "file";
}

function Transfers() {
  const { transfers, guard, can } = useStore();
  const list = Object.values(transfers).sort((a, b) => b.created_at - a.created_at);
  const active = list.filter((t) => t.status === "running");
  const done = list.filter((t) => t.status !== "running").slice(0, 40);
  return (
    <Card className="flex max-h-[720px] flex-col">
      <div className="flex items-center justify-between border-b border-line p-3">
        <h2 className="font-semibold">Transferências</h2>
        {active.length > 0 && <Badge tone="accent">{active.length} em andamento</Badge>}
      </div>
      <div className="flex-1 overflow-y-auto">
        {active.map((t) => <TransferRow key={t.id} t={t} onCancel={can("operator") ? () => guard(() => api(`/api/share/transfers/${t.id}/cancel`, { method: "POST" })) : undefined} />)}
        {done.map((t) => <TransferRow key={t.id} t={t} />)}
        {!list.length && <Empty icon={<ArrowRightLeft size={22} />} title="Nenhuma transferência ainda" />}
      </div>
    </Card>
  );
}

function TransferRow({ t, onCancel }: { t: Transfer; onCancel?: () => void }) {
  const pctv = t.size ? Math.min(100, (t.transferred / t.size) * 100) : t.status === "done" ? 100 : 0;
  const icon = { running: <Loader2 size={15} className="spin text-accent" />, done: <CheckCircle2 size={15} className="text-ok" />, failed: <XCircle size={15} className="text-bad" />, cancelled: <Ban size={15} className="text-muted" /> }[t.status];
  const dir = { upload: "Navegador → Hub", push: "Hub → computador", pull: "Computador → Hub", adb: "Hub → Android (ADB)" }[t.direction];
  return (
    <div className="border-b border-line/60 px-3 py-2.5 last:border-0">
      <div className="flex items-center gap-2">
        {icon}<span className="min-w-0 flex-1 truncate text-sm">{t.filename}</span>
        {onCancel && <button onClick={onCancel} className="text-muted hover:text-bad" title="Cancelar"><X size={15} /></button>}
      </div>
      <div className="mt-0.5 flex justify-between gap-2 text-[11px] text-muted">
        <span className="truncate">{dir} · {t.target}</span>
        <span className="shrink-0 font-mono">{t.status === "running" ? `${bytes(t.transferred)} / ${bytes(t.size)}` : bytes(t.size || t.transferred)}</span>
      </div>
      {t.status === "running" && <div className="mt-1.5 h-1 rounded-full bg-panel-3"><div className="h-full rounded-full bg-accent transition-all" style={{ width: `${pctv}%` }} /></div>}
      {t.error && <div className="mt-0.5 text-[11px] text-bad">{t.error}</div>}
    </div>
  );
}

function NameModal({ open, title, initial, onClose, onSave }: { open: boolean; title: string; initial: string; onClose: () => void; onSave: (n: string) => void }) {
  const [v, setV] = useState(initial);
  useEffect(() => setV(initial), [initial, open]);
  return (
    <Modal open={open} onClose={onClose} title={title} footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={() => v && onSave(v)}>Salvar</Button></>}>
      <Field label="Nome"><input autoFocus value={v} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => e.key === "Enter" && v && onSave(v)} /></Field>
    </Modal>
  );
}
