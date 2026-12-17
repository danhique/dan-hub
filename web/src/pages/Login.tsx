import { useEffect, useState } from "react";
import { KeyRound, ShieldCheck } from "lucide-react";
import { api, setToken } from "../api";
import { Button, Field, Logo, Segmented } from "../ui";

export default function Login({ onLogin }: { onLogin: () => void }) {
  const [needsSetup, setNeedsSetup] = useState<boolean | null>(null);
  const [mode, setMode] = useState<"password" | "pin">("password");
  const [form, setForm] = useState({ username: "", password: "", pin: "", setup_code: "", password2: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [house, setHouse] = useState("");
  useEffect(() => {
    api("/api/auth/status").then((s) => {
      setNeedsSetup(s.needs_setup);
      // no próprio computador do Hub (app do Windows) o código é preenchido sozinho
      if (s.needs_setup) api("/api/auth/setup-code").then((r) => r.code && setForm((f) => ({ ...f, setup_code: r.code }))).catch(() => {});
    }).catch(() => setNeedsSetup(false));
    api("/api/ui/public").then((u) => {
      setHouse(u.house_name);
      document.documentElement.style.setProperty("--accent", u.accent);
      document.documentElement.style.setProperty("--accent-2", u.accent2);
      if (!localStorage.getItem("danhub.theme") && u.default_theme === "light") document.documentElement.classList.add("light");
    }).catch(() => {});
  }, []);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (needsSetup) {
        if (form.password !== form.password2) throw new Error("As senhas não coincidem.");
        const r = await api("/api/auth/setup", { body: { setup_code: form.setup_code, username: form.username, password: form.password, pin: form.pin || null } });
        setToken(r.token);
      } else {
        const body = mode === "pin" ? { username: form.username, pin: form.pin } : { username: form.username, password: form.password };
        const r = await api("/api/auth/login", { body });
        setToken(r.token);
      }
      onLogin();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  if (needsSetup === null) return null;
  return (
    <div className="grid min-h-full place-items-center p-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center text-center">
          <Logo size={64} />
          <h1 className="mt-3 text-2xl font-bold tracking-tight">Dan <span className="brand-text">Hub</span></h1>
          <p className="text-sm text-muted">{house && house !== "Minha casa" ? house : "Central de integração da sua casa digital"}</p>
        </div>
        <form onSubmit={submit} className="card fade-in space-y-3.5 p-5">
          {needsSetup ? (
            <>
              <div className="flex items-start gap-2.5 rounded-xl bg-accent/10 p-3 text-xs text-accent">
                <ShieldCheck size={18} className="shrink-0" />
                <span>Primeira execução. Digite o <b>código de instalação</b> exibido no console do servidor e crie a conta de administrador.</span>
              </div>
              <Field label="Código de instalação"><input value={form.setup_code} onChange={set("setup_code")} placeholder="XXXX-XXXX-XXXX" autoFocus className="font-mono uppercase" /></Field>
              <Field label="Usuário"><input value={form.username} onChange={set("username")} autoComplete="username" /></Field>
              <Field label="Senha (mín. 8 caracteres)"><input type="password" value={form.password} onChange={set("password")} autoComplete="new-password" /></Field>
              <Field label="Repita a senha"><input type="password" value={form.password2} onChange={set("password2")} autoComplete="new-password" /></Field>
              <Field label="PIN (opcional, 4–8 dígitos)" hint="Usado para entrar rápido e confirmar ações sensíveis.">
                <input value={form.pin} onChange={set("pin")} inputMode="numeric" maxLength={8} className="font-mono tracking-[0.3em]" />
              </Field>
            </>
          ) : (
            <>
              <div className="flex justify-center">
                <Segmented value={mode} onChange={setMode} options={[{ value: "password", label: "Senha" }, { value: "pin", label: "PIN" }]} />
              </div>
              <Field label="Usuário"><input value={form.username} onChange={set("username")} autoComplete="username" autoFocus /></Field>
              {mode === "password" ? (
                <Field label="Senha"><input type="password" value={form.password} onChange={set("password")} autoComplete="current-password" /></Field>
              ) : (
                <Field label="PIN"><input type="password" value={form.pin} onChange={set("pin")} inputMode="numeric" maxLength={8} className="text-center font-mono text-lg tracking-[0.5em]" /></Field>
              )}
            </>
          )}
          {error && <div className="rounded-lg bg-bad/10 px-3 py-2 text-sm text-bad">{error}</div>}
          <Button type="submit" variant="primary" className="w-full" loading={busy} icon={<KeyRound size={16} />}>
            {needsSetup ? "Criar administrador" : "Entrar"}
          </Button>
        </form>
        <p className="mt-4 text-center text-xs text-muted">Acesso restrito à rede local · conexão criptografada</p>
      </div>
    </div>
  );
}
