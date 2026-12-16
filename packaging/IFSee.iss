; Compile through build.ps1. Install only the IFSee assembly for each detected host.
[Setup]
AppId=com.bimthisway.ifsee
AppName=IFSee
AppVersion=0.1.1
VersionInfoVersion=0.1.1.0
SetupLogging=yes
AppPublisher=BIMTHISWAY
DefaultDirName={localappdata}\Programs\BIMTHISWAY\IFSee
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
DisableDirPage=yes
CloseApplications=no
OutputDir=..\artifacts
OutputBaseFilename=IFSeeSetup
SolidCompression=yes

[Files]
Source: "{#Stage}\IFSeeChecker\*"; DestDir: "{app}\checker"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\profile.json"; DestDir: "{app}"; Flags: ignoreversion
#ifdef For2025
Source: "{#Stage}\2025\IFSee.dll"; DestDir: "{app}\2025"; Flags: ignoreversion; Check: Supported(2025)
Source: "IFSee.addin"; DestDir: "{userappdata}\Autodesk\Revit\Addins\2025"; Flags: ignoreversion; Check: Supported(2025); AfterInstall: BindAssembly('2025')
#endif
#ifdef For2026
Source: "{#Stage}\2026\IFSee.dll"; DestDir: "{app}\2026"; Flags: ignoreversion; Check: Supported(2026)
Source: "IFSee.addin"; DestDir: "{userappdata}\Autodesk\Revit\Addins\2026"; Flags: ignoreversion; Check: Supported(2026); AfterInstall: BindAssembly('2026')
#endif

[Code]
var
  Targets: String;

function Supported(Year: Integer): Boolean;
var
  Dir, Key: String;
  Subkeys: TArrayOfString;
  I: Integer;
  Major, Minor, Revision, Build: Word;
begin
  Dir := ExpandConstant('{pf64}\Autodesk\Revit ') + IntToStr(Year);
  Key := 'SOFTWARE\Autodesk\Revit\' + IntToStr(Year);
  if not FileExists(Dir + '\Revit.exe') and RegGetSubkeyNames(HKLM64, Key, Subkeys) then
    for I := 0 to GetArrayLength(Subkeys) - 1 do
      if RegQueryStringValue(HKLM64, Key + '\' + Subkeys[I], 'InstallationLocation', Dir) and
         FileExists(AddBackslash(Dir) + 'Revit.exe') then Break;
  Result := GetVersionComponents(AddBackslash(Dir) + 'Revit.exe', Major, Minor, Revision, Build)
            and (Major = Year - 2000) and (Minor < 5);
end;

function InitializeSetup(): Boolean;
begin
  Targets := '';
#ifdef For2025
  if Supported(2025) then Targets := Targets + #13#10 + '    Revit 2025.0-2025.4';
#endif
#ifdef For2026
  if Supported(2026) then Targets := Targets + #13#10 + '    Revit 2026.0-2026.4';
#endif
  Result := Targets <> '';
  if not Result then
    SuppressibleMsgBox('No compatible .NET 8 Revit build found for this package. ' +
      'This preview supports Revit 2025.0-2025.4 and 2026.0-2026.4 only.', mbError, MB_OK, IDOK);
end;

function UpdateReadyMemo(Space, NewLine, UserInfo, Directory, SetupType,
  Components, Group, Tasks: String): String;
begin
  Result := 'Close Revit before installing IFSee.' + NewLine + NewLine +
    'The installer will register IFSee for these detected releases.' + Targets;
end;

procedure BindAssembly(Year: String);
var
  Lines: TArrayOfString;
  Manifest, Dll: String;
  I, Replacements: Integer;
begin
  { CurrentFileName can still contain the literal userappdata constant. }
  Manifest := ExpandConstant(CurrentFileName);
  Log('Registering IFSee in ' + Manifest);
  Dll := ExpandConstant('{app}\') + Year + '\IFSee.dll';
  if not FileExists(Dll) then RaiseException('Missing add-in assembly: ' + Dll);
  StringChangeEx(Dll, '&', '&amp;', True);
  if not LoadStringsFromFile(Manifest, Lines) then
    RaiseException('Cannot read the add-in manifest: ' + Manifest);
  Replacements := 0;
  for I := 0 to GetArrayLength(Lines) - 1 do
    Replacements := Replacements + StringChangeEx(Lines[I], '__ASSEMBLY__', Dll, True);
  if Replacements <> 1 then RaiseException('Invalid add-in manifest: ' + Manifest);
  if not SaveStringsToUTF8File(Manifest, Lines, False) then
    RaiseException('Cannot write the add-in manifest: ' + Manifest);
end;
