[CmdletBinding()]
param([switch]$Live, [switch]$Fresh)
$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    $python = '.\.venv\Scripts\python.exe'
    & $python -m scripts.communication_pilot verify
    if ($LASTEXITCODE -ne 0) { throw 'Pilot verification failed. No send.' }
    if ($Live) {
        Write-Host 'Use an interactive console. Hidden entries may show nothing, even when typing. Press Enter to submit.'
        Write-Host 'Correct registration fields before requesting codes. Ctrl+C cancels. OTPs are checked only once.'
        if ($Fresh) {
            & $python -m scripts.sms_pilot --fresh
        } else {
            & $python -m scripts.sms_pilot
        }
        if ($LASTEXITCODE -ne 0) { throw 'Pilot stopped. See the stage message above. Do not resubmit without checking delivery status.' }
    } else {
        Write-Host 'Preflight only. No OTP requested. Use -Live -Fresh for a new registration.'
    }
} finally {
    Pop-Location
}
