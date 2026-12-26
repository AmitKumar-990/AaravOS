[Setup]
AppName=AaravOS
AppVersion=0.0.0
DefaultDirName={localappdata}\Programs\AaravOS
DisableDirPage=no
PrivilegesRequired=lowest
OutputDir=..\build\installer
OutputBaseFilename=AaravOS-Setup
Compression=lzma/fast
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
[Files]
Source: "..\build\staging\AaravOS\AaravOS.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\build\staging\AaravOS\_internal\*"; DestDir: "{app}\_internal"; Flags: recursesubdirs ignoreversion
Source: "..\build\staging\AaravOS\notices\*"; DestDir: "{app}\notices"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{userstartup}\AaravOS"; Filename: "{app}\AaravOS.exe"; Parameters: "--data ""{code:DataPath}"""
Name: "{userprograms}\AaravOS"; Filename: "{app}\AaravOS.exe"; Parameters: "--data ""{code:DataPath}"""
[Code]
var
  DataPage: TInputDirWizardPage;
procedure InitializeWizard;
begin
  DataPage := CreateInputDirPage(wpSelectDir, 'Private storage', 'Select an existing writable directory', 'A private folder will be created for your Windows account.', False, '');
  DataPage.Add('Data location');
  if DirExists('D:\') then
    DataPage.Values[0] := 'D:\'
  else
    DataPage.Values[0] := ExpandConstant('{localappdata}');
end;
function DataPath(Param: String): String;
begin
  Result := AddBackslash(DataPage.Values[0]) + '.';
end;
function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = DataPage.ID) and not DirExists(DataPage.Values[0]) then begin
    MsgBox('Choose an existing directory.', mbError, MB_OK);
    Result := False;
  end;
end;
