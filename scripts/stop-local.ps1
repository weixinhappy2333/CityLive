$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
# Only stop PIDs recorded by this project's launcher after checking their command.
foreach ($name in @('frontend','worker','api','redis','mysql')) {
  $pidFile = Join-Path $projectRoot "runtime\$name.pid"
  if (-not (Test-Path -LiteralPath $pidFile)) { continue }
  $ownedId = [int](Get-Content -LiteralPath $pidFile)
  $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$ownedId" -ErrorAction SilentlyContinue
  if (-not $proc) { continue }
  $owned = switch ($name) {
    'api' { $proc.CommandLine -like '*uvicorn app.api:app*--port 18012*' }
    'worker' { $proc.CommandLine -like '*-m app.worker*' }
    'frontend' { $proc.CommandLine -like '*vite*15173*' }
    'redis' { $proc.CommandLine -like '*redis-server*16379*' }
    'mysql' { $proc.CommandLine -like '*mysqld*13306*' }
  }
  if ($owned) { Stop-Process -Id $ownedId; Write-Output "Stopped $name ($ownedId)" }
}
