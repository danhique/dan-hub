; Instalador do Dan Hub (Inno Setup 6). Compilado pelo GitHub Actions:
;   iscc /DAppVersion=0.2.15 desktop\installer.iss
#ifndef AppVersion
  #define AppVersion "0.2.0"
#endif

[Setup]
AppId={{6F3C2A51-9D7E-4B8A-A1C4-DA2B0B5E7C11}
AppName=Dan Hub
AppVersion={#AppVersion}
AppVerName=Dan Hub {#AppVersion}
AppPublisher=Dan Hub
DefaultDirName={autopf}\Dan Hub
DefaultGroupName=Dan Hub
DisableProgramGroupPage=yes
OutputDir=..\release
OutputBaseFilename=DanHub-Setup
SetupIconFile=assets\danhub.ico
UninstallDisplayIcon={app}\DanHub.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
CloseApplications=force
RestartApplications=no

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "autostart"; Description: "Iniciar o Dan Hub junto com o Windows (recomendado)"
Name: "privatenet"; Description: "Marcar a rede atual (Wi-Fi/cabo de casa) como Privada — necessário para acessar pelo celular e pela TV"
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho"

[Files]
Source: "dist\DanHub\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\release\apps\*"; DestDir: "{app}\apps"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{group}\Dan Hub"; Filename: "{app}\DanHub.exe"
Name: "{group}\Desinstalar Dan Hub"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Dan Hub"; Filename: "{app}\DanHub.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "DanHub"; ValueData: """{app}\DanHub.exe"" --tray"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
; Firewall: libera o Dan Hub somente em redes Privadas e somente para a sub-rede local
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Dan Hub"""; Flags: runhidden; StatusMsg: "Configurando o firewall..."
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Dan Hub"" dir=in action=allow program=""{app}\DanHub.exe"" enable=yes profile=private remoteip=localsubnet"; Flags: runhidden
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""Get-NetConnectionProfile | Where-Object {{ $_.NetworkCategory -eq 'Public' } | Set-NetConnectionProfile -NetworkCategory Private"""; Flags: runhidden; Tasks: privatenet
; Abrir ao final (instalação normal) / reabrir na bandeja (atualização silenciosa)
Filename: "{app}\DanHub.exe"; Description: "Abrir o Dan Hub agora"; Flags: nowait postinstall skipifsilent runasoriginaluser
Filename: "{app}\DanHub.exe"; Parameters: "--tray"; Flags: nowait runasoriginaluser; Check: WizardSilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM DanHub.exe /F"; Flags: runhidden; RunOnceId: "KillDanHub"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Dan Hub"""; Flags: runhidden; RunOnceId: "DelFirewall"

[Code]
var
  ModePage: TInputOptionWizardPage;

function ModeFile: String;
begin
  Result := ExpandConstant('{app}\mode.txt');
end;

procedure InitializeWizard;
begin
  ModePage := CreateInputOptionPage(wpSelectTasks,
    'Como este computador será usado?', 'Escolha o papel deste PC na sua casa.',
    'Instale a CENTRAL em apenas um computador (o que fica mais tempo ligado). Nos outros PCs da casa, escolha a segunda opção.',
    True, False);
  ModePage.Add('Central da casa — este PC roda o Dan Hub (servidor) e também pode ser controlado');
  ModePage.Add('Apenas ser controlado — conectar este PC a um Dan Hub que já existe na rede');
  ModePage.SelectedValueIndex := 0;
  if GetPreviousData('Mode', 'hub') = 'agent' then
    ModePage.SelectedValueIndex := 1;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  if ModePage.SelectedValueIndex = 1 then
    SetPreviousData(PreviousDataKey, 'Mode', 'agent')
  else
    SetPreviousData(PreviousDataKey, 'Mode', 'hub');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  M: String;
begin
  if CurStep = ssPostInstall then
  begin
    if WizardSilent and FileExists(ModeFile) then
      exit; { atualização automática: mantém o papel escolhido antes }
    if ModePage.SelectedValueIndex = 1 then M := 'agent' else M := 'hub';
    SaveStringToFile(ModeFile, M, False);
  end;
end;
