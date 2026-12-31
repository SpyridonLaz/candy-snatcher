; Installs Candy Snatcher like normal software (Inno Setup 6). Built by packaging/build.ps1 -Setup.
; Forge Launcher runs it silently: /SILENT /NORESTART /SP- /SUPPRESSMSGBOXES /DIR=...

#ifndef AppVersion
  #error Pass /DAppVersion=X.Y.Z
#endif
#ifndef AppNumVersion
  #define AppNumVersion AppVersion
#endif
#define AppName "Candy Snatcher"
#define AppExe "candy-snatcher.exe"

[Setup]
; Never change AppId: Windows uses it to recognise upgrades and the uninstall entry.
AppId={{B0C9A3D4-52E7-4B0F-8E1C-6D7A94F1C2E8}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=SpyridonLaz
AppPublisherURL=https://github.com/SpyridonLaz/candy-snatcher
VersionInfoVersion={#AppNumVersion}
PrivilegesRequired=admin
DefaultDirName={autopf}\candy-snatcher
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=candy-snatcher-{#AppVersion}-win-x64-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\assets\candy.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
CloseApplications=force
RestartApplications=no

[Tasks]
Name: desktopicon; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[InstallDelete]
; An upgrade must not keep parts of the older version.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\candy-snatcher\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{commonprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{commondesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open {#AppName}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[Code]
// It keeps running near the clock and may be saving a video: ask it to stop properly before its files change.
procedure StopRunning();
var
  ResultCode: Integer;
begin
  if FileExists(ExpandConstant('{app}\{#AppExe}')) then
    ExecAsOriginalUser(ExpandConstant('{app}\{#AppExe}'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopRunning();
  Result := '';
end;

function InitializeUninstall(): Boolean;
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{app}\{#AppExe}'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := True;
end;

// Start with Windows is set by the app itself. The library and the videos always stay.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Candy Snatcher');
end;
