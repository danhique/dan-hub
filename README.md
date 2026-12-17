<p align="center"><img src="branding/dan-hub-logo.svg" width="320" alt="Dan Hub"></p>

# Dan Hub

Central de integração e controle da rede doméstica: descobre os aparelhos da sua rede, mostra o que cada um é e o que dá para fazer com ele, e oferece arquivos (**Dan Share**), visualização de tela (**Dan Screen**), controle remoto (**Dan Control**), monitoramento, automações e histórico — tudo local, sem nuvem.

> A análise técnica completa (arquitetura, decisões, descoberta, limitações de Windows/Android/TVs, segurança e roteiro) está em **[docs/ARQUITETURA.md](docs/ARQUITETURA.md)**.

## O que já funciona (MVP)

| Módulo | Situação |
|---|---|
| Servidor local HTTPS + interface web responsiva (PC, tablet, celular), tema escuro/claro | ✅ |
| Descoberta real: ICMP, TCP, ARP, NetBIOS, DNS reverso, SSDP/UPnP, mDNS contínuo, portas | ✅ |
| Dashboard: conectados/desconectados, mapa da rede, IP, MAC, fabricante, tipo, sistema, tempo online | ✅ |
| Cadastro manual, nomes personalizados, correção de tipo, anotações | ✅ |
| Capacidades por aparelho (Disponível / Limitado / Requer configuração / Pendente / Indisponível) | ✅ |
| Agente Windows/Linux/macOS: CPU, RAM, discos, rede, processos, temperatura (Linux), Wi‑Fi, bateria | ✅ |
| Volume, teclas de mídia, desligar/reiniciar (opt‑in), comandos autorizados | ✅ |
| Dan Share: pasta do Hub, upload/download pelo navegador, envio Hub ⇄ computador, progresso, cancelamento, histórico | ✅ |
| Dan Screen: ver a tela do computador com consentimento local e aviso fixo | ✅ (JPEG/WebSocket; WebRTC na fase 2) |
| Automações (gatilhos de rede, arquivos, agenda, atalhos) | ✅ |
| Segurança: senha + PIN, papéis, pareamento com código, certificado fixado, confirmação de ações sensíveis, auditoria, somente LAN | ✅ |
| TV Box / Android via ADB (navegação, volume, mídia, envio de arquivos, bateria) | ⚠️ experimental |
| Wake‑on‑LAN | ✅ |
| Mouse/teclado remoto, app Android, Android TV Remote v2, Google Cast/DLNA, Samsung/LG | ⏳ fase 2 |

## Instalação rápida (recomendado)

Baixe na página **Releases** do repositório no GitHub:

| Arquivo | Onde usar |
|---|---|
| **DanHub-Setup.exe** | Windows. Escolha “Central da casa” no PC principal ou “Apenas ser controlado” nos outros PCs. Fica na bandeja, inicia com o Windows e se atualiza sozinho. |
| **DanHub.apk** | Celular, tablet e TV Box Android. Também pode ser baixado pelo próprio Dan Hub (Configurações → Apps, com QR code) ou instalado na TV via ADB com um clique. |

Cada envio de código para o ramo `main` gera automaticamente uma nova versão (GitHub Actions: testes → APK → instalador → Release). O app do Windows verifica a cada 6 horas e se atualiza; celulares e TVs recebem a nova versão a partir do Hub.

Personalização sem programar: *Configurações → Personalizar* (nome da casa, cores, itens do menu, seções do dashboard). A mudança aparece na hora em todos os aparelhos conectados.

## Instalação a partir do código

### Requisitos
- **Servidor:** Python 3.10+ (Windows, Linux, macOS ou Raspberry Pi). Node.js 18+ só se for recompilar a interface (o pacote já vem com ela compilada em `server/danhub/static`).
- **Agente:** Python 3.10+ no computador a ser integrado. No Windows, instale o Python do python.org (inclui o Tkinter usado na janela de consentimento).

### 1. Servidor

**Windows** (PowerShell na pasta do projeto):
```powershell
powershell -ExecutionPolicy Bypass -File scripts\run-server-windows.ps1
```
Rode uma vez como Administrador para criar a regra de firewall (porta 8443, só rede **Privada** e sub-rede local). Confira se o Windows classificou o seu Wi‑Fi como rede *Privada*.

**Linux / macOS / Raspberry Pi:**
```bash
bash scripts/run-server.sh
```

Na primeira execução o console mostra:
```
  Dan Hub 0.1.0
  → https://192.168.0.10:8443
  Impressão digital do certificado (SHA-256): AC:18:05:...
  PRIMEIRA EXECUÇÃO — código de instalação do Dan Hub:  4CF3-71F9-5E28
```

Abra o endereço em qualquer aparelho da rede, aceite o aviso de certificado (é autoassinado; a impressão digital está em *Configurações → Segurança*), digite o **código de instalação** e crie o administrador (senha + PIN).

> **Sem aviso de certificado (opcional):** instale o [mkcert](https://github.com/FiloSottile/mkcert), rode `mkcert -install` e `mkcert 192.168.0.10 nome-do-pc`, e substitua `data/tls-cert.pem` e `data/tls-key.pem`. Depois pareie os agentes novamente (a impressão digital muda).

### 2. Agente nos computadores

Em *Configurações → Agentes* o Dan Hub mostra os comandos prontos com o endereço e a impressão digital. Resumo:

**Windows — com início automático no login:**
```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-agent-windows.ps1 -Hub https://192.168.0.10:8443
```

**Manual (qualquer sistema):**
```bash
cd agent
python -m pip install -r requirements.txt
python -m danhub_agent pair https://192.168.0.10:8443   # ou:  pair auto  (encontra o Hub via mDNS)
python -m danhub_agent run
```

O agente mostra a impressão digital do Hub (compare com a do servidor) e um **código de 6 dígitos**. Em *Configurações → Agentes*, digite o código e clique **Autorizar**.

**O que o agente pode fazer é decidido no próprio computador**, em `agent.toml` (`%APPDATA%\DanHub\` no Windows, `~/.config/danhub/` no Linux):

```toml
shared_folder = "~/DanHub"     # única pasta que o Hub enxerga
allow_screen = true            # cada sessão ainda pede “Permitir” na tela
allow_power = false            # desligar/reiniciar remotamente
allow_file_receive = true
allow_file_send = true

[commands]                     # o Hub só executa estes, pelo nome
bloquear_tela = { cmd = ["rundll32.exe", "user32.dll,LockWorkStation"], description = "Bloquear a tela" }
```
`python -m danhub_agent status` mostra a política e o que é suportado no computador.

### 3. TVs e TV Boxes Android (experimental)
1. Instale o [Android Platform Tools](https://developer.android.com/tools/releases/platform-tools) no **servidor** e deixe `adb` no PATH.
2. Na TV: *Configurações → Sobre → clique 7× em “Build”* → *Opções do desenvolvedor → Depuração USB/ADB pela rede*.
3. No Dan Hub, abra a TV → **Conectar via ADB** → aceite o pedido que aparece **na TV**.

### 4. Celulares
Abra o endereço do Hub no navegador do celular (dica: *Adicionar à tela inicial* — é um PWA). Envie fotos e documentos em **Dan Share** e baixe o que estiver no Hub. O app Android complementar está no roteiro da fase 2.

### Servidor dedicado (Raspberry Pi / mini PC)
Veja `scripts/danhub.service` (systemd, usuário sem privilégios, sistema de arquivos protegido).

## Desenvolvimento

```bash
# servidor
cd server && pip install -r requirements.txt && python -m danhub --port 8443
# interface com recarga automática (proxy para o servidor acima)
cd web && npm install && npm run dev
# compilar a interface para server/danhub/static
cd web && npm run build
```
Documentação interativa da API: `https://IP:8443/api/docs` (exige token para as rotas protegidas).

## Testes

```bash
cd server && pip install pytest httpx websockets && python -m pytest -v tests
```
Os testes de ponta a ponta sobem o **servidor real** e o **agente real** e verificam, por HTTPS/WSS: código de instalação, login/PIN, papéis, pareamento (código errado, certificado errado, token falso), métricas, processos, comandos autorizados/não autorizados, política de energia, transferência de 3 MB nos dois sentidos com SHA‑256, bloqueio de `../`, links de uso único, automação que encaminha uploads, captura de tela real (Xvfb no Linux) e auditoria. A janela de consentimento, que exige um humano, é substituída por aprovação automática **apenas** no executor de testes.

Resultado nesta versão: **18 testes passando**.

## Configuração do servidor
`server/data/config.json` (ou variáveis `DANHUB_*`, ou *Configurações → Rede*): intervalo de varredura, tempo para offline, sub-redes, duração da sessão, limite de upload, `allow_external` (desligado; para acesso de fora, use VPN como WireGuard/Tailscale em vez de abrir portas).

## Licença
Uso pessoal. Ajuste conforme desejar.
