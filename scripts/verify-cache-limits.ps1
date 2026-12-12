$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $projectRoot
$testPython=if(Test-Path 'runtime\clean-venv\Scripts\python.exe'){'runtime\clean-venv\Scripts\python.exe'}else{'.venv\Scripts\python.exe'}
$env:PYTHONIOENCODING='utf-8'
# Isolate restart evidence from the normal worker. All business data is preserved.
if(Test-Path 'runtime\worker.pid'){
  $workerId=[int](Get-Content 'runtime\worker.pid')
  $workerProc=Get-CimInstance Win32_Process -Filter "ProcessId=$workerId" -ErrorAction SilentlyContinue
  if($workerProc -and $workerProc.CommandLine -like '*-m app.worker*'){
    $children=Get-CimInstance Win32_Process -Filter "ParentProcessId=$workerId"
    Stop-Process -Id $workerId
    foreach($child in $children){Stop-Process -Id $child.ProcessId -ErrorAction SilentlyContinue}
  }
}
try{
  & $testPython -m scripts.cache_limit_acceptance
  if($LASTEXITCODE -ne 0){throw 'Cache/claim acceptance failed; inspect evidence/cache-limit and runtime/logs'}
}finally{
  & "$PSScriptRoot\start-local.ps1"
}
