$ErrorActionPreference='Stop'
$projectRoot=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $projectRoot
if(-not (Test-Path '.git\HEAD')){throw 'Initialize Git before packaging'}
git diff --quiet
if($LASTEXITCODE -ne 0){throw 'Commit reviewed source changes before creating the shareable source package'}
$deliverable=Join-Path (Split-Path $projectRoot -Parent) 'cityhub-backend-source.zip'
git archive --format=zip --prefix=cityhub/ --output=$deliverable HEAD
if($LASTEXITCODE -ne 0){throw 'git archive failed'}
Write-Output "Source package (no .env, local passwords or runtime data): $deliverable"
