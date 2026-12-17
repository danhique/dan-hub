# Dan Hub — Análise técnica e arquitetura

## 1. Análise da proposta

O Dan Hub junta três problemas diferentes, e cada um tem limites técnicos próprios:

1. **Descobrir** o que está na rede — possível para quase tudo, sem instalar nada.
2. **Identificar** o que cada aparelho é — possível por estimativa (serviços anunciados, portas, fabricante do MAC), nunca com certeza absoluta.
3. **Controlar** o aparelho — só é possível quando o aparelho *oferece* uma interface de controle (um agente instalado, ADB autorizado, um protocolo do fabricante). Aparelhos não aceitam comandos só porque estão no mesmo Wi‑Fi — e isso é bom, é o que protege a sua casa.

Por isso o projeto distingue, em todo lugar, **dispositivo identificado** de **dispositivo integrado**, e cada aparelho tem uma lista de **capacidades** com nível explícito:

| Nível | Significado |
|---|---|
| Disponível | Funciona agora |
| Limitado | Funciona parcialmente (ex.: ligar via Wake‑on‑LAN, presença pela rede) |
| Requer configuração | É possível, falta uma ação sua (instalar agente, ativar ADB) |
| Pendente no Dan Hub | O aparelho permite, mas o Dan Hub ainda não implementou (fase 2) |
| Indisponível | O aparelho ou a política local não permite |

## 2. Arquitetura

```
             ┌──────────────── Navegador (PC, celular, tablet) ─────────────────┐
             │  React + TypeScript (PWA)  ·  HTTPS  ·  WebSocket de tempo real   │
             └───────────────────────────────┬──────────────────────────────────┘
                                             │  LAN apenas (middleware recusa IP público)
┌────────────────────────────────── Servidor Dan Hub (Python) ─────────────────────────────────┐
│ FastAPI + Uvicorn (TLS)                                                                        │
│  ├─ API REST /api/*  ── auth (senha, PIN, papéis, sessões, bloqueio por tentativas)            │
│  ├─ WebSocket /api/ws (interface)    WebSocket /api/agent/ws (agentes)                         │
│  ├─ Descoberta: ICMP/TCP · ARP · NetBIOS · DNS reverso · SSDP/UPnP · mDNS contínuo · portas    │
│  ├─ Registro de integrações (plugins): Rede · Agente · ADB · Protocolos de mídia               │
│  ├─ Dan Share (arquivos + transferências)   Dan Screen (sessões com consentimento)             │
│  ├─ Motor de automações (gatilho → ações)   Barramento de eventos → histórico/auditoria        │
│  └─ SQLite (WAL)                                                                               │
└───────────────┬───────────────────────────────────────┬────────────────────────────────────────┘
                │ WSS saindo do agente (cert. fixado)     │ adb (TCP 5555, autorizado na TV)
      ┌─────────┴──────────┐                     ┌────────┴─────────┐
      │ Agente Dan Hub     │                     │ TV Box / Android │
      │ Windows/Linux/Mac  │                     │ (ADB sem fio)    │
      └────────────────────┘                     └──────────────────┘
```

**Decisões principais**

- **Um servidor central, acessado pelo navegador.** Celulares e tablets não precisam de app para ver o painel, enviar e baixar arquivos. O servidor pode rodar no seu PC agora e migrar depois para um Raspberry Pi ou mini PC sem mudar nada (mesmo código; há um serviço systemd pronto).
- **O agente conecta *para fora*, em direção ao Hub.** Nenhuma porta é aberta nos computadores; o firewall deles continua fechado. O agente fixa a impressão digital do certificado do Hub no pareamento (TOFU), então um impostor na rede não consegue se passar pelo Hub.
- **Integrações como plugins.** Cada integração implementa `context()` e `capabilities()`; o registro combina tudo e escolhe o melhor nível por capacidade. Uma integração nova (Samsung Tizen, LG webOS, Home Assistant, Google Cast…) é um arquivo novo em `server/danhub/integrations/`.
- **Tudo vira evento.** Descoberta, login, transferências e ações sensíveis passam pelo barramento → histórico, interface em tempo real e automações usam a mesma fonte.

## 3. Tecnologias escolhidas

| Camada | Escolha | Por quê |
|---|---|---|
| Servidor | **Python 3.10+, FastAPI, Uvicorn** | Async nativo (centenas de sondas de rede em paralelo), ótimo ecossistema de rede (zeroconf, psutil), roda igual em Windows, Linux e Raspberry Pi. |
| Tempo real | **WebSocket** | Atualizações de presença, métricas, progresso de transferências e quadros de tela sem polling. |
| Banco | **SQLite (WAL)** | Zero configuração, um arquivo, suficiente para uma casa. Toda consulta está em `db.py`/repositórios — migrar para PostgreSQL é trocar essa camada. |
| Interface | **React 18 + TypeScript + Vite + Tailwind CSS 4** | Tipagem forte, build pequeno (~95 KB gzip), servido pelo próprio Python (sem Node em produção). PWA instalável no celular. |
| Ícones | **Lucide** | Consistentes, leves, offline. |
| Segurança | **TLS autoassinado (cryptography), scrypt** | HTTPS sem depender de internet; scrypt é da biblioteca padrão. |
| Agente | **Python (websockets, psutil, mss, Pillow, pycaw)** | Mesmo idioma do servidor; psutil cobre Windows/Linux/macOS; mss captura tela rápido; pycaw controla volume no Windows. |
| Android/TV | **ADB** (fase 1, experimental); **Android TV Remote v2, Google Cast, DLNA** (fase 2) | ADB é o caminho mais amplo e já autorizado pelo próprio aparelho. |

**Não usei** PostgreSQL (desnecessário agora), Electron (navegador basta), nem serviços de nuvem (requisito: tudo local).

## 4. Como funciona a descoberta

Ciclo completo a cada 60 s (configurável) + mDNS escutando o tempo todo:

1. **Sub-redes**: detectadas pelas interfaces do servidor (ignora Docker, VPN, Hyper‑V, WSL). Redes maiores que 1024 hosts são reduzidas ao /24 do servidor.
2. **Presença**: `ping` do sistema (sem privilégios). Se o ICMP estiver bloqueado (Windows bloqueia por padrão), sondas TCP em portas comuns — uma conexão recusada (RST) também prova que existe alguém ali. Presença só por TCP é **confirmada pela tabela ARP**, porque alguns roteadores respondem RST em nome de endereços vazios.
3. **ARP** (`ip neigh` / `/proc/net/arp` / `arp -a`): IP → MAC.
4. **Fabricante**: prefixo OUI do MAC (base do Wireshark via pacote `manuf`, offline). MACs “localmente administrados” são marcados como **MAC privado** — Android 10+ e iOS 14+ usam um MAC aleatório por rede.
5. **NetBIOS** (UDP 137): nome e grupo de trabalho de PCs Windows.
6. **DNS reverso**: nomes que o roteador registra via DHCP.
7. **SSDP/UPnP**: M‑SEARCH multicast; a descrição XML de cada aparelho traz nome amigável, fabricante, modelo, tipo (MediaRenderer, DIAL, roteador). Só busca XML no IP que respondeu e em faixa privada.
8. **mDNS/Bonjour** (contínuo): Google Cast, Android TV Remote, ADB sem fio, AirPlay, impressoras, SMB, SSH, HomeKit, Spotify Connect, etc., e descobre tipos novos dinamicamente.
9. **Portas conhecidas** (só em aparelhos novos ou a cada 15 min): 22, 445, 3389, 5555 (ADB), 8008/8009 (Cast), 8001/8002 (Samsung), 3000/3001 (LG), 1925 (Philips), 6466 (Android TV), 8060 (Roku), 62078 (iPhone)…
10. **Classificação heurística** → tipo + sistema. Se você corrigir o tipo manualmente, a correção fica travada.
11. **Presença**: sem resposta por 180 s → offline; eventos `device.new`, `device.online`, `device.offline` → histórico e automações.

O servidor também se **anuncia via mDNS** (`_danhub._tcp`), então `danhub_agent pair auto` encontra o Hub sozinho.

## 5. O que depende de agente / integração

| Função | Sem nada instalado | Com agente Dan Hub (PC) | Com ADB (TV Box/Android) |
|---|---|---|---|
| Aparecer no painel, IP, MAC, fabricante, online/offline | ✅ | ✅ | ✅ |
| Nome, tipo, sistema | Estimado | Exato | Exato (getprop) |
| CPU, RAM, discos, rede, processos | — | ✅ | — |
| Temperatura | — | ✅ Linux · ⚠️ Windows¹ | — |
| Sinal Wi‑Fi | — | ✅ (do próprio PC) | — |
| Tempo ligado | “online há” | ✅ boot real | — |
| Enviar/receber arquivos | Pelo navegador do aparelho | ✅ pasta compartilhada | ✅ envio (adb push) |
| Ver tela | — | ✅ com consentimento local | Fase 2 |
| Mouse/teclado remoto | — | Fase 2 | — |
| Volume / mídia | — | ✅ | ✅ |
| Navegação (setas, OK, home) | — | — | ✅ |
| Desligar / reiniciar | Ligar via Wake‑on‑LAN² | ✅ se `allow_power = true` | Standby |
| Comandos | — | ✅ só os listados no `agent.toml` | — |
| Bateria | — | ✅ notebooks | ✅ |

¹ psutil não lê sensores no Windows; exigiria WMI como administrador ou LibreHardwareMonitor (fase 2).
² Precisa estar ativado na BIOS/placa de rede; geralmente só funciona por cabo.

## 6. Limitações reais por plataforma

### Windows
- **Ping bloqueado por padrão** no firewall — compensado pelas sondas TCP + ARP.
- Temperatura sem driver/admin: indisponível.
- A janela de consentimento e o aviso de “tela compartilhada” precisam de uma sessão de usuário ativa. O agente roda como **tarefa no login do usuário**, não como serviço do sistema — serviços do Windows (sessão 0) não conseguem capturar a tela nem mostrar janelas, e isso é proposital.
- Telas protegidas (UAC, tela de bloqueio, conteúdo com DRM) aparecem pretas na captura.
- Desligar remotamente usa `shutdown /s /t 30` — o usuário vê o aviso e pode cancelar.

### Android (celular/tablet)
- **Não existe forma de controlar um celular Android pela rede sem que ele consinta.** Os caminhos legítimos:
  - **Navegador** (já funciona): o celular abre o Dan Hub e envia/baixa arquivos.
  - **ADB sem fio** (Android 11+: Opções do desenvolvedor → Depuração por Wi‑Fi → parear com código). Dá bateria, envio de arquivos, teclas de mídia. A porta muda a cada ativação e desliga ao reiniciar o Wi‑Fi — bom para uso eventual, ruim para uso contínuo.
  - **App complementar Dan Hub (fase 2)**, em Kotlin: serviço em primeiro plano + WebSocket para o Hub; bateria e informações; compartilhar arquivos pelo menu “Compartilhar”; tela via **MediaProjection** (o Android mostra o próprio aviso de consentimento a cada sessão); notificações via **NotificationListenerService** (permissão especial que o usuário concede); controle de mídia via **MediaSession**. Controle de toque remoto exigiria **AccessibilityService**, que o Google restringe fortemente — não recomendado.
- MAC aleatório por rede dificulta reconhecer o mesmo celular depois de “esquecer” a rede. Desative “MAC aleatório” para a rede de casa se quiser identidade estável.
- Economia de bateria do Android derruba conexões em segundo plano; o app precisará de serviço em primeiro plano.

### Smart TVs e TV Boxes
- **Não há protocolo universal.** Cada fabricante tem o seu:
  - **Android TV / Google TV / TV Boxes**: ADB (implementado, experimental) ou **Android TV Remote v2** (pareamento com código na tela, TLS; fase 2 — permite controle sem modo desenvolvedor).
  - **Samsung (Tizen)**: WebSocket na porta 8001/8002 com autorização na TV.
  - **LG (webOS)**: SSAP na porta 3000/3001 com autorização na TV.
  - **Philips (JointSpace)**, **Roku (ECP, porta 8060)**, **Sony (IRCC/REST)**.
  - **Google Cast** e **DLNA/UPnP**: transmitir mídia (não controlar menus).
- **Ligar a TV pela rede** quase nunca funciona: no standby profundo a placa de rede desliga. Algumas aceitam Wake‑on‑LAN/“Ligar pela rede” nas configurações; HDMI‑CEC exige hardware no HDMI.
- ADB é poderoso (instala apps, lê arquivos). Por isso, no Dan Hub, só **administradores** conectam ADB e com **PIN**, e o aparelho sempre pede autorização na tela.

### Rede
- A intensidade do sinal de *outros* aparelhos só é conhecida pelo roteador. Exigiria integrar a API do roteador (OpenWrt/ubus, UniFi, Mikrotik, TP‑Link Omada). Previsto como integração opcional.
- Redes com **isolamento de clientes** (comum em redes de convidados e alguns roteadores de operadora) escondem os aparelhos uns dos outros — nada a fazer além de desativar o isolamento.
- mDNS e SSDP não atravessam sub-redes/VLANs sem um refletor no roteador.

## 7. Segurança (implementado)

- **Instalação protegida**: a conta de administrador só é criada com o **código de instalação** mostrado no console do servidor — ninguém no Wi‑Fi “chega primeiro”.
- **Senha** (mín. 8, scrypt com sal) e **PIN** opcional (4–8 dígitos, sequências/repetições recusadas).
- **Bloqueio por tentativas**: login (5 em 5 min → 5 min), PIN (5 em 10 min → 15 min), confirmação e pareamento.
- **Papéis**: Visualizador (só vê) · Operador (controla, arquivos, automações simples) · Administrador (pareamento, ADB, comandos, usuários, configurações).
- **Confirmação por PIN/senha** para: desligar/reiniciar, comandos, ver tela, conectar ADB, revogar agentes, gerenciar usuários e salvar automações com ações sensíveis.
- **Pareamento de agentes**: o computador mostra um código de 6 dígitos; o administrador digita esse código no Hub. Token de 256 bits guardado só como hash; revogável a qualquer momento.
- **Certificado fixado**: o agente recusa conectar se o certificado do Hub mudar.
- **Política local no agente** (`agent.toml`): o dono do computador decide pasta compartilhada, se aceita ver a tela, se aceita desligar, e quais comandos (nome → comando fixo, sem argumentos vindos da rede). O Hub **não consegue** executar nada fora disso.
- **Tela**: consentimento a cada sessão na própria tela (recusa automática em 30 s), aviso fixo com botão Parar, sem GUI = recusa. Não existe modo oculto.
- **Arquivos**: caminhos confinados (bloqueio de `../`), nomes saneados, verificação SHA‑256 ponta a ponta, links de download de uso único e 2 min, limite de tamanho, checagem de espaço livre.
- **Somente LAN**: middleware recusa IPs públicos (HTTP e WebSocket); servidor não depende de portas abertas no roteador. Para acesso remoto, use VPN.
- **Cabeçalhos**: CSP restrita, `X-Frame-Options: DENY`, `nosniff`, `no-referrer`.
- **Auditoria**: logins (inclusive falhos), pareamentos, comandos, energia, tela, ADB, arquivos, configurações — tudo no Histórico.

**Riscos conhecidos / próximos passos**: o token da sessão fica no `localStorage` (mitigado pela CSP sem scripts externos); certificado autoassinado gera aviso no navegador (alternativa: CA local com mkcert, documentada no README); sem 2FA ainda.

## 8. Estrutura de diretórios

```
dan-hub/
├── README.md                     instalação e uso
├── docs/ARQUITETURA.md           este documento
├── branding/                     logotipo, ícone, paleta
├── scripts/
│   ├── run-server-windows.ps1    servidor no Windows (+ regra de firewall só p/ rede Privada)
│   ├── run-server.sh             servidor no Linux/macOS/Raspberry Pi
│   ├── install-agent-windows.ps1 agente + pareamento + início automático no login
│   ├── danhub.service            systemd do servidor (Raspberry Pi / mini PC)
│   └── danhub-agent.service      systemd de usuário do agente Linux
├── server/
│   ├── requirements.txt
│   ├── danhub/
│   │   ├── main.py               app, TLS, middleware LAN, SPA
│   │   ├── config.py  db.py  security.py  events.py  devices.py
│   │   ├── share.py              Dan Share (armazenamento + transferências)
│   │   ├── screen.py             Dan Screen (sessões, repasse de quadros)
│   │   ├── control.py            ações de controle reutilizáveis
│   │   ├── sysmetrics.py         métricas do próprio servidor
│   │   ├── discovery/            netinfo, probe, arp, netbios, ssdp, mdns, classify, scanner
│   │   ├── integrations/         base, registro, network, agent, adb, mediarender
│   │   ├── automations/engine.py
│   │   ├── api/                  auth, devices, share, misc (tela, monitoramento, automações, histórico, config, WS)
│   │   └── static/               interface compilada (gerada por web/)
│   └── tests/                    unidade + ponta a ponta (servidor e agente reais)
├── agent/
│   ├── requirements.txt
│   └── danhub_agent/             __main__ (CLI), agent, config, system, controls, screen
└── web/                          React + TypeScript + Vite + Tailwind
    └── src/                      App, store (estado + WebSocket), api, ui, components, controls, pages/*
```

## 9. Roteiro

**Fase 1 — MVP (entregue):** servidor, interface responsiva, descoberta real, dashboard, cadastro/nomes, agente Windows/Linux, Dan Share, monitoramento, volume/mídia/energia/comandos, Dan Screen com consentimento (JPEG sobre WebSocket), automações, histórico, ADB experimental, Wake‑on‑LAN.

**Fase 2:**
1. Dan Screen em **WebRTC** (aiortc no agente; vídeo H.264/VP8; menor latência e banda) + **mouse/teclado** com segundo consentimento.
2. **App Android** (Kotlin): pareamento por QR code, arquivos pelo menu Compartilhar, bateria, MediaProjection, notificações, MediaSession.
3. **Android TV Remote v2** (controle sem modo desenvolvedor), **Google Cast** e **DLNA** (transmitir mídia do Dan Share para a TV).
4. Integrações de fabricante: Samsung Tizen, LG webOS, Roku.
5. Integração com roteador (sinal Wi‑Fi de todos, nomes DHCP).
6. Temperatura no Windows (LibreHardwareMonitor), 2FA (TOTP), backups do banco.
7. Ponte opcional com Home Assistant (MQTT).
