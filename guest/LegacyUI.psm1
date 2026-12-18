# UI runtime for the legacy application: find controls by identity, type like a person, read back.
# Windows PowerShell 5.1, ASCII only. Importing this file loads UI Automation providers.

$ErrorActionPreference = 'Stop'

Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$script:NativeSource = @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
using System.Runtime.CompilerServices;

public class ApprenticeStop : Exception {
    public string Status;
    public object Payload;
    public ApprenticeStop(string status, string message, object payload) : base(message == null ? "" : message) {
        Status = status == null ? "" : status;
        Payload = payload;
    }
}

public static class ApprenticeNative {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")]
    public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);

    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);

    [DllImport("user32.dll")]
    public static extern bool IsWindowVisible(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern bool SetProcessDPIAware();

    [DllImport("user32.dll")]
    public static extern bool SetForegroundWindow(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll")]
    public static extern bool BringWindowToTop(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

    [DllImport("user32.dll")]
    public static extern bool IsIconic(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);

    [DllImport("kernel32.dll")]
    public static extern uint GetCurrentThreadId();

    [DllImport("user32.dll")]
    public static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);

    [DllImport("user32.dll")]
    public static extern bool SetCursorPos(int x, int y);

    [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "SendMessageW")]
    public static extern IntPtr SendMessageText(IntPtr hWnd, uint msg, IntPtr wParam, StringBuilder lParam);

    [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "SendMessageW")]
    public static extern IntPtr SendMessagePtr(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);

    // MOUSEINPUT is the larger member. Without it the struct is too small on 64-bit and
    // SendInput accepts the call and delivers nothing.
    [StructLayout(LayoutKind.Sequential)]
    public struct MOUSEINPUT {
        public int dx;
        public int dy;
        public uint mouseData;
        public uint dwFlags;
        public uint time;
        public IntPtr dwExtraInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct KEYBDINPUT {
        public ushort wVk;
        public ushort wScan;
        public uint dwFlags;
        public uint time;
        public IntPtr dwExtraInfo;
    }

    [StructLayout(LayoutKind.Explicit)]
    public struct INPUTUNION {
        [FieldOffset(0)] public MOUSEINPUT mi;
        [FieldOffset(0)] public KEYBDINPUT ki;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct INPUT {
        public int type;
        public INPUTUNION u;
    }

    const uint KEYEVENTF_EXTENDEDKEY = 0x0001;
    const uint KEYEVENTF_KEYUP = 0x0002;
    const uint KEYEVENTF_UNICODE = 0x0004;
    const uint MOUSEEVENTF_LEFTDOWN = 0x0002;
    const uint MOUSEEVENTF_LEFTUP = 0x0004;

    [MethodImpl(MethodImplOptions.NoInlining)]
    public static void LoadUiaProviders() {
        System.Windows.Automation.ClientSettings.RegisterClientSideProviders(
            new System.Windows.Automation.ClientSideProviderDescription[0]);
    }

    public static IntPtr[] TopWindows(int pid) {
        List<IntPtr> list = new List<IntPtr>();
        EnumWindowsProc callback = delegate(IntPtr h, IntPtr l) {
            uint wpid;
            GetWindowThreadProcessId(h, out wpid);
            if (wpid == (uint)pid && IsWindowVisible(h)) {
                list.Add(h);
            }
            return true;
        };
        EnumWindows(callback, IntPtr.Zero);
        GC.KeepAlive(callback);
        return list.ToArray();
    }

    static bool ExtendedKey(ushort vk) {
        if (vk >= 0x21 && vk <= 0x28) return true;
        if (vk == 0x2D || vk == 0x2E) return true;
        return false;
    }

    static INPUT KeyInput(ushort vk, uint flags) {
        INPUT input = new INPUT();
        input.type = 1;
        input.u.ki.wVk = vk;
        input.u.ki.wScan = 0;
        input.u.ki.dwFlags = flags;
        input.u.ki.time = 0;
        input.u.ki.dwExtraInfo = IntPtr.Zero;
        return input;
    }

    public static void Chord(ushort[] mods, ushort vk) {
        int modCount = mods == null ? 0 : mods.Length;
        INPUT[] inputs = new INPUT[modCount * 2 + 2];
        int index = 0;
        int i;
        for (i = 0; i < modCount; i++) {
            inputs[index] = KeyInput(mods[i], 0);
            index++;
        }
        uint down = ExtendedKey(vk) ? KEYEVENTF_EXTENDEDKEY : 0;
        inputs[index] = KeyInput(vk, down);
        index++;
        inputs[index] = KeyInput(vk, down | KEYEVENTF_KEYUP);
        index++;
        for (i = modCount - 1; i >= 0; i--) {
            inputs[index] = KeyInput(mods[i], KEYEVENTF_KEYUP);
            index++;
        }
        SendInput((uint)inputs.Length, inputs, Marshal.SizeOf(typeof(INPUT)));
    }

    public static void TypeText(string text, int perKeyDelayMs) {
        if (string.IsNullOrEmpty(text)) return;
        int size = Marshal.SizeOf(typeof(INPUT));
        foreach (char c in text) {
            INPUT[] inputs = new INPUT[2];
            inputs[0].type = 1;
            inputs[0].u.ki.wVk = 0;
            inputs[0].u.ki.wScan = c;
            inputs[0].u.ki.dwFlags = KEYEVENTF_UNICODE;
            inputs[0].u.ki.dwExtraInfo = IntPtr.Zero;
            inputs[1].type = 1;
            inputs[1].u.ki.wVk = 0;
            inputs[1].u.ki.wScan = c;
            inputs[1].u.ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP;
            inputs[1].u.ki.dwExtraInfo = IntPtr.Zero;
            SendInput(2, inputs, size);
            if (perKeyDelayMs > 0) System.Threading.Thread.Sleep(perKeyDelayMs);
        }
    }

    public static void Click(int x, int y) {
        SetCursorPos(x, y);
        System.Threading.Thread.Sleep(40);
        int size = Marshal.SizeOf(typeof(INPUT));
        INPUT[] down = new INPUT[1];
        down[0].type = 0;
        down[0].u.mi.dwFlags = MOUSEEVENTF_LEFTDOWN;
        SendInput(1, down, size);
        System.Threading.Thread.Sleep(40);
        INPUT[] up = new INPUT[1];
        up[0].type = 0;
        up[0].u.mi.dwFlags = MOUSEEVENTF_LEFTUP;
        SendInput(1, up, size);
    }

    public static bool IsForeground(IntPtr h) {
        return GetForegroundWindow() == h;
    }

    public static void Activate(IntPtr h) {
        if (h == IntPtr.Zero) return;
        if (IsIconic(h)) ShowWindow(h, 9);
        IntPtr foreground = GetForegroundWindow();
        uint current = GetCurrentThreadId();
        uint unused = 0;
        uint foregroundThread = 0;
        uint targetThread = 0;
        if (foreground != IntPtr.Zero) {
            foregroundThread = GetWindowThreadProcessId(foreground, out unused);
        }
        targetThread = GetWindowThreadProcessId(h, out unused);
        bool attachedForeground = false;
        bool attachedTarget = false;
        if (foregroundThread != 0 && foregroundThread != current) {
            attachedForeground = AttachThreadInput(current, foregroundThread, true);
        }
        if (targetThread != 0 && targetThread != current && targetThread != foregroundThread) {
            attachedTarget = AttachThreadInput(current, targetThread, true);
        }
        BringWindowToTop(h);
        SetForegroundWindow(h);
        if (attachedForeground) AttachThreadInput(current, foregroundThread, false);
        if (attachedTarget) AttachThreadInput(current, targetThread, false);
        int attempt;
        for (attempt = 0; attempt < 10; attempt++) {
            if (GetForegroundWindow() == h) return;
            System.Threading.Thread.Sleep(30);
        }
        ushort[] none = new ushort[0];
        Chord(none, 0xFC);
        SetForegroundWindow(h);
        for (attempt = 0; attempt < 10; attempt++) {
            if (GetForegroundWindow() == h) return;
            System.Threading.Thread.Sleep(30);
        }
    }

    public static string ComboSelected(IntPtr h) {
        int count = (int)SendMessagePtr(h, 0x0146, IntPtr.Zero, IntPtr.Zero);
        if (count <= 0) return null;
        int selected = (int)SendMessagePtr(h, 0x0147, IntPtr.Zero, IntPtr.Zero);
        if (selected < 0) return "";
        int length = (int)SendMessagePtr(h, 0x0149, (IntPtr)selected, IntPtr.Zero);
        if (length < 0) return "";
        StringBuilder builder = new StringBuilder(length + 2);
        SendMessageText(h, 0x0148, (IntPtr)selected, builder);
        return builder.ToString();
    }

    public static string[] ComboItems(IntPtr h) {
        int count = (int)SendMessagePtr(h, 0x0146, IntPtr.Zero, IntPtr.Zero);
        if (count <= 0) return new string[0];
        if (count > 1000) count = 1000;
        string[] items = new string[count];
        int i;
        for (i = 0; i < count; i++) {
            int length = (int)SendMessagePtr(h, 0x0149, (IntPtr)i, IntPtr.Zero);
            if (length < 0) {
                items[i] = "";
                continue;
            }
            StringBuilder builder = new StringBuilder(length + 2);
            SendMessageText(h, 0x0148, (IntPtr)i, builder);
            items[i] = builder.ToString();
        }
        return items;
    }
}
'@

# Add-Type cannot replace a class in this process. A re-import keeps the class already loaded.
if (-not ('ApprenticeNative' -as [type])) {
    Add-Type -ReferencedAssemblies @('UIAutomationClient', 'UIAutomationTypes') -TypeDefinition $script:NativeSource -Language CSharp
}

try { [void][ApprenticeNative]::SetProcessDPIAware() } catch {}
# Providers load only from compiled code. Without this every control is a nameless Pane.
[ApprenticeNative]::LoadUiaProviders()

$script:UiLog = New-Object System.Collections.Generic.List[string]
$script:UiAnswers = @()
$script:NegativeCaptions = @('No', 'Nein', 'Cancel', 'Abbrechen', 'Abbruch', 'Non', 'Annuler')
$script:KeyCodes = @{
    ENTER = 0x0D; TAB = 0x09; ESC = 0x1B; SPACE = 0x20; BACKSPACE = 0x08
    DELETE = 0x2E; HOME = 0x24; END = 0x23; UP = 0x26; DOWN = 0x28
    LEFT = 0x25; RIGHT = 0x27; PGUP = 0x21; PGDN = 0x22
    CTRL = 0x11; ALT = 0x12; SHIFT = 0x10
}

function New-UiEmptyMods {
    return , (New-Object 'uint16[]' 0)
}

function Resolve-UiVirtualKey([string]$Name) {
    if ([string]::IsNullOrEmpty($Name)) { return -1 }
    $upper = $Name.ToUpperInvariant()
    if ($script:KeyCodes.ContainsKey($upper)) { return [int]$script:KeyCodes[$upper] }
    if ($upper.Length -ge 2 -and $upper.StartsWith('F')) {
        $number = 0
        if ([int]::TryParse($upper.Substring(1), [ref]$number)) {
            if ($number -ge 1 -and $number -le 24) { return (0x70 + $number - 1) }
        }
    }
    if ($Name.Length -eq 1) {
        $code = [int][char]$upper[0]
        if (($code -ge 48 -and $code -le 57) -or ($code -ge 65 -and $code -le 90)) { return $code }
    }
    return -1
}

function New-UiStop {
    param([string]$Status, [string]$Message, $Data)
    if ($null -eq $Data) { $Data = @{} }
    $stop = New-Object ApprenticeStop -ArgumentList @($Status, [string]$Message, $Data)
    $stop.Data['apprentice_status'] = [string]$Status
    return $stop
}

function Stop-UiRun {
    param([string]$Status, [string]$Message, $Data)
    $allowed = @('ok', 'rejected', 'needs_review', 'error')
    if ($allowed -notcontains $Status) {
        $Status = 'error'
        if (-not $Message) { $Message = 'The script reported an unknown outcome.' }
    }
    throw (New-UiStop -Status $Status -Message $Message -Data $Data)
}

function Reset-UiLog {
    $script:UiLog = New-Object System.Collections.Generic.List[string]
}

function Write-UiLog([string]$Text) {
    $stamp = (Get-Date).ToString('HH:mm:ss.fff')
    $script:UiLog.Add($stamp + ' ' + $Text)
}

function Get-UiLog {
    return , $script:UiLog.ToArray()
}

function Write-UiResult {
    param([string]$Status, [string]$Message, $Data, [string]$Screenshot, [string]$ResultPath)
    if ($null -eq $Data) { $Data = @{} }
    $body = [pscustomobject]@{
        status = $Status
        message = [string]$Message
        data = $Data
        log = @($script:UiLog.ToArray())
        screenshot = [string]$Screenshot
        finished = [DateTime]::UtcNow.ToString('o')
    }
    $json = ConvertTo-Json -InputObject $body -Depth 8
    if ($ResultPath) {
        $utf8 = New-Object System.Text.UTF8Encoding $false
        [IO.File]::WriteAllText($ResultPath, $json, $utf8)
    }
    return $json
}

function Find-UiStop($ErrorRecord) {
    if ($null -eq $ErrorRecord) { return $null }
    $pending = New-Object System.Collections.Generic.Queue[object]
    if ($ErrorRecord.Exception) { $pending.Enqueue($ErrorRecord.Exception) }
    $seen = 0
    while ($pending.Count -gt 0 -and $seen -lt 16) {
        $current = $pending.Dequeue()
        $seen++
        if ($null -eq $current) { continue }
        if ($current -is [ApprenticeStop]) { return $current }
        $marked = $false
        try { $marked = $current.Data.Contains('apprentice_status') } catch { $marked = $false }
        if ($marked) { return $current }
        if ($current.InnerException) { $pending.Enqueue($current.InnerException) }
    }
    return $null
}

function Invoke-UiRun {
    param(
        [Parameter(Mandatory = $true)][scriptblock]$Body,
        [string]$ResultPath
    )
    Reset-UiLog
    $status = 'error'
    $message = 'Script ended without reporting an outcome.'
    $data = @{}
    try {
        & $Body | Out-Null
    } catch {
        $found = Find-UiStop $_
        if ($null -ne $found) {
            $status = [string]$found.Data['apprentice_status']
            $carried = $null
            if ($found -is [ApprenticeStop]) {
                $status = [string]$found.Status
                $carried = $found.Payload
            }
            $message = [string]$found.Message
            if ($null -eq $carried) { $data = @{} } else { $data = $carried }
        } else {
            $status = 'error'
            $kind = $_.Exception.GetType().Name
            $message = $kind + ': ' + $_.Exception.Message
            $at = ''
            if ($_.InvocationInfo) { $at = [string]$_.InvocationInfo.PositionMessage }
            $data = @{ at = $at }
        }
    }
    $allowed = @('ok', 'rejected', 'needs_review', 'error')
    if ($allowed -notcontains $status) { $status = 'error' }
    $shot = ''
    if ($data -is [System.Collections.IDictionary]) {
        if ($data.Contains('screenshot')) {
            $shot = [string]$data['screenshot']
            [void]$data.Remove('screenshot')
        }
    }
    if ($status -ne 'ok' -and -not $shot) {
        $shot = [string](Save-UiScreenshot)
    }
    return (Write-UiResult -Status $status -Message $message -Data $data -Screenshot $shot -ResultPath $ResultPath)
}

function Save-UiScreenshot {
    param($App, [string]$Path)
    try {
        $bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
        $bmp = New-Object System.Drawing.Bitmap ([int]$bounds.Width), ([int]$bounds.Height)
        $graphics = [System.Drawing.Graphics]::FromImage($bmp)
        $graphics.CopyFromScreen([int]$bounds.X, [int]$bounds.Y, 0, 0, $bmp.Size)
        $graphics.Dispose()
        if (-not $Path) {
            $dir = Join-Path $env:TEMP 'apprentice-shots'
            if (-not (Test-Path -LiteralPath $dir)) {
                New-Item -ItemType Directory -Force -Path $dir | Out-Null
            }
            $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
            $Path = Join-Path $dir ('shot-{0}.png' -f $stamp)
        }
        $bmp.Save($Path, [System.Drawing.Imaging.ImageFormat]::Png)
        $bmp.Dispose()
        return $Path
    } catch {
        return ''
    }
}

function Get-ProcessWindow([string]$ProcessName) {
    $found = @(Get-Process -Name $ProcessName -ErrorAction SilentlyContinue)
    foreach ($proc in $found) {
        if ($proc.MainWindowHandle -ne [IntPtr]::Zero) { return $proc }
    }
    return $null
}

function Connect-LegacyApp {
    param(
        [Parameter(Mandatory = $true, Position = 0)][string]$ProcessName,
        [string]$ExePath = '',
        [int]$TimeoutMs = 15000
    )
    $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
    $started = $false
    while ((Get-Date) -lt $deadline) {
        $proc = Get-ProcessWindow $ProcessName
        if ($null -ne $proc) {
            $handle = [IntPtr]$proc.MainWindowHandle
            $main = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
            [ApprenticeNative]::Activate($handle)
            Write-UiLog ('connected to {0} (pid {1})' -f $ProcessName, $proc.Id)
            return [pscustomobject]@{
                ProcessName = $ProcessName
                Id = [int]$proc.Id
                Handle = $handle
                Main = $main
            }
        }
        if (-not $started -and $ExePath -and (Test-Path -LiteralPath $ExePath)) {
            Start-Process -FilePath $ExePath | Out-Null
            $started = $true
        }
        Start-Sleep -Milliseconds 250
    }
    Stop-UiRun 'error' ("Application '{0}' is not running and could not be started." -f $ProcessName)
}

function Test-TransientClass([string]$ClassName) {
    if (-not $ClassName) { return $false }
    $fixed = @('ComboLBox', '#32768', 'SysShadow', 'IME', 'MSCTFIME UI')
    if ($fixed -contains $ClassName) { return $true }
    if ($ClassName -like '*tooltips_class32*') { return $true }
    return $false
}

function Test-SameHandle($Left, $Right) {
    if ($null -eq $Left -or $null -eq $Right) { return $false }
    return ([IntPtr]$Left).ToInt64() -eq ([IntPtr]$Right).ToInt64()
}

function Get-UiDialogs {
    param([Parameter(Mandatory = $true, Position = 0)]$App)
    $found = New-Object System.Collections.Generic.List[object]
    $handles = [ApprenticeNative]::TopWindows([int]$App.Id)
    foreach ($handle in @($handles)) {
        if (Test-SameHandle $handle $App.Handle) { continue }
        try {
            $element = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$handle)
            $className = [string]$element.Current.ClassName
            if (Test-TransientClass $className) { continue }
            $texts = New-Object System.Collections.Generic.List[string]
            $buttons = New-Object System.Collections.Generic.List[object]
            $all = $element.FindAll(
                [System.Windows.Automation.TreeScope]::Descendants,
                [System.Windows.Automation.Condition]::TrueCondition
            )
            foreach ($node in $all) {
                $typeName = [string]$node.Current.ControlType.ProgrammaticName
                $name = [string]$node.Current.Name
                if ($typeName -eq 'ControlType.Text' -and $name) {
                    $texts.Add(($name -replace "`r", ''))
                }
                if ($typeName -eq 'ControlType.Button' -and $name) {
                    $buttonId = [string]$node.Current.AutomationId
                    if ($buttonId -eq 'Close' -or $buttonId -eq 'Minimize' -or $buttonId -eq 'Maximize' -or $buttonId -eq 'Restore') {
                        continue
                    }
                    $buttons.Add([pscustomobject]@{
                        Name = $name
                        Id = $buttonId
                        Element = $node
                    })
                }
            }
            $found.Add([pscustomobject]@{
                Element = $element
                Handle = [IntPtr]$handle
                Title = [string]$element.Current.Name
                ClassName = $className
                Text = (($texts.ToArray()) -join "`n")
                Buttons = $buttons.ToArray()
            })
        } catch {
            # The window closed between listing and reading it.
        }
    }
    return , $found.ToArray()
}

function Resolve-UiRoot {
    param($App, $Window)
    if ($null -eq $Window -or [string]$Window -eq '' -or [string]$Window -eq 'main') {
        return $App.Main
    }
    if ($Window -is [System.Windows.Automation.AutomationElement]) { return $Window }
    if ($Window.PSObject.Properties['Element'] -and $Window.Element) { return $Window.Element }
    if ([string]$Window -eq 'dialog') {
        $dialogs = (Get-UiDialogs $App)
        if ($dialogs.Count -gt 0) { return $dialogs[0].Element }
    }
    return $App.Main
}

function Get-UiControlType([string]$TypeName) {
    $field = [System.Windows.Automation.ControlType].GetField($TypeName)
    if ($null -eq $field) {
        Stop-UiRun 'error' ("Unknown control type '{0}'." -f $TypeName)
    }
    return $field.GetValue($null)
}

function New-UiAndCondition($Conditions) {
    $list = @($Conditions)
    if ($list.Count -le 1) { return $list[0] }
    $typed = New-Object System.Windows.Automation.Condition[] $list.Count
    for ($i = 0; $i -lt $list.Count; $i++) { $typed[$i] = $list[$i] }
    return (New-Object System.Windows.Automation.AndCondition -ArgumentList (, [System.Windows.Automation.Condition[]]$typed))
}

function New-UiPropertyCondition($Property, $Value) {
    return (New-Object System.Windows.Automation.PropertyCondition -ArgumentList @($Property, $Value))
}

function Find-UiControl {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [string]$Id,
        [string]$Type,
        [string]$Name,
        [string]$Window = 'main',
        [int]$Index = 1,
        [int]$TimeoutMs = 4000,
        [switch]$Optional
    )
    $hasId = -not [string]::IsNullOrEmpty($Id)
    $hasName = -not [string]::IsNullOrEmpty($Name)
    $hasType = -not [string]::IsNullOrEmpty($Type)
    if (-not $hasId -and -not $hasName -and -not $hasType) {
        Stop-UiRun 'error' 'Find-UiControl needs -Id, -Name or -Type.'
    }
    $parts = @()
    if ($hasId) {
        $parts += New-UiPropertyCondition ([System.Windows.Automation.AutomationElement]::AutomationIdProperty) ([string]$Id)
    } elseif ($hasName) {
        $parts += New-UiPropertyCondition ([System.Windows.Automation.AutomationElement]::NameProperty) ([string]$Name)
    }
    if ($hasType) {
        $parts += New-UiPropertyCondition ([System.Windows.Automation.AutomationElement]::ControlTypeProperty) (Get-UiControlType $Type)
    }
    $condition = New-UiAndCondition $parts
    $root = Resolve-UiRoot $App $Window
    $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
    while ($true) {
        try {
            $hits = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
            if ($null -ne $hits -and $Index -ge 1 -and $hits.Count -ge $Index) {
                return $hits[$Index - 1]
            }
        } catch {
            # The window can vanish between the search and the read; search again.
        }
        if ((Get-Date) -ge $deadline) { break }
        Start-Sleep -Milliseconds 120
    }
    if ($Optional) { return $null }
    $missing = "Control not found: id='{0}' name='{1}' type='{2}'. The screen may have changed since it was taught." -f $Id, $Name, $Type
    Stop-UiRun 'error' $missing
}

function Get-UiTypeName($Element) {
    $raw = [string]$Element.Current.ControlType.ProgrammaticName
    if ($raw.StartsWith('ControlType.')) { return $raw.Substring(12) }
    return $raw
}

function Read-UiToggle($Element) {
    $pattern = $null
    $ok = $Element.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$pattern)
    if (-not $ok -or $null -eq $pattern) { return $null }
    if ($pattern.Current.ToggleState -eq [System.Windows.Automation.ToggleState]::On) { return 'on' }
    return 'off'
}

function Get-UiValue {
    param([Parameter(Mandatory = $true, Position = 0)]$Element)
    $typeName = Get-UiTypeName $Element
    if ($typeName -eq 'CheckBox') {
        $toggle = Read-UiToggle $Element
        if ($null -ne $toggle) { return $toggle }
    }
    if ($typeName -eq 'RadioButton') {
        $pattern = $null
        $ok = $Element.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pattern)
        if ($ok -and $null -ne $pattern) {
            if ($pattern.Current.IsSelected) { return 'on' }
            return 'off'
        }
    }
    if ($typeName -eq 'ComboBox') {
        $handle = [IntPtr]$Element.Current.NativeWindowHandle
        if ($handle -ne [IntPtr]::Zero) {
            $selected = [ApprenticeNative]::ComboSelected($handle)
            if ($null -ne $selected) { return [string]$selected }
        }
    }
    if ($typeName -eq 'StatusBar') {
        $barName = [string]$Element.Current.Name
        if ($barName) { return $barName }
        $parts = New-Object System.Collections.Generic.List[string]
        $children = $Element.FindAll(
            [System.Windows.Automation.TreeScope]::Descendants,
            [System.Windows.Automation.Condition]::TrueCondition
        )
        foreach ($child in $children) {
            $childName = [string]$child.Current.Name
            if ($childName) { $parts.Add($childName) }
        }
        return ($parts -join ' | ')
    }
    if ($typeName -eq 'Text' -or $typeName -eq 'Button') {
        return [string]$Element.Current.Name
    }
    $valuePattern = $null
    if ($Element.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$valuePattern)) {
        return [string]$valuePattern.Current.Value
    }
    return [string]$Element.Current.Name
}

function Get-UiOptions {
    param([Parameter(Mandatory = $true, Position = 0)]$Element)
    $names = New-Object System.Collections.Generic.List[string]
    $condition = New-UiPropertyCondition ([System.Windows.Automation.AutomationElement]::ControlTypeProperty) ([System.Windows.Automation.ControlType]::ListItem)
    $items = $Element.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
    if ($items) {
        foreach ($item in $items) { $names.Add([string]$item.Current.Name) }
    }
    if ($names.Count -eq 0) {
        $handle = [IntPtr]$Element.Current.NativeWindowHandle
        if ($handle -ne [IntPtr]::Zero) {
            $native = [ApprenticeNative]::ComboItems($handle)
            if ($null -ne $native) {
                foreach ($one in @($native)) {
                    if ($null -ne $one) { $names.Add([string]$one) }
                }
            }
        }
    }
    return , $names.ToArray()
}

function Set-UiFocus {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [Parameter(Mandatory = $true, Position = 1)]$Element,
        [IntPtr]$WindowHandle = [IntPtr]::Zero
    )
    $handle = $WindowHandle
    if ($handle -eq [IntPtr]::Zero) { $handle = [IntPtr]$App.Handle }
    if ($handle -ne [IntPtr]::Zero -and -not [ApprenticeNative]::IsForeground($handle)) {
        [ApprenticeNative]::Activate($handle)
    }
    $enabled = $true
    try { $enabled = [bool]$Element.Current.IsEnabled } catch { $enabled = $true }
    if (-not $enabled) {
        $automationId = ''
        try { $automationId = [string]$Element.Current.AutomationId } catch { $automationId = '' }
        Stop-UiRun 'error' ("Control '{0}' is disabled; the app is not in the state the script expects." -f $automationId)
    }
    try {
        $Element.SetFocus()
    } catch {
        Start-Sleep -Milliseconds 150
        try { $Element.SetFocus() } catch {}
    }
    for ($i = 0; $i -lt 20; $i++) {
        try {
            if ($Element.Current.HasKeyboardFocus) { return }
        } catch {}
        Start-Sleep -Milliseconds 25
    }
}

function Send-UiChord([uint16]$Key, [uint16[]]$Mods) {
    if ($null -eq $Mods) { $Mods = [uint16[]]@() }
    [ApprenticeNative]::Chord($Mods, $Key)
}

function Send-UiKey {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [Parameter(Mandatory = $true, Position = 1)][string]$Key,
        [string[]]$Mods,
        [IntPtr]$WindowHandle = [IntPtr]::Zero
    )
    if ($WindowHandle -eq [IntPtr]::Zero) { Assert-UiNoSurprise $App }
    $code = Resolve-UiVirtualKey $Key
    if ($code -lt 0) { Stop-UiRun 'error' ("Unknown key '{0}'." -f $Key) }
    $modCodes = New-Object System.Collections.Generic.List[uint16]
    $modNames = @()
    if ($Mods) {
        foreach ($mod in @($Mods)) {
            if (-not $mod) { continue }
            $modCode = Resolve-UiVirtualKey ([string]$mod)
            if ($modCode -lt 0) { Stop-UiRun 'error' ("Unknown key '{0}'." -f $mod) }
            $modCodes.Add([uint16]$modCode)
            $modNames += [string]$mod
        }
    }
    $handle = $WindowHandle
    if ($handle -eq [IntPtr]::Zero) { $handle = [IntPtr]$App.Handle }
    if ($handle -ne [IntPtr]::Zero -and -not [ApprenticeNative]::IsForeground($handle)) {
        [ApprenticeNative]::Activate($handle)
    }
    Send-UiChord ([uint16]$code) $modCodes.ToArray()
    if ($modNames.Count -gt 0) {
        Write-UiLog ('key {0}+ {1}' -f ($modNames -join '+'), $Key)
    } else {
        Write-UiLog ('key {0}' -f $Key)
    }
    Start-Sleep -Milliseconds 60
}

function Wait-UiValue {
    param(
        [Parameter(Mandatory = $true)]$Element,
        [AllowEmptyString()][string]$Expected,
        [int]$TimeoutMs = 1500
    )
    $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
    $last = ''
    do {
        try { $last = [string](Get-UiValue $Element) } catch { $last = '' }
        if ($last -ceq $Expected) { return $last }
        if ((Get-Date) -ge $deadline) { break }
        Start-Sleep -Milliseconds 40
    } while ((Get-Date) -lt $deadline)
    return $last
}

function Set-UiText {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [string]$Id,
        [string]$Name,
        [string]$Type = 'Edit',
        [int]$Index = 1,
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Value,
        [string]$Label
    )
    Assert-UiNoSurprise $App
    $element = Find-UiControl $App -Id $Id -Name $Name -Type $Type -Index $Index
    Set-UiFocus $App $element
    Send-UiChord ([uint16]0x24) (New-UiEmptyMods)
    Start-Sleep -Milliseconds 30
    $shift = New-Object 'uint16[]' 1
    $shift[0] = [uint16]0x10
    Send-UiChord ([uint16]0x23) $shift
    Start-Sleep -Milliseconds 30
    if ([string]$Value -eq '') {
        Send-UiChord ([uint16]0x2E) (New-UiEmptyMods)
    } else {
        # Real keystrokes: ValuePattern.SetValue skips the application's own handlers.
        [ApprenticeNative]::TypeText([string]$Value, 4)
    }
    $actual = Wait-UiValue $element $Value 1500
    if ($actual -cne $Value) {
        Stop-UiRun 'needs_review' ("Field '{0}' ({1}) shows '{2}' after typing '{3}'. The app changed or refused the input." -f $Label, $Id, $actual, $Value) @{
            label = $Label
            id = $Id
            app_value = $actual
            sent_value = $Value
        }
    }
    Write-UiLog ("typed {0} ({1}) = '{2}'" -f $Label, $Id, $Value)
}

function Select-UiOption {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [string]$Id,
        [string]$Name,
        [string]$Type = 'ComboBox',
        [int]$Index = 1,
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Value,
        [string]$Label
    )
    Assert-UiNoSurprise $App
    $element = Find-UiControl $App -Id $Id -Name $Name -Type $Type -Index $Index
    $options = Get-UiOptions $element
    $position = [Array]::IndexOf([string[]]$options, [string]$Value)
    if ($position -lt 0) {
        $offered = ($options -join ' | ')
        Stop-UiRun 'needs_review' ("Option '{0}' is not offered by '{1}' ({2}). Offered: {3}" -f $Value, $Label, $Id, $offered) @{
            label = $Label
            id = $Id
            sent_value = $Value
            offered = $offered
        }
    }
    Set-UiFocus $App $element
    Send-UiChord ([uint16]0x24) (New-UiEmptyMods)
    Start-Sleep -Milliseconds 40
    for ($step = 0; $step -lt $position; $step++) {
        Send-UiChord ([uint16]0x28) (New-UiEmptyMods)
        Start-Sleep -Milliseconds 40
    }
    $actual = Wait-UiValue $element $Value 1500
    if ($actual -cne $Value) {
        Stop-UiRun 'needs_review' ("Drop-down '{0}' ({1}) shows '{2}' after selecting '{3}'." -f $Label, $Id, $actual, $Value) @{
            label = $Label
            id = $Id
            app_value = $actual
            sent_value = $Value
        }
    }
    Write-UiLog ("selected {0} ({1}) = '{2}'" -f $Label, $Id, $Value)
}

function Set-UiCheck {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [string]$Id,
        [string]$Name,
        [string]$Type = 'CheckBox',
        [int]$Index = 1,
        [Parameter(Mandatory = $true)][bool]$Value,
        [string]$Label
    )
    Assert-UiNoSurprise $App
    $element = Find-UiControl $App -Id $Id -Name $Name -Type $Type -Index $Index
    $want = 'off'
    if ($Value) { $want = 'on' }
    $current = [string](Get-UiValue $element)
    if ($current -cne $want) {
        Set-UiFocus $App $element
        Send-UiChord ([uint16]0x20) (New-UiEmptyMods)
        Start-Sleep -Milliseconds 80
        $current = Wait-UiValue $element $want 1500
    }
    if ($current -cne $want) {
        Stop-UiRun 'needs_review' ("Check box '{0}' ({1}) is '{2}', expected '{3}'." -f $Label, $Id, $current, $want) @{
            label = $Label
            id = $Id
            app_value = $current
            sent_value = $want
        }
    }
    Write-UiLog ('check {0} ({1}) = {2}' -f $Label, $Id, $want)
}

function Invoke-UiButton {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [string]$Id,
        [string]$Name,
        [string]$Type = 'Button',
        [int]$Index = 1,
        [string]$Window = 'main',
        [string]$Label
    )
    $dialogHandle = [IntPtr]::Zero
    if ([string]::IsNullOrEmpty($Window) -or $Window -eq 'main') {
        Assert-UiNoSurprise $App
    } else {
        $dialogs = (Get-UiDialogs $App)
        if ($dialogs.Count -gt 0) { $dialogHandle = [IntPtr]$dialogs[0].Handle }
    }
    $element = Find-UiControl $App -Id $Id -Name $Name -Type $Type -Index $Index -Window $Window
    Set-UiFocus $App $element -WindowHandle $dialogHandle
    # Space, not InvokePattern.Invoke: Invoke blocks while a dialog the button opened is up.
    Send-UiChord ([uint16]0x20) (New-UiEmptyMods)
    Start-Sleep -Milliseconds 80
    $shownId = [string]$Id
    $shownName = [string]$Name
    if (-not $shownId) {
        try { $shownId = [string]$element.Current.AutomationId } catch { $shownId = '' }
    }
    if (-not $Label) {
        try { $Label = [string]$element.Current.Name } catch { $Label = '' }
    }
    Write-UiLog ('pressed {0} ({1}{2})' -f $Label, $shownId, $shownName)
}

function Test-UiTabSelected {
    param($App, $Element, [string]$Name)
    $pattern = $null
    try {
        $ok = $Element.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pattern)
        if ($ok -and $null -ne $pattern -and $pattern.Current.IsSelected) { return $true }
    } catch {}
    # Some clients misread a tab's selection. Only the selected tab's page is on screen, and a
    # WinForms page is a Pane named like its tab.
    if (-not $Name) { return $false }
    $page = Find-UiControl $App -Name $Name -Type 'Pane' -TimeoutMs 0 -Optional
    if ($null -eq $page) { return $false }
    try { return (-not [bool]$page.Current.IsOffscreen) } catch { return $false }
}

function Select-UiTab {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [string]$Id,
        [string]$Name,
        [string]$Type = 'TabItem',
        [int]$Index = 1,
        [string]$Label
    )
    Assert-UiNoSurprise $App
    if (-not $Label) { $Label = $Name }
    for ($attempt = 1; $attempt -le 2; $attempt++) {
        $element = Find-UiControl $App -Id $Id -Name $Name -Type $Type -Index $Index
        $tabName = ''
        try { $tabName = [string]$element.Current.Name } catch { $tabName = [string]$Name }
        if (Test-UiTabSelected $App $element $tabName) {
            Write-UiLog ('tab {0}' -f $Label)
            return
        }
        if (-not [ApprenticeNative]::IsForeground([IntPtr]$App.Handle)) {
            [ApprenticeNative]::Activate([IntPtr]$App.Handle)
        }
        # A click like a person's, not SelectionItemPattern.Select: the program listens for
        # the click to change pages.
        $rect = $element.Current.BoundingRectangle
        if ($rect.IsEmpty -or $rect.Width -le 0 -or $rect.Height -le 0) {
            Stop-UiRun 'error' ("The tab '{0}' is not on the screen, so it could not be clicked." -f $Label)
        }
        [ApprenticeNative]::Click([int]($rect.X + ($rect.Width / 2)), [int]($rect.Y + ($rect.Height / 2)))
        $deadline = (Get-Date).AddMilliseconds(1500)
        while ((Get-Date) -lt $deadline) {
            Start-Sleep -Milliseconds 100
            $again = Find-UiControl $App -Id $Id -Name $Name -Type $Type -Index $Index -TimeoutMs 300 -Optional
            if ($null -ne $again -and (Test-UiTabSelected $App $again $tabName)) {
                Write-UiLog ('tab {0}' -f $Label)
                return
            }
        }
    }
    Stop-UiRun 'error' ("The tab '{0}' was clicked but did not open. The screen may have changed since it was taught." -f $Label)
}

function Find-UiPopupMenu($App) {
    $condition = New-UiPropertyCondition ([System.Windows.Automation.AutomationElement]::ProcessIdProperty) ([int]$App.Id)
    $windows = [System.Windows.Automation.AutomationElement]::RootElement.FindAll(
        [System.Windows.Automation.TreeScope]::Children,
        $condition
    )
    foreach ($window in $windows) {
        if ([string]$window.Current.ClassName -eq '#32768') { return $window }
    }
    return $null
}

function Invoke-UiMenu {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [Parameter(Mandatory = $true, Position = 1)][string[]]$Path
    )
    Assert-UiNoSurprise $App
    $condition = New-UiPropertyCondition ([System.Windows.Automation.AutomationElement]::ControlTypeProperty) ([System.Windows.Automation.ControlType]::MenuItem)
    $steps = @($Path)
    for ($level = 0; $level -lt $steps.Count; $level++) {
        $wanted = [string]$steps[$level]
        $deadline = (Get-Date).AddMilliseconds(2500)
        $found = $null
        while ((Get-Date) -lt $deadline) {
            if ($level -eq 0) { $root = $App.Main } else { $root = Find-UiPopupMenu $App }
            if ($null -ne $root) {
                $items = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
                foreach ($item in $items) {
                    $itemName = [string]$item.Current.Name
                    if ($itemName -like $wanted) { $found = $item; break }
                }
            }
            if ($null -ne $found) { break }
            Start-Sleep -Milliseconds 80
        }
        if ($null -eq $found) { Stop-UiRun 'error' ("Menu item '{0}' not found." -f $wanted) }
        $rect = $found.Current.BoundingRectangle
        if ($rect.Width -le 0 -or $rect.Height -le 0) {
            Stop-UiRun 'error' ("Menu item '{0}' not found." -f $wanted)
        }
        $x = [int]($rect.X + ($rect.Width / 2))
        $y = [int]($rect.Y + ($rect.Height / 2))
        [ApprenticeNative]::Click($x, $y)
        Start-Sleep -Milliseconds 150
    }
    Write-UiLog ('menu {0}' -f ($steps -join ' > '))
}

function Set-UiAnswers {
    param($Answers)
    $script:UiAnswers = @()
    if ($null -eq $Answers) { return }
    foreach ($item in @($Answers)) {
        if ($null -eq $item) { continue }
        $match = $null
        $press = $null
        if ($item -is [System.Collections.IDictionary]) {
            if ($item.Contains('match')) { $match = $item['match'] }
            if ($item.Contains('press')) { $press = $item['press'] }
        } else {
            $matchProp = $item.PSObject.Properties['match']
            $pressProp = $item.PSObject.Properties['press']
            if ($matchProp) { $match = $matchProp.Value }
            if ($pressProp) { $press = $pressProp.Value }
        }
        if ($null -eq $match) { continue }
        $script:UiAnswers += [pscustomobject]@{ match = [string]$match; press = [string]$press }
    }
}

function Get-UiFirstLine([string]$Text) {
    $clean = ([string]$Text) -replace "`r", ''
    $parts = $clean -split "`n", 2
    return [string]$parts[0]
}

function Find-NegativeButton($Buttons) {
    foreach ($button in @($Buttons)) {
        if ($null -eq $button) { continue }
        foreach ($caption in $script:NegativeCaptions) {
            if ([string]$button.Name -eq $caption) { return $button }
        }
    }
    return $null
}

function Find-ButtonByCaption($Buttons, [string]$Caption) {
    foreach ($button in @($Buttons)) {
        if ($null -eq $button) { continue }
        if ([string]$button.Name -eq $Caption) { return $button }
    }
    return $null
}

function Wait-DialogGone($App, $Handle, [int]$TimeoutMs) {
    $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
    do {
        $still = $false
        foreach ($dialog in (Get-UiDialogs $App)) {
            if (Test-SameHandle $dialog.Handle $Handle) { $still = $true }
        }
        if (-not $still) { return $true }
        if ((Get-Date) -ge $deadline) { break }
        Start-Sleep -Milliseconds 60
    } while ((Get-Date) -lt $deadline)
    return $false
}

function Press-DialogButton($App, $Dialog, $Button) {
    if ($null -eq $Button) { return $false }
    $handle = [IntPtr]$Dialog.Handle
    if ($handle -ne [IntPtr]::Zero) { [ApprenticeNative]::Activate($handle) }
    try { $Button.Element.SetFocus() } catch {}
    Start-Sleep -Milliseconds 60
    Send-UiChord ([uint16]0x20) (New-UiEmptyMods)
    $closed = Wait-DialogGone $App $handle 3000
    $shown = [string]$Button.Name
    if (-not $shown) { $shown = [string]$Button.Id }
    Write-UiLog ("dialog '{0}' -> {1}" -f (Get-UiFirstLine $Dialog.Text), $shown)
    return $closed
}

function Resolve-UiUnknownDialog {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [Parameter(Mandatory = $true, Position = 1)]$Dialog,
        $Answers
    )
    if ($null -eq $Answers) { $Answers = $script:UiAnswers }
    $text = ([string]$Dialog.Text) -replace "`r", ''
    $shot = [string](Save-UiScreenshot)
    foreach ($answer in @($Answers)) {
        if ($null -eq $answer) { continue }
        $pattern = [string]$answer.match
        if ($pattern -and ($text -like $pattern)) {
            $button = Find-ButtonByCaption $Dialog.Buttons ([string]$answer.press)
            if ($null -ne $button) {
                [void](Press-DialogButton $App $Dialog $button)
                return 'answered'
            }
        }
    }
    $buttons = @($Dialog.Buttons)
    $names = @()
    foreach ($button in $buttons) {
        if ($null -ne $button -and $button.Name) { $names += [string]$button.Name }
    }
    if ($buttons.Count -le 1) {
        if ($buttons.Count -eq 1 -and $null -ne $buttons[0]) {
            [void](Press-DialogButton $App $Dialog $buttons[0])
        }
        Stop-UiRun 'rejected' $text @{
            dialog_title = [string]$Dialog.Title
            screenshot = $shot
        }
    }
    $negative = Find-NegativeButton $buttons
    if ($null -eq $negative) {
        Stop-UiRun 'needs_review' ("The app asked a question the script was never taught: {0}" -f $text) @{
            question = $text
            buttons = $names
            blocked = $true
            note = 'The dialog is still open in the app.'
            screenshot = $shot
            dialog_title = [string]$Dialog.Title
        }
    }
    [void](Press-DialogButton $App $Dialog $negative)
    Stop-UiRun 'needs_review' ("The app asked a question the script was never taught: {0}" -f $text) @{
        question = $text
        buttons = $names
        declined_with = [string]$negative.Name
        note = ("Answered '{0}'; nothing was saved." -f [string]$negative.Name)
        screenshot = $shot
        dialog_title = [string]$Dialog.Title
    }
}

function Assert-UiNoSurprise {
    param([Parameter(Mandatory = $true, Position = 0)]$App)
    for ($round = 0; $round -lt 4; $round++) {
        $dialogs = (Get-UiDialogs $App)
        if ($dialogs.Count -eq 0) { return }
        $result = Resolve-UiUnknownDialog $App $dialogs[0]
        if ($result -ne 'answered') { return }
    }
}

function Wait-UiDialog {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [int]$TimeoutMs = 2500
    )
    $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
    while ((Get-Date) -lt $deadline) {
        $dialogs = (Get-UiDialogs $App)
        if ($dialogs.Count -gt 0) { return $dialogs[0] }
        Start-Sleep -Milliseconds 80
    }
    return $null
}

function Close-UiDialog {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [Parameter(Mandatory = $true, Position = 1)]$Dialog,
        [string]$ButtonId,
        [string]$ButtonName
    )
    $button = $null
    if ($ButtonId) {
        foreach ($candidate in @($Dialog.Buttons)) {
            if ($null -ne $candidate -and [string]$candidate.Id -eq $ButtonId) { $button = $candidate; break }
        }
    }
    if ($null -eq $button -and $ButtonName) {
        $button = Find-ButtonByCaption $Dialog.Buttons $ButtonName
    }
    if ($null -eq $button) {
        Stop-UiRun 'needs_review' ("Dialog '{0}' has no button '{1}{2}'." -f $Dialog.Text, $ButtonId, $ButtonName) @{
            dialog_title = [string]$Dialog.Title
        }
    }
    $shown = [string]$button.Name
    if (-not $shown) { $shown = [string]$button.Id }
    $closed = Press-DialogButton $App $Dialog $button
    if (-not $closed) {
        Stop-UiRun 'error' ("Dialog '{0}' did not close after pressing '{1}'." -f $Dialog.Text, $shown)
    }
}

function Test-UiDialogMatch {
    param($Dialog, [string]$TextLike, [string]$Title)
    if ($Title -and [string]$Dialog.Title -ne $Title) { return $false }
    if ($TextLike) {
        $text = ([string]$Dialog.Text) -replace "`r", ''
        if ($text -notlike $TextLike) { return $false }
    }
    return $true
}

function Confirm-UiDialog {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [string]$Title,
        [string]$TextLike,
        [string]$ButtonId,
        [string]$ButtonName,
        [string]$Key,
        [int]$TimeoutMs = 5000
    )
    $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
    while ((Get-Date) -lt $deadline) {
        $dialogs = (Get-UiDialogs $App)
        if ($dialogs.Count -eq 0) {
            Start-Sleep -Milliseconds 80
            continue
        }
        $dialog = $dialogs[0]
        if (Test-UiDialogMatch $dialog -TextLike $TextLike -Title $Title) {
            if ($Key) {
                Send-UiKey $App $Key -WindowHandle ([IntPtr]$dialog.Handle)
                if (-not (Wait-DialogGone $App $dialog.Handle 3000)) {
                    Stop-UiRun 'error' ("Dialog '{0}' did not close after pressing '{1}'." -f $dialog.Text, $Key)
                }
                Write-UiLog ("dialog '{0}' -> {1}" -f (Get-UiFirstLine $dialog.Text), $Key)
                return
            }
            Close-UiDialog $App $dialog -ButtonId $ButtonId -ButtonName $ButtonName
            return
        }
        $answered = Resolve-UiUnknownDialog $App $dialog
        if ($answered -eq 'answered') {
            $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
            continue
        }
    }
    Stop-UiRun 'needs_review' ("Expected the app to ask '{0}' but it did not." -f $TextLike) @{
        expected_dialog = $TextLike
    }
}

function Assert-UiValue {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [string]$Id,
        [string]$Name,
        [string]$Type = 'Edit',
        [int]$Index = 1,
        [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Expected,
        [string]$Label,
        [string]$Field
    )
    Assert-UiNoSurprise $App
    $element = Find-UiControl $App -Id $Id -Name $Name -Type $Type -Index $Index
    $actual = Wait-UiValue $element $Expected 2000
    if ($actual -cne $Expected) {
        Stop-UiRun 'needs_review' ("The app shows '{0}' in '{1}' but the record says '{2}' ({3}). Nothing was saved." -f $actual, $Label, $Expected, $Field) @{
            field = $Field
            label = $Label
            app_value = $actual
            sent_value = $Expected
        }
    }
}

function Wait-UiSuccess {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [string]$Id,
        [string]$Name,
        [string]$Type,
        [int]$Index = 1,
        [Parameter(Mandatory = $true)][string]$Pattern,
        [AllowEmptyString()][string]$Before = '',
        [int]$TimeoutMs = 6000
    )
    $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
    $last = ''
    while ((Get-Date) -lt $deadline) {
        $dialogs = (Get-UiDialogs $App)
        if ($dialogs.Count -gt 0) {
            $answered = Resolve-UiUnknownDialog $App $dialogs[0]
            if ($answered -eq 'answered') {
                $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
            }
            continue
        }
        $element = Find-UiControl $App -Id $Id -Name $Name -Type $Type -Index $Index -TimeoutMs 400 -Optional
        if ($null -ne $element) {
            try { $last = [string](Get-UiValue $element) } catch { $last = '' }
            $clean = $last -replace "`r", ''
            $beforeClean = ([string]$Before) -replace "`r", ''
            if ($clean -cne $beforeClean -and $clean -match $Pattern) {
                $reference = ''
                if ($Matches.Count -gt 1) { $reference = [string]$Matches[1] }
                Stop-UiRun 'ok' $clean @{
                    reference = $reference
                    confirmation = $clean
                }
            }
        }
        Start-Sleep -Milliseconds 80
    }
    Stop-UiRun 'needs_review' ("The app did not confirm the record. It shows: '{0}'" -f ($last -replace "`r", '')) @{
        status_text = ($last -replace "`r", '')
    }
}

function Wait-UiQuiet {
    param(
        [Parameter(Mandatory = $true, Position = 0)]$App,
        [int]$Ms = 1200
    )
    $deadline = (Get-Date).AddMilliseconds($Ms)
    while ((Get-Date) -lt $deadline) {
        Assert-UiNoSurprise $App
        $left = ($deadline - (Get-Date)).TotalMilliseconds
        if ($left -le 0) { break }
        $pause = 100
        if ($left -lt $pause) { $pause = [int]$left }
        if ($pause -gt 0) { Start-Sleep -Milliseconds $pause }
    }
    Stop-UiRun 'ok' 'Completed. No confirmation message was part of the taught task.' @{
        reference = ''
    }
}

function Clear-UiDialogs {
    param([Parameter(Mandatory = $true, Position = 0)]$App)
    for ($round = 0; $round -lt 3; $round++) {
        $dialogs = (Get-UiDialogs $App)
        if ($dialogs.Count -eq 0) { return }
        $dialog = $dialogs[0]
        $buttons = @($dialog.Buttons)
        if ($buttons.Count -le 1) {
            if ($buttons.Count -eq 1 -and $null -ne $buttons[0]) {
                [void](Press-DialogButton $App $dialog $buttons[0])
            } else {
                break
            }
        } else {
            $negative = Find-NegativeButton $buttons
            if ($null -eq $negative) { break }
            [void](Press-DialogButton $App $dialog $negative)
        }
        Start-Sleep -Milliseconds 200
    }
    $left = (Get-UiDialogs $App)
    if ($left.Count -gt 0) {
        $shot = [string](Save-UiScreenshot)
        Stop-UiRun 'needs_review' 'The app is showing a dialog from earlier that the script cannot dismiss safely.' @{
            blocked = $true
            screenshot = $shot
            dialog_title = [string]$left[0].Title
        }
    }
}

Export-ModuleMember -Function *-Ui*, Connect-LegacyApp
