$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $projectRoot
$testPython=if(Test-Path 'runtime\clean-venv\Scripts\python.exe'){'runtime\clean-venv\Scripts\python.exe'}else{'.venv\Scripts\python.exe'}
$env:PYTHONIOENCODING='utf-8'
& $testPython -m pytest -q --junitxml=evidence/pytest.xml --basetemp=runtime/pytest-temp
if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
& $testPython -m scripts.acceptance
if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
& $testPython -m scripts.browser_smoke
exit $LASTEXITCODE
