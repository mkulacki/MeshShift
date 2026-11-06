; Inno Setup script: dist\MeshShift-<version>-setup.exe from the folder build.
; Built by packaging\build.py --installer, which passes AppVersion, SourceDir and
; OutputDir. Per-user install (no admin prompt); a newer installer upgrades in
; place (same AppId). The in-app updater runs it with /SILENT /SUPPRESSMSGBOXES.

#ifndef AppVersion
  #error Pass /DAppVersion=x.y.z (packaging\build.py --installer does)
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\MeshShift"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

[Setup]
; Never change the AppId: it is how an update finds the installed copy.
AppId={{11BDDA62-CA01-4A62-9817-85259EF70426}
AppName=MeshShift
AppVersion={#AppVersion}
AppVerName=MeshShift {#AppVersion}
AppPublisher=mkulacki
AppPublisherURL=https://github.com/mkulacki/MeshShift
AppSupportURL=https://github.com/mkulacki/MeshShift/issues
AppUpdatesURL=https://github.com/mkulacki/MeshShift/releases
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\MeshShift
DefaultGroupName=MeshShift
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes
CloseApplications=yes
RestartApplications=no
LicenseFile=..\LICENSE
SetupIconFile=meshshift.ico
UninstallDisplayIcon={app}\MeshShift.exe
UninstallDisplayName=MeshShift
OutputDir={#OutputDir}
OutputBaseFilename=MeshShift-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked
Name: "stldefault"; Description: "Open .&stl files with MeshShift by default"; GroupDescription: "File types:"; Flags: unchecked

[InstallDelete]
; An update replaces the whole library folder: no stale DLLs from the old version.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\MeshShift"; Filename: "{app}\MeshShift.exe"
Name: "{group}\Uninstall MeshShift"; Filename: "{uninstallexe}"
Name: "{autodesktop}\MeshShift"; Filename: "{app}\MeshShift.exe"; Tasks: desktopicon

[Registry]
; .meshshift projects open in MeshShift (double-click in Explorer).
Root: HKA; Subkey: "Software\Classes\.meshshift"; ValueType: string; ValueName: ""; ValueData: "MeshShift.Project"; Flags: uninsdeletevalue uninsdeletekeyifempty
Root: HKA; Subkey: "Software\Classes\MeshShift.Project"; ValueType: string; ValueName: ""; ValueData: "MeshShift project"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\MeshShift.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\MeshShift.exe,0"
Root: HKA; Subkey: "Software\Classes\MeshShift.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\MeshShift.exe"" ""%1"""
; .stl: always in "Open with", the default only if the task is chosen.
Root: HKA; Subkey: "Software\Classes\MeshShift.Mesh"; ValueType: string; ValueName: ""; ValueData: "STL mesh"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\MeshShift.Mesh\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\MeshShift.exe,0"
Root: HKA; Subkey: "Software\Classes\MeshShift.Mesh\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\MeshShift.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\.stl\OpenWithProgids"; ValueType: string; ValueName: "MeshShift.Mesh"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.stl"; ValueType: string; ValueName: ""; ValueData: "MeshShift.Mesh"; Flags: uninsdeletevalue; Tasks: stldefault
Root: HKA; Subkey: "Software\Classes\Applications\MeshShift.exe"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Applications\MeshShift.exe\SupportedTypes"; ValueType: string; ValueName: ".meshshift"; ValueData: ""
Root: HKA; Subkey: "Software\Classes\Applications\MeshShift.exe\SupportedTypes"; ValueType: string; ValueName: ".stl"; ValueData: ""

[Run]
; Also runs after a silent update (no skipifsilent): the app comes back by itself.
Filename: "{app}\MeshShift.exe"; Description: "Start MeshShift"; Flags: nowait postinstall
