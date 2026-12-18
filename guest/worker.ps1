# Long-polls the host and runs one command at a time on the interactive desktop.
# Windows PowerShell 5.1, ASCII only. The token stays in the request header and is never printed.
param(
    [Parameter(Mandatory = $true)][string]$HostUrl,
    [Parameter(Mandatory = $true)][string]$Token,
    [string]$Root = 'C:\apprentice'
)

$ErrorActionPreference = 'Stop'
$script:HostUrl = $HostUrl.TrimEnd('/')
$script:Token = $Token
$script:Root = $Root
$script:BootId = [guid]::NewGuid().ToString()
$script:RestartAfterResult = $false
$script:SaidConnected = $false
$script:SaidUnreachable = $false

try { $Host.UI.RawUI.WindowTitle = 'Apprentice worker' } catch {}

$jobDir = Join-Path $script:Root 'var\jobs'
if (-not (Test-Path -LiteralPath $jobDir)) {
    New-Item -ItemType Directory -Force -Path $jobDir | Out-Null
}

$modulePath = Join-Path $script:Root 'guest\LegacyUI.psm1'
Import-Module -Name $modulePath -Force

function New-GuestClient {
    $client = New-Object System.Net.WebClient
    # Without UTF-8 the host rejects the body as non-JSON (it arrives as ANSI).
    $client.Encoding = [System.Text.Encoding]::UTF8
    $client.Proxy = $null
    $client.Headers['X-Apprentice-Token'] = $script:Token
    return $client
}

function Get-GuestArg($CommandArgs, [string]$Name) {
    if ($null -eq $CommandArgs) { return $null }
    if ($CommandArgs -is [System.Collections.IDictionary]) {
        if ($CommandArgs.Contains($Name)) { return $CommandArgs[$Name] }
        return $null
    }
    $prop = $CommandArgs.PSObject.Properties[$Name]
    if ($null -eq $prop) { return $null }
    return $prop.Value
}

function Get-GuestFlag($CommandArgs, [string]$Name) {
    # ConvertFrom-Json turns a missing member into $null. A missing flag is false.
    $value = Get-GuestArg $CommandArgs $Name
    if ($null -eq $value) { return $false }
    if ($value -is [bool]) { return $value }
    if ($value -is [string]) {
        if ($value -eq 'true') { return $true }
        return $false
    }
    return [bool]$value
}

function Resolve-GuestPath([string]$Relative) {
    if ([string]::IsNullOrWhiteSpace($Relative)) { throw 'A path is required.' }
    $text = [string]$Relative
    if ($text.Contains('..')) { throw ("Refused path '{0}'." -f $text) }
    if ([IO.Path]::IsPathRooted($text)) { throw ("Refused path '{0}'." -f $text) }
    $full = [IO.Path]::GetFullPath((Join-Path $script:Root $text))
    $rootFull = [IO.Path]::GetFullPath($script:Root)
    if (-not $rootFull.EndsWith('\')) { $rootFull = $rootFull + '\' }
    if (-not $full.StartsWith($rootFull, [StringComparison]::OrdinalIgnoreCase)) {
        throw ("Refused path '{0}'." -f $text)
    }
    return $full
}

function Send-GuestResult {
    param(
        [string]$Id,
        [bool]$Ok,
        $Result,
        [string]$ErrorText,
        [string]$Detail
    )
    if ($Ok) {
        if ($null -eq $Result) { $Result = @{} }
        $body = [pscustomobject]@{
            id = $Id
            ok = $true
            result = $Result
        }
    } elseif ($Detail) {
        if (-not $ErrorText) { $ErrorText = 'guest command failed' }
        $body = [pscustomobject]@{
            id = $Id
            ok = $false
            error = $ErrorText
            detail = $Detail
        }
    } else {
        if (-not $ErrorText) { $ErrorText = 'guest command failed' }
        $body = [pscustomobject]@{
            id = $Id
            ok = $false
            error = $ErrorText
        }
    }
    $json = ConvertTo-Json -InputObject $body -Depth 12 -Compress
    $client = New-GuestClient
    $client.Headers['Content-Type'] = 'application/json; charset=utf-8'
    [void]$client.UploadString(('{0}/guest/result' -f $script:HostUrl), $json)
}

function Send-GuestBlob([string]$Name, [string]$Path) {
    $bytes = [IO.File]::ReadAllBytes($Path)
    $client = New-GuestClient
    $client.Headers['Content-Type'] = 'application/octet-stream'
    [void]$client.UploadData(('{0}/guest/blob/{1}' -f $script:HostUrl, $Name), 'POST', $bytes)
}

function Receive-GuestPoll {
    $client = New-GuestClient
    $boot = [uri]::EscapeDataString($script:BootId)
    $url = '{0}/guest/poll?wait=20&boot={1}' -f $script:HostUrl, $boot
    try {
        return [string]$client.DownloadString($url)
    } catch [System.Net.WebException] {
        $response = $_.Exception.Response
        if ($null -eq $response) { throw }
        $code = [int]$response.StatusCode
        $response.Close()
        if ($code -eq 204) { return '' }
        throw
    }
}

function Get-AppWithWindow([string]$Name) {
    $procs = @(Get-Process -Name $Name -ErrorAction SilentlyContinue)
    foreach ($proc in $procs) {
        if ($proc.MainWindowHandle -ne [IntPtr]::Zero) { return $proc }
    }
    return $null
}

function Wait-AppWindow([string]$Name, [int]$TimeoutMs) {
    $deadline = (Get-Date).AddMilliseconds($TimeoutMs)
    while ((Get-Date) -lt $deadline) {
        $proc = Get-AppWithWindow $Name
        if ($null -ne $proc) { return $proc }
        Start-Sleep -Milliseconds 200
    }
    return $null
}

function Invoke-WorkerPing {
    $caption = ''
    try { $caption = [string](Get-CimInstance -ClassName Win32_OperatingSystem).Caption } catch { $caption = '' }
    $sessionId = 0
    try { $sessionId = [int](Get-Process -Id $PID).SessionId } catch { $sessionId = 0 }
    return [pscustomobject]@{
        pong = $true
        user = [string]$env:USERNAME
        computer = [string]$env:COMPUTERNAME
        powershell = [string]$PSVersionTable.PSVersion.ToString()
        arch = [string]$env:PROCESSOR_ARCHITECTURE
        session = $sessionId
        interactive = [bool][Environment]::UserInteractive
        os = $caption
    }
}

function Invoke-WorkerPutFile($CommandArgs) {
    $full = Resolve-GuestPath (Get-GuestArg $CommandArgs 'path')
    $content = Get-GuestArg $CommandArgs 'content'
    if ($null -eq $content) { $content = '' }
    $parent = [IO.Path]::GetDirectoryName($full)
    if ($parent -and -not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }
    $utf8 = New-Object System.Text.UTF8Encoding (Get-GuestFlag $CommandArgs 'bom')
    [IO.File]::WriteAllText($full, [string]$content, $utf8)
    $moduleFull = [IO.Path]::GetFullPath((Join-Path $script:Root 'guest\LegacyUI.psm1'))
    if ($full -eq $moduleFull) {
        Import-Module -Name $moduleFull -Force
    }
    return @{}
}

function Get-LaunchArgs($CommandArgs, [bool]$Reset) {
    # A host that sends no list starts FibuEingang the way it always did.
    $given = Get-GuestArg $CommandArgs 'args'
    if ($null -eq $given) {
        if ($Reset) { return , @('/reset') }
        return , @()
    }
    $list = @()
    foreach ($one in @($given)) {
        $text = [string]$one
        if ($text -notmatch '^/[A-Za-z0-9:_-]+$') { throw ("Refused start argument '{0}'." -f $text) }
        $list += $text
    }
    return , $list
}

function Start-AppProcess([string]$Exe, [string[]]$Arguments) {
    # Start-Process refuses an empty -ArgumentList.
    if ($Arguments.Count -gt 0) {
        Start-Process -FilePath $Exe -ArgumentList $Arguments | Out-Null
    } else {
        Start-Process -FilePath $Exe | Out-Null
    }
}

function Invoke-WorkerLaunch($CommandArgs) {
    $name = [string](Get-GuestArg $CommandArgs 'process')
    if ([string]::IsNullOrWhiteSpace($name)) { $name = 'FibuEingang' }
    $relative = [string](Get-GuestArg $CommandArgs 'exe')
    if ([string]::IsNullOrWhiteSpace($relative)) { $relative = 'dist\FibuEingang.exe' }
    $exe = Resolve-GuestPath ('guest\' + $relative)
    if (-not (Test-Path -LiteralPath $exe)) {
        throw ("The application file '{0}' is not on Windows. Run make build and make guest-update." -f $relative)
    }
    $reset = Get-GuestFlag $CommandArgs 'reset'
    $startArgs = Get-LaunchArgs $CommandArgs $reset
    if ($reset) {
        Get-Process -Name $name -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 400
        Start-AppProcess $exe $startArgs
    } else {
        $running = Get-AppWithWindow $name
        if ($null -ne $running) {
            [ApprenticeNative]::Activate([IntPtr]$running.MainWindowHandle)
        } else {
            Start-AppProcess $exe $startArgs
        }
    }
    # A slow start with an MDI main window takes a few seconds before it shows.
    $proc = Wait-AppWindow $name 20000
    if ($null -eq $proc) { throw ("App '{0}' did not show a window." -f $name) }
    [ApprenticeNative]::Activate([IntPtr]$proc.MainWindowHandle)
    $proc.Refresh()
    return [pscustomobject]@{
        pid = [int]$proc.Id
        title = [string]$proc.MainWindowTitle
    }
}

function Invoke-WorkerClose($CommandArgs) {
    $name = [string](Get-GuestArg $CommandArgs 'process')
    if ([string]::IsNullOrWhiteSpace($name)) { $name = 'FibuEingang' }
    Get-Process -Name $name -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    return [pscustomobject]@{ closed = $true }
}

function Invoke-WorkerShot([string]$CommandId) {
    $path = [string](Save-UiScreenshot)
    if (-not $path -or -not (Test-Path -LiteralPath $path)) {
        throw 'The screenshot could not be taken.'
    }
    $name = 'shot-{0}.png' -f $CommandId
    Send-GuestBlob $name $path
    Remove-Item -LiteralPath $path -Force
    return [pscustomobject]@{ blob = $name }
}

function Invoke-WorkerScript($CommandArgs, [string]$CommandId) {
    $full = Resolve-GuestPath (Get-GuestArg $CommandArgs 'script')
    $payload = Get-GuestArg $CommandArgs 'record_json'
    if ($null -eq $payload) { $payload = '' }
    if ($payload -isnot [string]) {
        $payload = ConvertTo-Json -InputObject $payload -Depth 8 -Compress
    }
    $dir = Join-Path $script:Root 'var\jobs'
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
    $recordPath = Join-Path $dir ($CommandId + '.record.json')
    $resultPath = Join-Path $dir ($CommandId + '.result.json')
    $utf8 = New-Object System.Text.UTF8Encoding $false
    [IO.File]::WriteAllText($recordPath, [string]$payload, $utf8)
    if (Test-Path -LiteralPath $resultPath) { Remove-Item -LiteralPath $resultPath -Force }
    try {
        # & so `exit` inside the script ends the script. A scriptblock would end this process.
        & $full -RecordPath $recordPath -ResultPath $resultPath | Out-Null
    } catch {
        if (-not (Test-Path -LiteralPath $resultPath)) { throw }
    }
    if (-not (Test-Path -LiteralPath $resultPath)) { throw 'Script wrote no result.' }
    # Get-Content attaches note properties, and ConvertTo-Json then emits an object.
    $jsonText = [IO.File]::ReadAllText($resultPath)
    $blob = ''
    $parsed = $jsonText | ConvertFrom-Json
    $shot = ''
    if ($parsed -and $parsed.PSObject.Properties['screenshot']) {
        $shot = [string]$parsed.screenshot
    }
    if ($shot -and (Test-Path -LiteralPath $shot)) {
        $blob = 'shot-{0}.png' -f $CommandId
        Send-GuestBlob $blob $shot
        Remove-Item -LiteralPath $shot -Force
    }
    return [pscustomobject]@{
        json = $jsonText
        screenshot_blob = $blob
    }
}

function Get-RecorderExe {
    $exe = Join-Path $script:Root 'guest\dist\ApprenticeRecorder.exe'
    if (-not (Test-Path -LiteralPath $exe)) {
        throw 'The recorder is not installed on Windows. Run make build and make guest-update on the host.'
    }
    return $exe
}

function Get-RecorderProcessName($CommandArgs) {
    $name = [string](Get-GuestArg $CommandArgs 'process')
    if ([string]::IsNullOrWhiteSpace($name)) { $name = 'FibuEingang' }
    return $name
}

function Get-RecorderExitText([int]$Code, [string]$Name) {
    if ($Code -eq 3) { return ("The application '{0}' is not running or shows no window." -f $Name) }
    if ($Code -eq 2) { return 'The recorder did not understand its command line.' }
    return ('The recorder stopped with exit code {0}.' -f $Code)
}

function Invoke-WorkerRecordStart($CommandArgs) {
    $exe = Get-RecorderExe
    $name = Get-RecorderProcessName $CommandArgs
    $max = Get-GuestArg $CommandArgs 'max_seconds'
    if ($null -eq $max) { $max = 900 }
    Get-Process -Name 'ApprenticeRecorder' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    $varDir = Join-Path $script:Root 'var'
    if (-not (Test-Path -LiteralPath $varDir)) {
        New-Item -ItemType Directory -Force -Path $varDir | Out-Null
    }
    $out = Join-Path $varDir 'trace.json'
    $stop = Join-Path $varDir 'stop.flag'
    $ready = $out + '.ready'
    foreach ($old in @($out, $stop, $ready)) {
        if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force }
    }
    $argLine = 'record --process "{0}" --out "{1}" --stop "{2}" --max-seconds {3}' -f $name, $out, $stop, [int]$max
    $proc = Start-Process -FilePath $exe -ArgumentList $argLine -WindowStyle Hidden -PassThru
    # The initial look at the screen takes a moment; the recorder writes .ready once its
    # hooks are in place, and only then may the person start.
    $deadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $deadline) {
        if (Test-Path -LiteralPath $ready) {
            return [pscustomobject]@{ recording = $true; pid = [int]$proc.Id }
        }
        if ($proc.HasExited) { throw (Get-RecorderExitText ([int]$proc.ExitCode) $name) }
        Start-Sleep -Milliseconds 100
    }
    Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
    throw 'The recorder did not get ready within 20 seconds.'
}

function Invoke-WorkerRecordStop($CommandArgs, [string]$CommandId) {
    $varDir = Join-Path $script:Root 'var'
    $out = Join-Path $varDir 'trace.json'
    $stop = Join-Path $varDir 'stop.flag'
    $procs = @(Get-Process -Name 'ApprenticeRecorder' -ErrorAction SilentlyContinue)
    if ($procs.Count -eq 0) {
        if (-not (Test-Path -LiteralPath $out)) { throw 'No recording is running.' }
    } else {
        $utf8 = New-Object System.Text.UTF8Encoding $false
        [IO.File]::WriteAllText($stop, 'stop', $utf8)
        # A trace is written after a final look at the screen; 30 s stays inside the host's 40 s.
        $deadline = (Get-Date).AddSeconds(30)
        while ((Get-Date) -lt $deadline) {
            $running = @(Get-Process -Name 'ApprenticeRecorder' -ErrorAction SilentlyContinue)
            if ($running.Count -eq 0) { break }
            Start-Sleep -Milliseconds 100
        }
        $left = @(Get-Process -Name 'ApprenticeRecorder' -ErrorAction SilentlyContinue)
        if ($left.Count -gt 0) {
            $left | Stop-Process -Force -ErrorAction SilentlyContinue
            throw 'The recorder did not finish within 30 seconds; the demonstration was not saved.'
        }
    }
    if (-not (Test-Path -LiteralPath $out)) { throw 'The recorder ended without writing a trace.' }
    if (Get-GuestFlag $CommandArgs 'cancelled') {
        Remove-Item -LiteralPath $out -Force
        return [pscustomobject]@{ cancelled = $true }
    }
    $name = 'trace-{0}.json' -f $CommandId
    Send-GuestBlob $name $out
    return [pscustomobject]@{ blob = $name }
}

function Invoke-WorkerInspect($CommandArgs, [string]$CommandId) {
    $exe = Get-RecorderExe
    $name = Get-RecorderProcessName $CommandArgs
    $varDir = Join-Path $script:Root 'var'
    if (-not (Test-Path -LiteralPath $varDir)) {
        New-Item -ItemType Directory -Force -Path $varDir | Out-Null
    }
    $out = Join-Path $varDir 'inspect.json'
    if (Test-Path -LiteralPath $out) { Remove-Item -LiteralPath $out -Force }
    $argLine = 'inspect --process "{0}" --out "{1}"' -f $name, $out
    $proc = Start-Process -FilePath $exe -ArgumentList $argLine -WindowStyle Hidden -PassThru -Wait
    if ($proc.ExitCode -ne 0) { throw (Get-RecorderExitText ([int]$proc.ExitCode) $name) }
    if (-not (Test-Path -LiteralPath $out)) { throw 'The recorder wrote no snapshot.' }
    $blob = 'inspect-{0}.json' -f $CommandId
    Send-GuestBlob $blob $out
    return [pscustomobject]@{ blob = $blob }
}

function Invoke-WorkerUpdate {
    Get-Process -Name 'FibuEingang', 'AcmeBM2003', 'ApprenticeRecorder' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 600
    $zip = Join-Path $script:Root 'bundle.zip'
    $client = New-GuestClient
    $client.DownloadFile(('{0}/guest/bundle.zip' -f $script:HostUrl), $zip)
    # 5.1 Expand-Archive only accepts a .zip name, and it cannot replace a running executable.
    Expand-Archive -Force -Path $zip -DestinationPath $script:Root
    $bytes = [long](Get-Item -LiteralPath $zip).Length
    # The loop posts this result, then exits 42 so the launcher starts a new process.
    $script:RestartAfterResult = $true
    return [pscustomobject]@{
        updated = $true
        bytes = $bytes
    }
}

function Get-CommandErrorText($ErrorRecord) {
    $ex = $ErrorRecord.Exception
    $message = ''
    while ($null -ne $ex) {
        if ($ex -is [ApprenticeStop] -and $ex.Message) { return [string]$ex.Message }
        if ($ex.Message) { $message = [string]$ex.Message }
        $ex = $ex.InnerException
    }
    if ($message) { return $message }
    return [string]$ErrorRecord
}

function Invoke-WorkerExec($CommandArgs) {
    $command = Get-GuestArg $CommandArgs 'command'
    if ($null -eq $command) { $command = '' }
    $text = ''
    try {
        # In-process, so this worker's functions and the UI module are visible.
        # exit here ends the worker; that is why run_script uses & on a file instead.
        $block = [scriptblock]::Create([string]$command)
        $collected = & $block *>&1
        $text = [string]($collected | Out-String -Width 250)
    } catch {
        $text = "ERROR: $(Get-CommandErrorText $_)`n$($_.ScriptStackTrace)"
    }
    return [pscustomobject]@{ output = [string]$text }
}

function Invoke-WorkerCommand {
    param(
        [Parameter(Mandatory = $true, Position = 0)][string]$Kind,
        [Parameter(Position = 1)]$CommandArgs,
        [string]$CommandId
    )
    if (-not $CommandId) {
        $CommandId = [guid]::NewGuid().ToString('N').Substring(0, 12)
    }
    switch ($Kind) {
        'ping' { return (Invoke-WorkerPing) }
        'put_file' { return (Invoke-WorkerPutFile $CommandArgs) }
        'launch_app' { return (Invoke-WorkerLaunch $CommandArgs) }
        'close_app' { return (Invoke-WorkerClose $CommandArgs) }
        'screenshot' { return (Invoke-WorkerShot $CommandId) }
        'run_script' { return (Invoke-WorkerScript $CommandArgs $CommandId) }
        'update' { return (Invoke-WorkerUpdate) }
        'exec' { return (Invoke-WorkerExec $CommandArgs) }
        'record_start' { return (Invoke-WorkerRecordStart $CommandArgs) }
        'record_stop' { return (Invoke-WorkerRecordStop $CommandArgs $CommandId) }
        'inspect' { return (Invoke-WorkerInspect $CommandArgs $CommandId) }
        default { throw ("Unknown command '{0}'." -f $Kind) }
    }
}

while ($true) {
    $raw = $null
    try {
        $raw = Receive-GuestPoll
        $script:SaidUnreachable = $false
        if (-not $script:SaidConnected) {
            Write-Output 'connected to host'
            $script:SaidConnected = $true
        }
    } catch {
        if (-not $script:SaidUnreachable) {
            Write-Output 'host unreachable'
            $script:SaidUnreachable = $true
        }
        $script:SaidConnected = $false
        Start-Sleep -Seconds 2
        continue
    }
    if ([string]::IsNullOrWhiteSpace($raw)) { continue }
    $command = $raw | ConvertFrom-Json
    $commandId = [string]$command.id
    $kind = [string]$command.type
    if ($kind -eq 'shutdown') {
        try { Send-GuestResult -Id $commandId -Ok $true -Result ([pscustomobject]@{ bye = $true }) } catch {}
        exit 0
    }
    $ok = $true
    $result = $null
    $errorText = $null
    $detail = $null
    try {
        $result = Invoke-WorkerCommand -Kind $kind -CommandArgs $command.args -CommandId $commandId
        if ($null -eq $result) { $result = @{} }
    } catch {
        $ok = $false
        $errorText = Get-CommandErrorText $_
        $detail = [string]$_.ScriptStackTrace
    }
    try {
        if ($ok) {
            Send-GuestResult -Id $commandId -Ok $true -Result $result
        } else {
            Send-GuestResult -Id $commandId -Ok $false -ErrorText $errorText -Detail $detail
        }
    } catch {
        Write-Output ('result post failed: ' + $_.Exception.Message)
    }
    if ($script:RestartAfterResult) {
        Write-Output 'worker restarting to load the new files'
        exit 42
    }
}
