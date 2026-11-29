; Inno Setup script for ModeSwitchSetup.exe
; Build: ISCC /DAppVersion=0.4.0 packaging\installer.iss   (after building dist\ModeSwitch.exe)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8F3C2A51-6B7D-4E0A-9C1F-2D5E7A9B3C40}
AppName=ModeSwitch
AppVersion={#AppVersion}
AppVerName=ModeSwitch {#AppVersion}
AppPublisher=ModeSwitch
; Per-user install: no administrator rights needed.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\ModeSwitch
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
OutputDir=..\dist
OutputBaseFilename=ModeSwitchSetup
SetupIconFile=ModeSwitch.ico
UninstallDisplayIcon={app}\ModeSwitch.exe
UninstallDisplayName=ModeSwitch
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; Close a running ModeSwitch before updating it.
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "autostart"; Description: "Start ModeSwitch when I sign in to Windows"
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\ModeSwitch.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\ModeSwitch"; Filename: "{app}\ModeSwitch.exe"; Comment: "Switch desktop modes with a hotkey"
Name: "{autoprograms}\ModeSwitch Settings"; Filename: "{app}\ModeSwitch.exe"; Parameters: "editor"; Comment: "Set up your modes"
Name: "{autodesktop}\ModeSwitch"; Filename: "{app}\ModeSwitch.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "ModeSwitch"; ValueData: """{app}\ModeSwitch.exe"""; Tasks: autostart

[Run]
Filename: "{app}\ModeSwitch.exe"; Description: "Start ModeSwitch now"; Flags: nowait postinstall skipifsilent
Filename: "{app}\ModeSwitch.exe"; Parameters: "editor"; Description: "Open the settings to set up my modes"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM ModeSwitch.exe"; Flags: runhidden; RunOnceId: "StopModeSwitch"
; Remove "start with Windows" even if it was turned on later from the settings.
Filename: "{sys}\reg.exe"; Parameters: "delete HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v ModeSwitch /f"; Flags: runhidden; RunOnceId: "RemoveAutostart"
