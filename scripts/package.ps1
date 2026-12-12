$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $projectRoot
$packagePython=if(Test-Path 'runtime\clean-venv\Scripts\python.exe'){'runtime\clean-venv\Scripts\python.exe'}else{'.venv\Scripts\python.exe'}
& $packagePython -m scripts.package_source
if($LASTEXITCODE -ne 0){throw 'Source packaging failed'}
