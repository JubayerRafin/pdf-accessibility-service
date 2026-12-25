# Runs the fix engine on this computer. See docs/run-on-your-pc.md.
#   deploy\pc.cmd start | stop | status | client "Name" | review | clean | logs
# Plain ASCII on purpose: Windows PowerShell 5.1 misreads anything else without a BOM.
param(
    [Parameter(Position = 0)][string]$Command = "help",
    [Parameter(Position = 1)][string]$Name = ""
)
$ErrorActionPreference = "Stop"
$envFile = Join-Path $PSScriptRoot ".env"
$service = Join-Path $PSScriptRoot "../apps/web/src/content/service.ts"

function New-Secret([int]$Bytes) {
    $b = New-Object byte[] $Bytes
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($b) } finally { $rng.Dispose() }
    -join ($b | ForEach-Object { $_.ToString("x2") })
}

function Get-Setting([string]$Key) {
    foreach ($line in [IO.File]::ReadAllLines($envFile)) {
        if ($line -match "^\s*$Key\s*=(.*)$") { return $Matches[1].Trim().Trim('"') }
    }
    return ""
}

function Initialize-Settings {
    if (Test-Path $envFile) { return }
    $lines = @(
        "# Private settings for this computer. Never share or commit this file."
        "SITE_DOMAIN=localhost"
        "PUBLIC_URL=http://localhost:8000"
        "POSTGRES_PASSWORD=$(New-Secret 24)"
        "A11Y_SIGNING_SECRET=$(New-Secret 32)"
        "A11Y_REVIEWER_TOKEN=$(New-Secret 24)"
        "RETENTION_DAYS=7"
        ""
        "# Optional: paste a Claude API key after the = to have picture descriptions drafted."
        "# First set AI_DRAFTS to true in apps/web/src/content/service.ts and publish the website."
        "ANTHROPIC_API_KEY="
        "CLAUDE_MAX_USD_PER_FILE=1.00"
        "CLAUDE_MAX_USD_PER_DAY=5.00"
    )
    [IO.File]::WriteAllText($envFile, ($lines -join "`n") + "`n", (New-Object Text.UTF8Encoding($false)))
    Write-Host "Made deploy/.env with new random passwords."
}

function Invoke-Stack([string[]]$Arguments) {
    $all = @("compose", "-p", "readable-pdfs", "-f", (Join-Path $PSScriptRoot "compose.yaml"),
        "-f", (Join-Path $PSScriptRoot "pc.compose.yaml"), "--env-file", $envFile) + $Arguments
    & docker @all
    if ($LASTEXITCODE -ne 0) { throw "Docker reported a problem (see above)." }
}

function Assert-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw "Docker Desktop is not installed yet. Follow steps 1 and 2 in docs/run-on-your-pc.md."
    }
    & docker version --format "Docker {{.Server.Version}} is running."
    if ($LASTEXITCODE -ne 0) { throw "Docker Desktop is not running. Open it, wait a minute, try again." }
}

switch ($Command) {
    "setup" { Initialize-Settings }
    "start" {
        Initialize-Settings
        $services = @("postgres", "redis", "api", "worker", "janitor", "web")
        $env:CLAUDE_PROXY = ""
        if (Get-Setting "ANTHROPIC_API_KEY") {
            if (-not (Select-String -Path $service -Pattern "AI_DRAFTS: boolean = true" -Quiet)) {
                throw "deploy/.env has an API key, but the privacy policy says files are not sent to an AI company. Set AI_DRAFTS to true in apps/web/src/content/service.ts and publish the website first."
            }
            # the worker has no internet; this proxy reaches api.anthropic.com and nothing else
            $env:CLAUDE_PROXY = "http://egress:3128"
            $services += "egress"
        }
        Assert-Docker
        Invoke-Stack (@("up", "-d", "--build", "--wait") + $services)
        Write-Host ""
        Write-Host "Ready. Add files: http://localhost:3000/upload   Review: http://localhost:3000/review"
    }
    "stop" {
        Assert-Docker
        # every service, the optional ones too; as an argument PowerShell on Linux turns * into file names
        $env:COMPOSE_PROFILES = "*"
        Invoke-Stack @("stop")
    }
    "status" { Assert-Docker; Invoke-Stack @("ps") }
    "logs" { Assert-Docker; Invoke-Stack @("logs", "--tail", "100") }
    "client" {
        if (-not $Name) { throw 'Give the client a name: deploy\pc.cmd client "Riverside Library"' }
        Assert-Docker
        Invoke-Stack @("exec", "-T", "api", "/app/.venv/bin/a11y-engine", "pilot", "add", $Name)
        Write-Host ""
        Write-Host "Keep this link for yourself. It opens only on this computer."
    }
    "review" {
        if (-not (Test-Path $envFile)) { throw "Run deploy\pc.cmd start first." }
        Set-Clipboard -Value (Get-Setting "A11Y_REVIEWER_TOKEN")
        Start-Process "http://localhost:3000/review"
        Write-Host "The review password is copied. Paste it into the page that just opened."
    }
    "clean" {
        Assert-Docker
        Invoke-Stack @("exec", "-T", "janitor", "/app/.venv/bin/a11y-engine", "purge")
    }
    default {
        Write-Host 'deploy\pc.cmd start            turn the engine on (the first time takes long)'
        Write-Host 'deploy\pc.cmd client "Name"    make a private link for one client'
        Write-Host 'deploy\pc.cmd review           open the review page'
        Write-Host 'deploy\pc.cmd clean            delete files past their date now'
        Write-Host 'deploy\pc.cmd stop             turn it off'
        Write-Host 'deploy\pc.cmd status | logs    see what is running'
        if ($Command -ne "help") { throw "Unknown command: $Command" }
    }
}
