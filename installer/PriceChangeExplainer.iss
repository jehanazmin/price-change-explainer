; Inno Setup script - builds PriceChangeExplainer-Setup-<version>.exe from the PyInstaller folder.
; Build:  iscc /DAppVersion=1.0.0 installer\PriceChangeExplainer.iss
; Installs per user (no admin rights). Settings and logs live in %APPDATA%\PriceChangeExplainer,
; outside the install folder, so updates keep them. Contains no key, no .env, no company data.

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6B1E4F0A-6C9E-4C1B-9B2E-3D5A7C1F0E21}
AppName=Price Change Explainer
AppVersion={#AppVersion}
AppPublisher=Capstone project (Randicor Epic scenario)
DefaultDirName={localappdata}\Programs\PriceChangeExplainer
DefaultGroupName=Price Change Explainer
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=PriceChangeExplainer-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
UninstallDisplayName=Price Change Explainer
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\PriceChangeExplainer\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Price Change Explainer"; Filename: "{app}\PriceChangeExplainer.exe"
Name: "{group}\Uninstall Price Change Explainer"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Price Change Explainer"; Filename: "{app}\PriceChangeExplainer.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PriceChangeExplainer.exe"; Description: "Start Price Change Explainer now"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    { Default button is No: data and settings are kept unless the user says Yes }
    if MsgBox('Also remove my data (settings with the AI key, and logs)?', mbConfirmation,
              MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{userappdata}\PriceChangeExplainer'), True, True, True);
  end;
end;
