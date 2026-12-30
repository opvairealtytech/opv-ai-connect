<#
.SYNOPSIS
Guided interactive manual real-world backend qualification on opv_ai_connect_dev (Schema V11).

.DESCRIPTION
Operates from a single backend terminal with a managed loopback API background job,
existing auth secrets preserved from .env, least-privilege Atlas identities,
hidden prompts for all credentials/OTPs, explicit per-message delivery approvals,
and read-only Atlas verification after each step.
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$BackendDir = Split-Path -Parent $PSScriptRoot
Set-Location $BackendDir

$ProbeScript = Join-Path $PSScriptRoot "rq4a_readonly_probe.py"
if (-not (Test-Path -LiteralPath $ProbeScript)) {
    throw "Missing read-only probe script: $ProbeScript"
}

function Read-Hidden([string]$Prompt) {
    $sec = Read-Host $Prompt -AsSecureString
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    try { return [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr) }
    finally {
        if ($bstr -ne [IntPtr]::Zero) { [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
        $sec = $null
    }
}

function Read-DotEnvValue([string]$FilePath, [string]$Key) {
    if (-not (Test-Path -LiteralPath $FilePath)) { return $null }
    foreach ($line in Get-Content -LiteralPath $FilePath) {
        if ($line -match "^\s*#") { continue }
        if ($line -match "^\s*$([regex]::Escape($Key))\s*=\s*(.+?)\s*$") {
            return $Matches[1].Trim('"').Trim("'")
        }
    }
    return $null
}

function Read-AtlasUri([string]$User) {
    $enc = [System.Uri]::EscapeDataString((Read-Hidden "Enter Atlas password for $User"))
    return "mongodb+srv://${User}:${enc}@opv-connect-dev.50wow18.mongodb.net/opv_ai_connect_dev?retryWrites=true&w=majority"
}

function Invoke-ApiJson {
    param(
        [string]$Method,
        [string]$Url,
        [hashtable]$Headers = @{},
        [string]$Body = $null
    )
    $params = @{
        Method          = $Method
        Uri             = $Url
        Headers         = $Headers
        UseBasicParsing = $true
        TimeoutSec      = 15
    }
    if ($Body) {
        $params["ContentType"] = "application/json"
        $params["Body"] = $Body
    }
    $resp = Invoke-WebRequest @params
    $cookies = @{}
    if ($resp.Headers["Set-Cookie"]) {
        foreach ($sc in @($resp.Headers["Set-Cookie"])) {
            if ($sc -match "^([^=]+)=([^;]+)") {
                $cookies[$Matches[1]] = $Matches[2]
            }
        }
    }
    $data = if ($resp.Content) { $resp.Content | ConvertFrom-Json } else { $null }
    return @{ Status = [int]$resp.StatusCode; Data = $data; Cookies = $cookies }
}

$script:apiJob = $null
$apiUri = $null; $workerUri = $null; $backupUri = $null
$resendKey = $null; $twofactorKey = $null

try {
    Write-Output "=== RQ4A: Loading & Preserving Existing Auth Secrets ==="
    $jwtSecret = if ($env:AUTH_JWT_SECRET) { $env:AUTH_JWT_SECRET } else { Read-DotEnvValue ".env" "AUTH_JWT_SECRET" }
    $otpSecret = if ($env:AUTH_OTP_SECRET) { $env:AUTH_OTP_SECRET } else { Read-DotEnvValue ".env" "AUTH_OTP_SECRET" }
    $encKey = if ($env:AUTH_DELIVERY_ENCRYPTION_KEY) { $env:AUTH_DELIVERY_ENCRYPTION_KEY } else { Read-DotEnvValue ".env" "AUTH_DELIVERY_ENCRYPTION_KEY" }

    if (-not $jwtSecret) { $jwtSecret = Read-Hidden "AUTH_JWT_SECRET not in .env; enter existing Atlas runtime AUTH_JWT_SECRET" }
    if (-not $otpSecret) { $otpSecret = Read-Hidden "AUTH_OTP_SECRET not in .env; enter existing Atlas runtime AUTH_OTP_SECRET" }
    if (-not $encKey) { $encKey = Read-Hidden "AUTH_DELIVERY_ENCRYPTION_KEY not in .env; enter existing Atlas runtime key" }

    if ($jwtSecret.Length -lt 32 -or $otpSecret.Length -lt 32 -or -not $encKey) {
        throw "Invalid or missing auth secrets. Existing runtime secrets are required."
    }

    $env:AUTH_JWT_SECRET = $jwtSecret
    $env:AUTH_OTP_SECRET = $otpSecret
    $env:AUTH_DELIVERY_ENCRYPTION_KEY = $encKey

    $apiUri = Read-AtlasUri "opv_api_dev"
    $workerUri = Read-AtlasUri "opv_worker_dev"
    $backupUri = Read-AtlasUri "opv_backup_dev"

    $runTag = [guid]::NewGuid().ToString("N").Substring(0, 8)
    $testEmail1 = (Read-Host "Primary real test email (Resend allowlist)").Trim().ToLowerInvariant()
    $testEmail2 = (Read-Host "Secondary real test email for contact-change (Resend allowlist)").Trim().ToLowerInvariant()
    $testPhone1 = (Read-Host "Primary real test Indian mobile (+91XXXXXXXXXX)").Trim()
    $testPhone2 = (Read-Host "Secondary real test Indian mobile (+91XXXXXXXXXX)").Trim()

    if ($testEmail1 -eq $testEmail2 -or $testPhone1 -eq $testPhone2) {
        throw "Primary and secondary test contacts must be distinct."
    }
    if ($testPhone1 -notmatch "^\+91[6-9]\d{9}$" -or $testPhone2 -notmatch "^\+91[6-9]\d{9}$") {
        throw "Mobile numbers must be canonical Indian E.164 format (+91[6-9]XXXXXXXXX)."
    }

    $resendKey = Read-Hidden "RESEND_API_KEY (worker-only)"
    $twofactorKey = Read-Hidden "TWOFACTOR_API_KEY (worker-only)"

    $tfAcctOk = Read-Host "Confirm 2Factor account compatibility is verified? Type CONFIRMED"
    $tfTmplOk = Read-Host "Confirm 2Factor OPV_PRORTAL DLT template is approved? Type CONFIRMED"
    if ($tfAcctOk -ne "CONFIRMED" -or $tfTmplOk -ne "CONFIRMED") {
        throw "2Factor live gates not confirmed; aborting before any delivery."
    }

    function Probe-Atlas([string]$Email, [string]$OrgId = "", [string]$AgentId = "") {
        $env:ATLAS_READONLY_URI = $backupUri
        $env:PYTHONPATH = $BackendDir
        try {
            $argList = @($ProbeScript, "--email", $Email)
            if ($OrgId) { $argList += @("--org-id", $OrgId) }
            if ($AgentId) { $argList += @("--agent-id", $AgentId) }
            $out = & .\.venv\Scripts\python.exe @argList
            if ($LASTEXITCODE -ne 0) {
                throw "Read-only Atlas probe failed (exit code $LASTEXITCODE)."
            }
            return $out
        }
        finally {
            Remove-Item Env:ATLAS_READONLY_URI, Env:PYTHONPATH -ErrorAction SilentlyContinue
        }
    }

    Write-Output "=== Checking that test contacts do not belong to existing users or unexpired challenges ==="
    foreach ($addr in @($testEmail1, $testEmail2)) {
        $probeJson = Probe-Atlas $addr
        $probe = $probeJson | ConvertFrom-Json
        if (-not ($probe.PSObject.Properties.Name -contains "user") -or -not ($probe.PSObject.Properties.Name -contains "unexpired_pending_outbox_for_email")) {
            throw "Unexpected probe output format."
        }
        if ($null -ne $probe.user) {
            throw "Refusing to proceed: email already belongs to an existing user."
        }
        if ($probe.unexpired_pending_outbox_for_email -gt 0) {
            throw "Refusing to proceed: an unexpired registration/OTP outbox challenge is still pending for this email. Wait for expiration."
        }
    }

    function Start-ManagedApi {
        if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
            throw "Port 8000 is already in use; stop the existing process first."
        }
        $env:ENVIRONMENT = "development"
        $env:DEBUG = "false"
        $env:HOST = "127.0.0.1"
        $env:PORT = "8000"
        $env:MONGODB_ENABLED = "true"
        $env:MONGODB_DATABASE = "opv_ai_connect_dev"
        $env:MONGODB_URI = $apiUri
        $env:AUTH_ENABLED = "true"
        $env:AUTH_EMAIL_PROVIDER = "mock"
        $env:AUTH_SMS_PROVIDER = "mock"
        $env:CORS_ORIGINS = '["http://localhost:3000"]'

        $script:apiJob = Start-Job -ScriptBlock {
            param($wd)
            Set-Location $wd
            .\.venv\Scripts\python.exe -m app.main
        } -ArgumentList $BackendDir

        $ready = $false
        $lastLive = $null
        $lastDbh = $null
        $lastErr = $null
        for ($i = 0; $i -lt 24; $i++) {
            Start-Sleep -Milliseconds 500
            if ($script:apiJob.State -in @("Failed", "Stopped", "Completed")) {
                $jobOut = Receive-Job $script:apiJob -Keep 2>&1 | Out-String
                Remove-Item Env:MONGODB_URI -ErrorAction SilentlyContinue
                throw "Managed API job exited early (State=$($script:apiJob.State)): $jobOut"
            }
            try {
                $lastLive = Invoke-RestMethod "http://127.0.0.1:8000/api/v1/health/live" -TimeoutSec 2
                $lastDbh = Invoke-RestMethod "http://127.0.0.1:8000/api/v1/health/database" -TimeoutSec 4
                if ($lastLive.status -eq "alive" -and $lastDbh.status -eq "connected") {
                    $ready = $true
                    break
                }
            }
            catch {
                $lastErr = $_.Exception.Message
            }
        }
        Remove-Item Env:MONGODB_URI -ErrorAction SilentlyContinue
        if (-not $ready) {
            $liveStatus = if ($lastLive) { $lastLive.status } else { "none" }
            $dbStatus = if ($lastDbh) { $lastDbh.status } else { "none" }
            throw "API readiness check failed (live=$liveStatus, database=$dbStatus, err=$lastErr)."
        }
        Write-Output "API ready on http://127.0.0.1:8000 (JobId=$($script:apiJob.Id))"
    }

    function Send-OneResend([string]$Recipient, [string]$ChallengeId) {
        if (-not $ChallengeId -or $ChallengeId -notmatch "^[A-Za-z0-9_-]{32,64}$") {
            throw "Invalid email challenge ID."
        }
        $ok = Read-Host "Approve ONE real Resend email to ${Recipient}? Type YES"
        if ($ok -ne "YES") { throw "Email send not approved." }
        $env:ENVIRONMENT = "development"; $env:DEBUG = "false"
        $env:MONGODB_ENABLED = "true"; $env:MONGODB_DATABASE = "opv_ai_connect_dev"
        $env:AUTH_ENABLED = "true"; $env:AUTH_WORKER_MONGODB_URI = $workerUri
        $env:AUTH_EMAIL_PROVIDER = "resend"; $env:AUTH_EMAIL_FROM = "noreply@opvaiconnect.com"
        $env:RESEND_API_KEY = $resendKey
        $env:RESEND_ALLOWED_RECIPIENTS = "[$($Recipient | ConvertTo-Json)]"
        $env:AUTH_SMS_PROVIDER = "mock"
        $env:RQ4A_CHALLENGE_ID = $ChallengeId
        try {
            .\.venv\Scripts\python.exe -c "import asyncio, os; from app.core.config import AuthWorkerSettings; from scripts.auth_delivery_worker import run_worker; asyncio.run(run_worker(AuthWorkerSettings(), resend_challenge_id=os.environ['RQ4A_CHALLENGE_ID']))"
            if ($LASTEXITCODE -ne 0) { throw "Resend worker exited with $LASTEXITCODE" }
        }
        finally {
            Remove-Item Env:RQ4A_CHALLENGE_ID, Env:AUTH_WORKER_MONGODB_URI, Env:RESEND_API_KEY, Env:RESEND_ALLOWED_RECIPIENTS -ErrorAction SilentlyContinue
        }
    }

    function Send-One2Factor([string]$Phone, [string]$ChallengeId) {
        if (-not $ChallengeId -or $ChallengeId -notmatch "^[A-Za-z0-9_-]{32,64}$") {
            throw "Invalid SMS challenge ID."
        }
        $ok = Read-Host "Approve ONE real 2Factor SMS (OPV_PRORTAL) to ${Phone}? Type YES"
        if ($ok -ne "YES") { throw "SMS send not approved." }
        $masked = "$($Phone.Substring(0,3))******$($Phone.Substring($Phone.Length - 4))"
        $confirm2f = Read-Host "One SMS attempt to $masked. Type SEND ONE 2FACTOR SMS to continue"
        if ($confirm2f -ne "SEND ONE 2FACTOR SMS") { throw "Live 2Factor attempt was not approved." }
        $env:ENVIRONMENT = "development"; $env:DEBUG = "false"
        $env:MONGODB_ENABLED = "true"; $env:MONGODB_DATABASE = "opv_ai_connect_dev"
        $env:AUTH_ENABLED = "true"; $env:AUTH_WORKER_MONGODB_URI = $workerUri
        $env:AUTH_EMAIL_PROVIDER = "mock"; $env:AUTH_SMS_PROVIDER = "2factor_custom_live"
        $env:AUTH_SMS_ALLOWED_COUNTRIES = '["IN"]'
        $env:TWOFACTOR_LIVE_ENABLED = "true"
        $env:TWOFACTOR_ACCOUNT_COMPATIBILITY_CONFIRMED = "true"
        $env:TWOFACTOR_TEMPLATE_APPROVAL_CONFIRMED = "true"
        $env:TWOFACTOR_TEMPLATE_NAME = "OPV_PRORTAL"
        $env:TWOFACTOR_API_KEY = $twofactorKey
        $env:TWOFACTOR_ALLOWED_NUMBERS = "[$($Phone | ConvertTo-Json)]"
        $env:RQ4A_CHALLENGE_ID = $ChallengeId
        try {
            .\.venv\Scripts\python.exe -c "import asyncio, os; from app.core.config import AuthWorkerSettings; from scripts.auth_delivery_worker import run_worker; asyncio.run(run_worker(AuthWorkerSettings(), twofactor_challenge_id=os.environ['RQ4A_CHALLENGE_ID']))"
            if ($LASTEXITCODE -ne 0) { throw "2Factor worker exited with $LASTEXITCODE" }
        }
        finally {
            Remove-Item Env:RQ4A_CHALLENGE_ID, Env:AUTH_WORKER_MONGODB_URI, Env:TWOFACTOR_API_KEY, Env:TWOFACTOR_ALLOWED_NUMBERS, Env:TWOFACTOR_LIVE_ENABLED, Env:TWOFACTOR_ACCOUNT_COMPATIBILITY_CONFIRMED, Env:TWOFACTOR_TEMPLATE_APPROVAL_CONFIRMED -ErrorAction SilentlyContinue
        }
    }

    Start-ManagedApi
    $base = "http://127.0.0.1:8000/api/v1"
    $origin = "http://localhost:3000"

    # 1-3. Register & Verify Email + Mobile
    $r1 = Invoke-ApiJson -Method Post -Url "$base/auth/register/request-otp" -Body (@{
        channel = "email"; email = $testEmail1; first_name = "RQ4A"; last_name = "Tester";
        country_code = "IN"; company_website = "https://opvaiconnect.com"; phone_number = $testPhone1;
        marketing_consent = $false; terms_accepted = $true
    } | ConvertTo-Json)
    Send-OneResend $testEmail1 $r1.Data.challenge_id
    $v1 = Invoke-ApiJson -Method Post -Url "$base/auth/register/verify-otp" -Body (@{
        challenge_id = $r1.Data.challenge_id; code = (Read-Hidden "Enter 6-digit Email Registration OTP")
    } | ConvertTo-Json)
    Probe-Atlas $testEmail1

    $r2 = Invoke-ApiJson -Method Post -Url "$base/auth/register/request-otp" -Headers @{ Authorization = "Bearer $($v1.Data.access_token)" } -Body '{"channel":"phone"}'
    Send-One2Factor $testPhone1 $r2.Data.challenge_id
    $v2 = Invoke-ApiJson -Method Post -Url "$base/auth/register/verify-otp" -Headers @{ Authorization = "Bearer $($v1.Data.access_token)" } -Body (@{
        challenge_id = $r2.Data.challenge_id; code = (Read-Hidden "Enter 6-digit SMS Registration OTP")
    } | ConvertTo-Json)
    $token = $v2.Data.access_token
    Probe-Atlas $testEmail1

    # 4. Email & Mobile Login
    $le = Invoke-ApiJson -Method Post -Url "$base/auth/login/request-otp" -Body (@{ channel = "email"; email = $testEmail1 } | ConvertTo-Json)
    Send-OneResend $testEmail1 $le.Data.challenge_id
    $vle = Invoke-ApiJson -Method Post -Url "$base/auth/login/verify-otp" -Body (@{
        challenge_id = $le.Data.challenge_id; code = (Read-Hidden "Enter Email Login OTP")
    } | ConvertTo-Json)

    $lm = Invoke-ApiJson -Method Post -Url "$base/auth/login/request-otp" -Body (@{ channel = "phone"; phone_number = $testPhone1 } | ConvertTo-Json)
    Send-One2Factor $testPhone1 $lm.Data.challenge_id
    $vlm = Invoke-ApiJson -Method Post -Url "$base/auth/login/verify-otp" -Body (@{
        challenge_id = $lm.Data.challenge_id; code = (Read-Hidden "Enter Mobile Login OTP")
    } | ConvertTo-Json)
    $token = $vlm.Data.access_token
    Probe-Atlas $testEmail1

    # 5-6. Step-Up + Email Change + Mobile Change
    $su = Invoke-ApiJson -Method Post -Url "$base/auth/step-up/request-otp" -Headers @{ Authorization = "Bearer $token" } -Body '{"channel":"email"}'
    Send-OneResend $testEmail1 $su.Data.challenge_id
    $null = Invoke-ApiJson -Method Post -Url "$base/auth/step-up/verify-otp" -Headers @{ Authorization = "Bearer $token" } -Body (@{
        challenge_id = $su.Data.challenge_id; code = (Read-Hidden "Enter Step-Up OTP")
    } | ConvertTo-Json)

    $ccE = Invoke-ApiJson -Method Post -Url "$base/auth/contact-change/request" -Headers @{ Authorization = "Bearer $token" } -Body (@{ purpose = "email"; new_identity = $testEmail2 } | ConvertTo-Json)
    Send-OneResend $testEmail1 $ccE.Data.challenge_id
    $ccE1 = Invoke-ApiJson -Method Post -Url "$base/auth/contact-change/verify" -Headers @{ Authorization = "Bearer $token" } -Body (@{
        operation_id = $ccE.Data.operation_id; challenge_id = $ccE.Data.challenge_id; code = (Read-Hidden "Enter Old Email OTP")
    } | ConvertTo-Json)
    Send-OneResend $testEmail2 $ccE1.Data.challenge_id
    $null = Invoke-ApiJson -Method Post -Url "$base/auth/contact-change/verify" -Headers @{ Authorization = "Bearer $token" } -Body (@{
        operation_id = $ccE.Data.operation_id; challenge_id = $ccE1.Data.challenge_id; code = (Read-Hidden "Enter New Email OTP")
    } | ConvertTo-Json)
    Probe-Atlas $testEmail2

    # Re-login with new email + step-up for mobile change
    $le2 = Invoke-ApiJson -Method Post -Url "$base/auth/login/request-otp" -Body (@{ channel = "email"; email = $testEmail2 } | ConvertTo-Json)
    Send-OneResend $testEmail2 $le2.Data.challenge_id
    $vle2 = Invoke-ApiJson -Method Post -Url "$base/auth/login/verify-otp" -Body (@{
        challenge_id = $le2.Data.challenge_id; code = (Read-Hidden "Enter New Email Login OTP")
    } | ConvertTo-Json)
    $token = $vle2.Data.access_token

    $su2 = Invoke-ApiJson -Method Post -Url "$base/auth/step-up/request-otp" -Headers @{ Authorization = "Bearer $token" } -Body '{"channel":"email"}'
    Send-OneResend $testEmail2 $su2.Data.challenge_id
    $null = Invoke-ApiJson -Method Post -Url "$base/auth/step-up/verify-otp" -Headers @{ Authorization = "Bearer $token" } -Body (@{
        challenge_id = $su2.Data.challenge_id; code = (Read-Hidden "Enter Step-Up 2 OTP")
    } | ConvertTo-Json)

    $ccM = Invoke-ApiJson -Method Post -Url "$base/auth/contact-change/request" -Headers @{ Authorization = "Bearer $token" } -Body (@{ purpose = "mobile"; new_identity = $testPhone2 } | ConvertTo-Json)
    Send-One2Factor $testPhone1 $ccM.Data.challenge_id
    $ccM1 = Invoke-ApiJson -Method Post -Url "$base/auth/contact-change/verify" -Headers @{ Authorization = "Bearer $token" } -Body (@{
        operation_id = $ccM.Data.operation_id; challenge_id = $ccM.Data.challenge_id; code = (Read-Hidden "Enter Old Mobile OTP")
    } | ConvertTo-Json)
    Send-One2Factor $testPhone2 $ccM1.Data.challenge_id
    $null = Invoke-ApiJson -Method Post -Url "$base/auth/contact-change/verify" -Headers @{ Authorization = "Bearer $token" } -Body (@{
        operation_id = $ccM.Data.operation_id; challenge_id = $ccM1.Data.challenge_id; code = (Read-Hidden "Enter New Mobile OTP")
    } | ConvertTo-Json)
    Probe-Atlas $testEmail2

    # 7. Verify old email & old mobile cannot log in (uniform 202, no user delivery)
    $oldE = Invoke-ApiJson -Method Post -Url "$base/auth/login/request-otp" -Body (@{ channel = "email"; email = $testEmail1 } | ConvertTo-Json)
    $oldM = Invoke-ApiJson -Method Post -Url "$base/auth/login/request-otp" -Body (@{ channel = "phone"; phone_number = $testPhone1 } | ConvertTo-Json)
    Write-Output "Old contact login requests returned uniform $($oldE.Status) / $($oldM.Status); verifying login with new mobile..."
    $lm2 = Invoke-ApiJson -Method Post -Url "$base/auth/login/request-otp" -Body (@{ channel = "phone"; phone_number = $testPhone2 } | ConvertTo-Json)
    Send-One2Factor $testPhone2 $lm2.Data.challenge_id
    $vlm2 = Invoke-ApiJson -Method Post -Url "$base/auth/login/verify-otp" -Body (@{
        challenge_id = $lm2.Data.challenge_id; code = (Read-Hidden "Enter New Mobile Login OTP")
    } | ConvertTo-Json)
    $token = $vlm2.Data.access_token
    $refreshCookie = $vlm2.Cookies["opv_refresh"]
    $csrfCookie = $vlm2.Cookies["opv_csrf"]

    # 8. Session Refresh & Revocation
    $ref = Invoke-ApiJson -Method Post -Url "$base/auth/refresh" -Headers @{
        Origin         = $origin
        "X-CSRF-Token" = $csrfCookie
        Cookie         = "opv_refresh=$refreshCookie; opv_csrf=$csrfCookie"
    }
    $token = $ref.Data.access_token
    $sessionsResp = Invoke-ApiJson -Method Get -Url "$base/auth/sessions" -Headers @{ Authorization = "Bearer $token" }
    $otherSession = $sessionsResp.Data.sessions | Where-Object { -not $_.current } | Select-Object -First 1
    if ($otherSession) {
        $null = Invoke-ApiJson -Method Post -Url "$base/auth/sessions/$($otherSession.id)/revoke" -Headers @{ Authorization = "Bearer $token" }
    }
    Probe-Atlas $testEmail2

    # 9-10. Organization & AI Agent Create, Edit, Publish
    $org = Invoke-ApiJson -Method Post -Url "$base/organizations" -Headers @{
        Authorization     = "Bearer $token"
        "Idempotency-Key" = "rq4a-org-$runTag"
    } -Body (@{
        name = "RQ4A Live $runTag"; legal_name = "RQ4A Live $runTag Pvt Ltd";
        slug = "rq4a-live-$runTag"; industry = "technology"; country = "IN"
    } | ConvertTo-Json)
    $orgId = $org.Data.id
    Probe-Atlas $testEmail2 $orgId

    $agPayload = @{
        name = "RQ4A Agent $runTag"; description = "Manual live test";
        template = "customer_support"; purpose = "customer_support";
        system_instructions = "Be concise."; model_profile_ref = "default-profile"
    }
    $ag = Invoke-ApiJson -Method Post -Url "$base/organizations/$orgId/agents" -Headers @{
        Authorization     = "Bearer $token"
        "Idempotency-Key" = "rq4a-ag-$runTag"
    } -Body ($agPayload | ConvertTo-Json)
    $agId = $ag.Data.id
    $ag2 = Invoke-ApiJson -Method Put -Url "$base/organizations/$orgId/agents/$agId" -Headers @{ Authorization = "Bearer $token" } -Body (@{
        revision = $ag.Data.revision
        data     = @{
            name = "RQ4A Agent $runTag"; description = "Updated live test";
            template = "customer_support"; purpose = "customer_support";
            system_instructions = "Be concise and verified."; model_profile_ref = "default-profile"
        }
    } | ConvertTo-Json -Depth 4)
    $null = Invoke-ApiJson -Method Post -Url "$base/organizations/$orgId/agents/$agId/publish?revision=$($ag2.Data.revision)" -Headers @{
        Authorization     = "Bearer $token"
        "Idempotency-Key" = "rq4a-pub-$runTag"
    }
    Probe-Atlas $testEmail2 $orgId $agId

    # 11. Restart API & Verify Persistence
    Stop-Job $script:apiJob; Remove-Job $script:apiJob -Force; $script:apiJob = $null
    Start-ManagedApi
    $meAfter = Invoke-ApiJson -Method Get -Url "$base/auth/me" -Headers @{ Authorization = "Bearer $token" }
    $agAfter = Invoke-ApiJson -Method Get -Url "$base/organizations/$orgId/agents/$agId" -Headers @{ Authorization = "Bearer $token" }
    Write-Output "Restart persistence OK: onboarding=$($meAfter.Data.onboarding_status) agent_rev=$($agAfter.Data.revision)"
    Probe-Atlas $testEmail2 $orgId $agId
}
finally {
    if ($script:apiJob) {
        Stop-Job $script:apiJob -ErrorAction SilentlyContinue
        Remove-Job $script:apiJob -Force -ErrorAction SilentlyContinue
    }
    foreach ($v in @(
        "MONGODB_URI", "AUTH_WORKER_MONGODB_URI", "ATLAS_READONLY_URI",
        "RESEND_API_KEY", "RESEND_ALLOWED_RECIPIENTS",
        "TWOFACTOR_API_KEY", "TWOFACTOR_ALLOWED_NUMBERS", "TWOFACTOR_LIVE_ENABLED",
        "TWOFACTOR_ACCOUNT_COMPATIBILITY_CONFIRMED", "TWOFACTOR_TEMPLATE_APPROVAL_CONFIRMED",
        "AUTH_JWT_SECRET", "AUTH_OTP_SECRET", "AUTH_DELIVERY_ENCRYPTION_KEY", "PYTHONPATH",
        "RQ4A_CHALLENGE_ID"
    )) { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }
    $apiUri = $null; $workerUri = $null; $backupUri = $null
    $resendKey = $null; $twofactorKey = $null
    [System.GC]::Collect()
}
