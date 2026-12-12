param(
  [string]$RuntimeRoot,
  [string]$MysqlBin = 'C:\Program Files\MySQL\MySQL Server 8.0\bin',
  [string]$Python
)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $projectRoot
if (-not $RuntimeRoot) {
  if (Test-Path 'runtime\paths.json') { $RuntimeRoot = (Get-Content 'runtime\paths.json' -Raw | ConvertFrom-Json).runtime_root }
  else { $RuntimeRoot = Join-Path $projectRoot 'runtime\native' }
}
$RuntimeRoot = [IO.Path]::GetFullPath($RuntimeRoot)
New-Item -ItemType Directory -Force $RuntimeRoot,'runtime\logs' | Out-Null
@{runtime_root=$RuntimeRoot} | ConvertTo-Json | Set-Content 'runtime\paths.json'
if (-not $Python) {
  if (Test-Path 'runtime\clean-venv\Scripts\python.exe') { $Python = Join-Path $projectRoot 'runtime\clean-venv\Scripts\python.exe' }
  elseif (Test-Path '.venv\Scripts\python.exe') { $Python = Join-Path $projectRoot '.venv\Scripts\python.exe' }
  else { throw 'Create a Python 3.12 venv and install requirements-dev.lock.txt first (README).' }
}
function Port-Open([int]$Port) {
  $connection = New-Object Net.Sockets.TcpClient
  try { $connection.Connect('127.0.0.1',$Port); return $true } catch { return $false } finally { $connection.Dispose() }
}
function Wait-Port([int]$Port) {
  for ($attempt=0; $attempt -lt 100; $attempt++) { if (Port-Open $Port) { return }; Start-Sleep -Milliseconds 200 }
  throw "Port $Port did not start; inspect runtime/logs and native runtime logs."
}
function Launch([string]$Name,[string]$Exe,[string[]]$Arguments) {
  $process = Start-Process -FilePath $Exe -ArgumentList $Arguments -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $projectRoot "runtime\logs\$Name.log") -RedirectStandardError (Join-Path $projectRoot "runtime\logs\$Name.stderr.log")
  $process.Id | Set-Content "runtime\$Name.pid"
}
& $Python -m scripts.create_env
if ($LASTEXITCODE -ne 0) { throw 'Environment initialization failed' }
if (-not (Port-Open 13306)) {
  $dataRoot = Join-Path $RuntimeRoot 'mysql\data'
  New-Item -ItemType Directory -Force $dataRoot | Out-Null
  $mysqld = Join-Path $MysqlBin 'mysqld.exe'
  if (-not (Test-Path (Join-Path $dataRoot 'mysql'))) {
    & $mysqld '--no-defaults' '--initialize-insecure' "--datadir=$dataRoot" '--console'
    if ($LASTEXITCODE -ne 0) { throw 'Isolated MySQL initialization failed' }
  }
  # Quote native arguments containing spaces explicitly for Windows Start-Process.
  Launch 'mysql' $mysqld @('--no-defaults',('"--datadir='+$dataRoot+'"'),'--port=13306','--bind-address=127.0.0.1','--mysqlx=OFF')
  Wait-Port 13306
  & $Python scripts\bootstrap_db.py
  if ($LASTEXITCODE -ne 0) { throw 'Isolated database provisioning failed' }
}
if (-not (Port-Open 16379)) {
  $redisDir = Join-Path $RuntimeRoot 'redis'
  $redisExe = Join-Path $redisDir 'redis-server.exe'
  if (-not (Test-Path $redisExe)) {
    $archive = Join-Path $RuntimeRoot 'redis-5.0.14.1.zip'
    Invoke-WebRequest 'https://github.com/tporadowski/redis/releases/download/v5.0.14.1/Redis-x64-5.0.14.1.zip' -OutFile $archive
    Expand-Archive -LiteralPath $archive -DestinationPath $redisDir
  }
  Launch 'redis' $redisExe @('--port','16379','--bind','127.0.0.1','--appendonly','yes','--dir',('"'+$redisDir+'"'))
  Wait-Port 16379
}
& $Python -m scripts.initialize
if ($LASTEXITCODE -ne 0) { throw 'Migration or seed failed' }
if (-not (Port-Open 18012)) { Launch 'api' $Python @('-m','uvicorn','app.api:app','--host','127.0.0.1','--port','18012'); Wait-Port 18012 }
$workerRunning = $false
if (Test-Path 'runtime\worker.pid') {
  $workerId = [int](Get-Content 'runtime\worker.pid')
  $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$workerId" -ErrorAction SilentlyContinue
  $workerRunning = $proc -and $proc.CommandLine -like '*-m app.worker*'
}
if (-not $workerRunning) { Launch 'worker' $Python @('-m','app.worker') }
if (-not (Port-Open 15173)) {
  if (-not (Test-Path 'frontend\node_modules\vite\bin\vite.js')) {
    Push-Location frontend
    try { npm.cmd ci; if ($LASTEXITCODE -ne 0) { throw 'npm ci failed' } } finally { Pop-Location }
  }
  $node = (Get-Command node).Source
  Launch 'frontend' $node @('frontend/node_modules/vite/bin/vite.js','frontend','--host','127.0.0.1','--port','15173')
  Wait-Port 15173
}
Write-Output 'CityLive: http://127.0.0.1:15173 | API: http://127.0.0.1:18012/docs'
Write-Output 'Demo login: open DEMO_ACCESS.md locally. Logs: runtime/events.jsonl and runtime/logs/.'
