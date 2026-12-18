<#
.SYNOPSIS
  Connect this laptop's coding agent to a One Cent hub running on another laptop.

.EXAMPLE
  .\scripts\join-laptop.ps1 -Server http://192.168.1.20:8000 -Token <t> -As jonas -Agent claude-code -Repo C:\code\shop
#>
param(
    [Parameter(Mandatory = $true)][string]$Server,
    [Parameter(Mandatory = $true)][string]$Token,
    [Parameter(Mandatory = $true)][string]$As,
    [Parameter(Mandatory = $true)][ValidateSet("claude-code", "grok-build", "fake")][string]$Agent,
    [Parameter(Mandatory = $true)][string]$Repo
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$Server = $Server.TrimEnd("/")
$ok = $true

function Test-Tool([string]$name, [string]$hint) {
    if (Get-Command $name -ErrorAction SilentlyContinue) {
        Write-Host "  ok    $name" -ForegroundColor Green
        return $true
    }
    Write-Host "  MISS  $name  ($hint)" -ForegroundColor Red
    return $false
}

Write-Host "Checking this laptop" -ForegroundColor Yellow
if (-not (Test-Tool "python" "install Python 3.11+ and add it to PATH")) { $ok = $false }
if (-not (Test-Tool "git" "install Git for Windows")) { $ok = $false }
switch ($Agent) {
    "claude-code" { if (-not (Test-Tool "claude" "install Claude Code and sign in once")) { $ok = $false } }
    "grok-build"  { if (-not (Test-Tool "grok" "install the Grok CLI and sign in once")) { $ok = $false } }
}
if (-not (Test-Path (Join-Path $Repo ".git"))) {
    Write-Host "  MISS  repo  ($Repo is not a git clone)" -ForegroundColor Red
    $ok = $false
} else {
    Write-Host "  ok    repo  $Repo" -ForegroundColor Green
}

Write-Host "Checking the hub at $Server" -ForegroundColor Yellow
try {
    $null = Invoke-RestMethod -Uri "$Server/api/hub/state" -TimeoutSec 5
    Write-Host "  ok    hub answers" -ForegroundColor Green
} catch {
    Write-Host "  MISS  hub does not answer: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "        Same Wi-Fi? Host started with scripts\start-host.ps1? Firewall allows Python on private networks?" -ForegroundColor DarkGray
    $ok = $false
}

if (-not $ok) {
    Write-Host "Fix the items above, then run this again." -ForegroundColor Red
    exit 1
}

Write-Host "Starting the bridge as $As with $Agent. Leave this window open; Ctrl+C to stop." -ForegroundColor Yellow
python -m bridge --server $Server --token $Token --as $As --agent $Agent --repo $Repo
