$ErrorActionPreference = "Stop"

$repositoryRoot = $PSScriptRoot
$tradeRoot = Join-Path $repositoryRoot "TradewithKUTAR"
$backendPython = Join-Path $tradeRoot ".venv\Scripts\python.exe"
$frontendRoot = Join-Path $tradeRoot "frontend"
$nodeDirectory = Join-Path $env:ProgramFiles "nodejs"
$npmCommand = Join-Path $nodeDirectory "npm.cmd"
$powershellCommand = (Get-Command powershell.exe -ErrorAction Stop).Source

foreach ($requiredPath in @(
    (Join-Path $tradeRoot ".env"),
    $backendPython,
    (Join-Path $frontendRoot "node_modules"),
    $npmCommand,
    $powershellCommand
)) {
    if (-not (Test-Path -LiteralPath $requiredPath)) {
        throw "Required app setup is missing: $requiredPath. See the project README for first-time setup."
    }
}

function Test-Endpoint {
    param([Parameter(Mandatory)][string]$Uri)

    try {
        $response = Invoke-WebRequest -Uri $Uri -TimeoutSec 3 -UseBasicParsing
        return $response.StatusCode -ge 200 -and $response.StatusCode -lt 300
    } catch {
        return $false
    }
}

function Start-ServiceWindow {
    param(
        [Parameter(Mandatory)][string]$Title,
        [Parameter(Mandatory)][string]$WorkingDirectory,
        [Parameter(Mandatory)][string]$Command
    )

    $quotedTitle = $Title.Replace("'", "''")
    $quotedDirectory = $WorkingDirectory.Replace("'", "''")
    $windowScript = @"
`$host.UI.RawUI.WindowTitle = '$quotedTitle'
Set-Location -LiteralPath '$quotedDirectory'
$Command
"@
    $encodedCommand = [Convert]::ToBase64String(
        [Text.Encoding]::Unicode.GetBytes($windowScript)
    )
    Start-Process `
        -FilePath $powershellCommand `
        -WorkingDirectory $WorkingDirectory `
        -ArgumentList @("-NoExit", "-ExecutionPolicy", "Bypass", "-EncodedCommand", $encodedCommand) `
        | Out-Null
}

function Start-ServiceIfNeeded {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][int]$Port,
        [Parameter(Mandatory)][string]$HealthUri,
        [Parameter(Mandatory)][string]$WorkingDirectory,
        [Parameter(Mandatory)][string]$Command
    )

    if (Test-Endpoint -Uri $HealthUri) {
        Write-Host "$Name is already running."
        return
    }

    $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
        throw "Port $Port is already in use, but $Name did not pass its health check. Stop the old service and run this launcher again."
    }

    Write-Host "Starting $Name..."
    Start-ServiceWindow `
        -Title $Name `
        -WorkingDirectory $WorkingDirectory `
        -Command $Command

    $deadline = (Get-Date).AddSeconds(60)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 2
        if (Test-Endpoint -Uri $HealthUri) {
            Write-Host "$Name is ready."
            return
        }
    }

    throw "$Name did not become ready within 60 seconds. Check its PowerShell window for errors."
}

$backendHealth = "http://127.0.0.1:8000/health"
$frontendHealth = "http://127.0.0.1:5173/"

Start-ServiceIfNeeded `
    -Name "TradeWithKUTAR API" `
    -Port 8000 `
    -HealthUri $backendHealth `
    -WorkingDirectory $tradeRoot `
    -Command "& '$backendPython' -m backend.main"

try {
    $openApi = Invoke-RestMethod -Uri "http://127.0.0.1:8000/openapi.json" -TimeoutSec 5
    $calendarMethods = @($openApi.paths.'/api/calendar'.PSObject.Properties.Name)
    $refreshMethods = @($openApi.paths.'/api/calendar/refresh'.PSObject.Properties.Name)
} catch {
    throw "Could not verify the TradeWithKUTAR calendar API. Check its PowerShell window."
}
if ($calendarMethods -notcontains "get" -or $refreshMethods -notcontains "post") {
    throw "The TradeWithKUTAR API is outdated. Stop its existing PowerShell window and rerun this launcher."
}

try {
    $calendarReport = Invoke-RestMethod `
        -Uri "http://127.0.0.1:8000/api/calendar?limit=1" `
        -TimeoutSec 10
} catch {
    $calendarError = $_.ErrorDetails.Message
    if ($calendarError -match "NewsWithWilly calendar is unavailable") {
        throw "An older TradeWithKUTAR API is still running on port 8000 and depends on NewsWithWilly. Close its API PowerShell window, then run this launcher again."
    }

    Write-Warning "The calendar endpoint is temporarily unavailable; the app will still start. Check the API window if the calendar does not load."
}
if ($calendarReport -and $calendarReport.source -match "NewsWithWilly") {
    throw "An older TradeWithKUTAR API is still running on port 8000 and depends on NewsWithWilly. Close its API PowerShell window, then run this launcher again."
}

$frontendCommand = "`$env:Path = '$nodeDirectory;' + `$env:Path; & '$npmCommand' run dev"
Start-ServiceIfNeeded `
    -Name "TradeWithKUTAR frontend" `
    -Port 5173 `
    -HealthUri $frontendHealth `
    -WorkingDirectory $frontendRoot `
    -Command $frontendCommand

Start-Process $frontendHealth
Write-Host ""
Write-Host "TradeWithKUTAR is open at $frontendHealth"
Write-Host "Keep the two service windows open while using the app."
