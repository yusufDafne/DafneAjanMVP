$ErrorActionPreference = 'Stop'

$ExpectedScriptId = '1I9oUCngwsWeVL-DhdCfHvWQWfjyljQCMVzGhT05hRriW-HIgAeVxAL-o'
$ProjectConfig = Join-Path $PSScriptRoot '.clasp.json'

if (-not (Test-Path -LiteralPath $ProjectConfig -PathType Leaf)) {
    throw "clasp project config not found: $ProjectConfig"
}

$Config = Get-Content -LiteralPath $ProjectConfig -Raw | ConvertFrom-Json
if ($Config.scriptId -ne $ExpectedScriptId) {
    throw "Unexpected Apps Script ID in $ProjectConfig"
}

if (-not (Get-Command clasp -ErrorAction SilentlyContinue)) {
    throw 'clasp was not found. Install it with npm install -g @google/clasp and run clasp login.'
}

Push-Location -LiteralPath $PSScriptRoot
try {
    Write-Host 'Uploading local Apps Script files...'
    clasp push
    if ($LASTEXITCODE -ne 0) {
        throw "clasp push failed with exit code $LASTEXITCODE"
    }

    Write-Host 'Push complete. No Web App deployment was created or updated.'
}
finally {
    Pop-Location
}
