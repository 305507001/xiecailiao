; 写材料助手 Windows 安装程序（Inno Setup 6）
; 编译：ISCC.exe /DMyAppVersion=1.0.0 installer\xiecailiao.iss   （打包安装程序.bat 会自动做）
; 装到当前用户目录，不需要管理员权限；在线更新可以直接替换文件。
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppName "写材料助手"
#define MyAppExe "写材料助手.exe"

[Setup]
AppId={{6E2B7C41-3D5A-4F8E-9B1C-7A4D2E9F0C35}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
VersionInfoVersion={#MyAppVersion}
VersionInfoProductVersion={#MyAppVersion}
AppPublisher=写材料助手
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist-installer
OutputBaseFilename=xiecailiao-setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExe}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
#ifexist "ChineseSimplified.isl"
Name: "chs"; MessagesFile: "ChineseSimplified.isl"
#else
Name: "en"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "在桌面创建快捷方式"; GroupDescription: "其他："

; 注意：不要用 [InstallDelete] 先删 _internal。静默升级时只要有一个文件被占用安装就会中止，
; 先删再装会留下“旧的已删、新的不全”的坏状态（实际发生过：Failed to start embedded python interpreter）。
; 直接覆盖安装：失败时旧版仍然完整可用。

[Files]
Source: "..\dist\{#MyAppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{autoprograms}\{#MyAppName}（浏览器方式）"; Filename: "{app}\{#MyAppExe}"; Parameters: "--browser"; Comment: "程序窗口打不开时用这个，用浏览器打开"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "现在打开写材料助手"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 卸载时只删程序自己产生的临时文件；data（范文库、设置、密钥）保留，方便重装后继续用
Type: filesandordirs; Name: "{app}\data\update"
