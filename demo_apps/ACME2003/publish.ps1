# Builds the self-contained single-file exes: dist\win-x64 and dist\win-arm64.
# Needs the .NET 8 SDK:  winget install Microsoft.DotNet.SDK.8
$ErrorActionPreference = 'Stop'
$dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
$dotnet = if ($dotnet) { $dotnet.Source } else { "$env:ProgramFiles\dotnet\dotnet.exe" }
foreach ($rid in 'win-x64', 'win-arm64') {
    & $dotnet publish "$PSScriptRoot\src\AcmeBM2003.csproj" -c Release -r $rid -o "$PSScriptRoot\dist\$rid" --nologo -v q
    if ($LASTEXITCODE -ne 0) { throw "Publish failed for $rid" }
}
Get-ChildItem "$PSScriptRoot\dist" -Recurse -File | Select-Object FullName, @{ n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } }
