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

function Invoke-WorkerLaunch($CommandArgs) {
    $name = 'FibuEingang'
    $exe = Join-Path $script:Root 'guest\dist\FibuEingang.exe'
    if (Get-GuestFlag $CommandArgs 'reset') {
        Get-Process -Name $name -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 400
        Start-Process -FilePath $exe -ArgumentList '/reset' | Out-Null
    } else {
        $running = Get-AppWithWindow $name
        if ($null -ne $running) {
            [ApprenticeNative]::Activate([IntPtr]$running.MainWindowHandle)
        } else {
            Start-Process -FilePath $exe | Out-Null
        }
    }
    $proc = Wait-AppWindow $name 15000
    if ($null -eq $proc) { throw "App 'FibuEingang' did not show a window." }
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

function Invoke-WorkerUpdate {
    Get-Process -Name 'FibuEingang', 'ApprenticeRecorder' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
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
        'record_start' { throw 'Not built yet.' }
        'record_stop' { throw 'Not built yet.' }
        'inspect' { throw 'Not built yet.' }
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
