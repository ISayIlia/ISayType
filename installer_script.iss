; Inno Setup Script for ISayType
#define MyAppName "ISayType"
#define MyAppVersion "2.1.0"
#define MyAppPublisher "Walk & Observe"
#define MyAppExeName "ISayType.exe"

[Setup]
; Fresh AppId so ISayType installs cleanly into its own folder independent of legacy Whisper Dictation
AppId={{A7C49E12-8D31-4F6B-B205-5E9F1C843D21}}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://walkandobserve.com/
AppSupportURL=https://walkandobserve.com/
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
OutputDir=C:\Voice widget\Output
OutputBaseFilename=ISayType_Setup
SetupIconFile=C:\Voice widget\app_icon.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\app_icon.ico
AppMutex=ISayType_SingleInstance_Mutex
CloseApplications=yes
RestartApplications=yes
ChangesAssociations=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
russian.AutostartTask=Запускать ISayType при входе в Windows
english.AutostartTask=Start ISayType with Windows
russian.AutostartGroup=Автозагрузка:
english.AutostartGroup=Startup:
russian.ThanksBody=Спасибо за установку ISayType!%nПрограмма полностью бесплатна. Если она экономит вам время — можно поддержать автора и выход обновлений.
english.ThanksBody=Thanks for installing ISayType!%nISayType is 100% free. If it saves you time, you can support the author and future updates.
russian.CudaTask=Установить NVIDIA CUDA (ускорение диктовки на видеокарте)
english.CudaTask=Install NVIDIA CUDA (GPU acceleration for dictation)
russian.CudaGroup=Ускорение ИИ (видеокарта):
english.CudaGroup=AI Acceleration (GPU):
russian.InstallingCudaMsg=Загрузка и установка библиотек NVIDIA CUDA...
english.InstallingCudaMsg=Downloading and installing NVIDIA CUDA libraries...

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "autostart"; Description: "{cm:AutostartTask}"; GroupDescription: "{cm:AutostartGroup}"; Flags: unchecked
Name: "installcuda_gpu"; Description: "{cm:CudaTask}"; GroupDescription: "{cm:CudaGroup}"; Check: NeedCudaInstallGpu
Name: "installcuda_nogpu"; Description: "{cm:CudaTask}"; GroupDescription: "{cm:CudaGroup}"; Flags: unchecked; Check: NeedCudaInstallNoGpu

[Files]
Source: "C:\Voice widget\dist\ISayType\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "C:\Voice widget\app_icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "C:\Voice widget\app_icon.png"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\app_icon.ico"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; IconFilename: "{app}\app_icon.ico"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "ISayType"; ValueData: """{app}\{#MyAppExeName}"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "--install-cuda"; StatusMsg: "{cm:InstallingCudaMsg}"; Tasks: installcuda_gpu installcuda_nogpu; Flags: waituntilterminated
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{localappdata}\ISayType\logs\*.log"

[Code]
procedure SHChangeNotify(wEventId: LongInt; uFlags: Cardinal; dwItem1, dwItem2: Cardinal);
external 'SHChangeNotify@shell32.dll stdcall';

function HasNvidiaGpu: Boolean;
begin
  Result := FileExists(ExpandConstant('{sys}\nvcuda.dll')) or FileExists(ExpandConstant('{syswow64}\nvcuda.dll'));
end;

function CudaAlreadyInstalled: Boolean;
begin
  Result := FileExists(ExpandConstant('{localappdata}\ISayType\cuda_libs\cublas64_12.dll')) or
            FileExists(ExpandConstant('{localappdata}\WalkType\cuda_libs\cublas64_12.dll'));
end;

function NeedCudaInstallGpu: Boolean;
begin
  Result := HasNvidiaGpu and (not CudaAlreadyInstalled);
end;

function NeedCudaInstallNoGpu: Boolean;
begin
  Result := (not HasNvidiaGpu) and (not CudaAlreadyInstalled);
end;

procedure OpenUrlClick(Sender: TObject);
var
  ErrCode: Integer;
  Url: String;
begin
  Url := TNewStaticText(Sender).Hint;
  if Url <> '' then
    ShellExec('open', Url, '', '', SW_SHOWNORMAL, ewNoWait, ErrCode);
end;

var
  FinishControlsCreated: Boolean;

procedure AddPlainLabel(ParentCtrl: TWinControl; LeftPos, TopPos: Integer; CaptionText: String);
var
  Lbl: TNewStaticText;
begin
  Lbl := TNewStaticText.Create(WizardForm);
  Lbl.Parent := ParentCtrl;
  Lbl.Left := LeftPos;
  Lbl.Top := TopPos;
  Lbl.Caption := CaptionText;
end;

procedure AddFinishLink(ParentCtrl: TWinControl; LeftPos, TopPos: Integer; CaptionText, Url: String);
var
  Lbl: TNewStaticText;
begin
  Lbl := TNewStaticText.Create(WizardForm);
  Lbl.Parent := ParentCtrl;
  Lbl.Left := LeftPos;
  Lbl.Top := TopPos;
  Lbl.Caption := CaptionText;
  Lbl.Hint := Url;
  Lbl.Cursor := crHand;
  Lbl.Font.Color := clHighlight;
  Lbl.Font.Style := [fsUnderline];
  Lbl.OnClick := @OpenUrlClick;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  LabelX, LinkX, TopY, StepY, BottomY: Integer;
begin
  if CurPageID = wpFinished then
  begin
    WizardForm.FinishedLabel.Caption := ExpandConstant('{cm:ThanksBody}');
    WizardForm.FinishedLabel.WordWrap := True;
    WizardForm.FinishedLabel.AutoSize := True;

    LabelX := WizardForm.FinishedLabel.Left;
    LinkX := LabelX + ScaleX(148);
    TopY := WizardForm.FinishedLabel.Top + WizardForm.FinishedLabel.Height + ScaleY(14);
    StepY := ScaleY(22);

    if not FinishControlsCreated then
    begin
      FinishControlsCreated := True;
      if ActiveLanguage = 'russian' then
      begin
        AddPlainLabel(WizardForm.FinishedPage, LabelX, TopY, 'Сайт:');
        AddFinishLink(WizardForm.FinishedPage, LinkX, TopY, 'shagai-nablydai.ru', 'https://shagai-nablydai.ru/');

        AddPlainLabel(WizardForm.FinishedPage, LabelX, TopY + StepY, 'Поддержать:');
        AddFinishLink(WizardForm.FinishedPage, LinkX, TopY + StepY, 'Boosty', 'https://boosty.to/shagai');
        AddFinishLink(WizardForm.FinishedPage, LinkX, TopY + StepY * 2, 'CloudTips', 'https://pay.cloudtips.ru/p/13ae970b');

        AddPlainLabel(WizardForm.FinishedPage, LabelX, TopY + StepY * 3, 'Связаться с автором:');
        AddFinishLink(WizardForm.FinishedPage, LinkX, TopY + StepY * 3, 'shagai.soft@gmail.com', 'mailto:shagai.soft@gmail.com');
        BottomY := TopY + StepY * 4;
      end
      else
      begin
        AddPlainLabel(WizardForm.FinishedPage, LabelX, TopY, 'Website:');
        AddFinishLink(WizardForm.FinishedPage, LinkX, TopY, 'walkandobserve.com', 'https://walkandobserve.com/');

        AddPlainLabel(WizardForm.FinishedPage, LabelX, TopY + StepY, 'Support:');
        AddFinishLink(WizardForm.FinishedPage, LinkX, TopY + StepY, 'Patreon', 'https://www.patreon.com/c/shagai4');

        AddPlainLabel(WizardForm.FinishedPage, LabelX, TopY + StepY * 2, 'Contact author:');
        AddFinishLink(WizardForm.FinishedPage, LinkX, TopY + StepY * 2, 'shagai.soft@gmail.com', 'mailto:shagai.soft@gmail.com');
        BottomY := TopY + StepY * 3;
      end;

      WizardForm.RunList.Top := BottomY + ScaleY(12);
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    SHChangeNotify($08000000, 0, 0, 0);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    SHChangeNotify($08000000, 0, 0, 0);
  end;
end;
