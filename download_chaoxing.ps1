param(
    [string]$Proxy = "http://127.0.0.1:10808",
    [string]$Version = "v3.1.4"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$zip = Join-Path $env:TEMP "chaoxing-$Version.zip"
$tmp = Join-Path $env:TEMP "chaoxing-$Version"

if (Test-Path $tmp) {
    Remove-Item $tmp -Recurse -Force
}

$url = "https://github.com/Samueli924/chaoxing/releases/download/$Version/chaoxing.zip"
Write-Host "Downloading $url"

if ($Proxy) {
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing -Proxy $Proxy
} else {
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
}

Expand-Archive -Path $zip -DestinationPath $tmp -Force
Copy-Item (Join-Path $tmp "chaoxing.exe") (Join-Path $root "chaoxing.exe") -Force
Remove-Item $zip, $tmp -Recurse -Force

Write-Host "chaoxing.exe is ready in $root"
