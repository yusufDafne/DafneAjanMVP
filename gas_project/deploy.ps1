$ErrorActionPreference = 'Stop'

$ExpectedScriptId = '1I9oUCngwsWeVL-DhdCfHvWQWfjyljQCMVzGhT05hRriW-HIgAeVxAL-o'
$DeploymentId = 'AKfycbwSc02bt3jR7Ta2P_jTbYIxNqsHMKHMScr4krmeush291EKUVyyup2wUrA4aVSb5gGmtw'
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
    # system.health ve her yanıt zarfı bu damgayı taşır; dosya yalnızca push süresince vardır.
    $BuildInfo = Join-Path $PSScriptRoot 'src\modules\system\build_info.js'
    $Stamp = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    Set-Content -LiteralPath $BuildInfo -Value "var GAS_BUILD = '$Stamp';" -Encoding UTF8
    try {
        Write-Host "Uploading local Apps Script files (build $Stamp)..."
        # --force: manifest (appsscript.json) değişince clasp onay sorar, etkileşimsiz oturumda
        # "Skipping push" deyip 0 ile çıkar ve deploy eski kodu yayınlar (2026-12-23 @51).
        $PushOutput = clasp push --force 2>&1
        $PushOutput | ForEach-Object { Write-Host $_ }
        if ($LASTEXITCODE -ne 0 -or ($PushOutput -match 'Skipping push')) {
            throw "clasp push did not upload files (exit $LASTEXITCODE)"
        }
    }
    finally {
        Remove-Item -LiteralPath $BuildInfo -ErrorAction SilentlyContinue
    }

    Write-Host "Updating deployment $DeploymentId..."
    clasp deploy --deploymentId $DeploymentId --description 'Updated from local server'
    if ($LASTEXITCODE -ne 0) {
        throw "clasp deploy failed with exit code $LASTEXITCODE"
    }

    Write-Host "Stable Web App URL: https://script.google.com/macros/s/$DeploymentId/exec"
}
finally {
    Pop-Location
}
