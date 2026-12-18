<#
.SYNOPSIS
  Start the One Cent hub on this laptop's private network address so a second laptop can join.

.EXAMPLE
  .\scripts\start-host.ps1
  .\scripts\start-host.ps1 -Ip 192.168.1.20 -Port 8000
#>
param(
    [string]$Ip = "",
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Test-Private([string]$a) {
    return ($a -like "192.168.*") -or ($a -like "10.*") -or ($a -match '^172\.(1[6-9]|2[0-9]|3[01])\.')
}

if (-not $Ip) {
    $addrs = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
        Select-Object -ExpandProperty IPAddress)
    $private = @($addrs | Where-Object { Test-Private $_ })
    $ranked = @($private | Where-Object { $_ -like "192.168.*" }) +
              @($private | Where-Object { $_ -match '^172\.' }) +
              @($private | Where-Object { $_ -like "10.*" })
    if ($ranked.Count -eq 0) {
        Write-Host "No private IPv4 address found. Join a Wi-Fi or hotspot, or pass -Ip <address>." -ForegroundColor Red
        exit 1
    }
    $Ip = $ranked[0]
    if ($ranked.Count -gt 1) {
        Write-Host "Private addresses on this machine: $($ranked -join ', ')  (using $Ip; pass -Ip to choose)" -ForegroundColor DarkGray
    }
}
if ($Ip -eq "0.0.0.0") {
    Write-Host "Refusing to bind to 0.0.0.0. Pass one private address with -Ip." -ForegroundColor Red
    exit 1
}

if (-not $env:ONE_CENT_BRIDGE_TOKEN) {
    $bytes = New-Object byte[] 18
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $env:ONE_CENT_BRIDGE_TOKEN = [Convert]::ToBase64String($bytes).Replace("+", "-").Replace("/", "_").TrimEnd("=")
}
$token = $env:ONE_CENT_BRIDGE_TOKEN
$base = "http://${Ip}:$Port"

Write-Host ""
Write-Host "One Cent hub" -ForegroundColor Yellow
Write-Host "  Join page (open on any laptop):  $base/join"
Write-Host "  Laptop A, Maya (PM):             $base/project?as=maya"
Write-Host "  Laptop B, Jonas (developer):     $base/project?as=jonas"
Write-Host "  Clara (client):                  $base/project?as=clara"
Write-Host ""
Write-Host "Bridge for Jonas (Claude Code), on his laptop:" -ForegroundColor Yellow
Write-Host "  python -m bridge --server $base --token $token --as jonas --agent claude-code --repo <path to your clone>"
Write-Host "Bridge for Lena (Grok Build), on her laptop:" -ForegroundColor Yellow
Write-Host "  python -m bridge --server $base --token $token --as lena --agent grok-build --repo <path to your clone>"
Write-Host ""
Write-Host "WARNING: private network only. There is no sign-in; anyone who reaches $base can act as anyone." -ForegroundColor Red
Write-Host "If the other laptop cannot connect, allow Python through Windows Firewall for private networks." -ForegroundColor DarkGray
Write-Host ""

python -m uvicorn app.server:app --host $Ip --port $Port
