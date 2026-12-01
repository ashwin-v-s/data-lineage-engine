[Setup]
AppId={{81360A2C-C017-46DA-9A2C-FEEB887E7157}
AppName=Kairos Local Connector
AppVersion=0.1.0
SetupIconFile=kairos.ico
DefaultDirName={autopf}\Kairos Local Connector
DefaultGroupName=Kairos Local Connector
OutputDir=dist-installer
OutputBaseFilename=KairosConnectorSetup
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\KairosConnector.exe

[Files]
Source: "dist\KairosConnector.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Kairos Local Connector"; Filename: "{app}\KairosConnector.exe"
Name: "{autodesktop}\Kairos Local Connector"; Filename: "{app}\KairosConnector.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"
