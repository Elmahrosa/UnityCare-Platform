<#
.SYNOPSIS
    Deploy the UnityCare backend to Vercel with a Supabase database URL.

.DESCRIPTION
    1. Runs the backend test suite (aborts on failure).
    2. Prompts for the Supabase database password.
    3. Verifies the credentials locally with asyncpg before touching production.
    4. Replaces DATABASE_URL in Vercel production and redeploys.
    5. Smoke-tests /status, /health and /ready on the live deployment.

.EXAMPLE
    pwsh -File backend/scripts/deploy_backend.ps1

.NOTES
    Requires a populated backend/.venv and a logged-in Vercel CLI.
#>
[CmdletBinding()]
param(
    [string]$ProjectRef = "ipthuiyfwhxorgoaawcv",
    [string]$PoolerHost = "aws-1-eu-west-1.pooler.supabase.com",
    [int]$PoolerPort = 5432,
    [string]$PublicBaseUrl = "https://unity-care-backend.vercel.app",
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"

$BackendRoot = Split-Path -Parent $PSScriptRoot
Set-Location $BackendRoot

$Python = Join-Path $BackendRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { throw "Python venv not found at $Python" }

# 1. Tests first: never ship a red build.
if (-not $SkipTests) {
    Write-Host "`n=== pytest ===" -ForegroundColor Cyan
    & $Python -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "pytest failed (exit $LASTEXITCODE); aborting deployment" }
}

# 2. Prompt once, then wipe the plaintext copy of the password.
$secure = Read-Host "Enter the Supabase database password" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
if ([string]::IsNullOrWhiteSpace($plain)) { throw "Empty database password" }

$encodedPass = [uri]::EscapeDataString($plain)

# 3. Two flavours of the same URL:
#    $dbUrl     - what the app expects (SQLAlchemy async driver).
#    $rawPgUrl  - plain libpq DSN for asyncpg.connect() in the pre-flight test.
#                 asyncpg has no "+asyncpg" scheme and spells TLS as sslmode.
$dbUrl = "postgresql+asyncpg://postgres.$ProjectRef" + ":$encodedPass@$PoolerHost" + ":$PoolerPort/postgres?ssl=require"
$rawPgUrl = $dbUrl -replace '^postgresql\+asyncpg://', 'postgresql://'
$rawPgUrl = $rawPgUrl -replace '\?ssl=require$', '?sslmode=require'

# 4. Pre-flight: prove the password works before changing production.
Write-Host "`n=== Testing database login directly with asyncpg ===" -ForegroundColor Cyan
$env:TEST_DB_URL = $rawPgUrl
@'
import asyncio
import os

import asyncpg


async def main() -> None:
    conn = await asyncpg.connect(os.environ["TEST_DB_URL"], timeout=15)
    try:
        user = await conn.fetchval("select current_user")
        database = await conn.fetchval("select current_database()")
        print(f"LOGIN OK: user={user} database={database}")
    finally:
        await conn.close()


asyncio.run(main())
'@ | & $Python -
$testExit = $LASTEXITCODE
Remove-Item Env:TEST_DB_URL -ErrorAction SilentlyContinue
if ($testExit -ne 0) {
    throw "Database login failed. Reset the password in Supabase (Project Settings > Database) and try again."
}

# 5. Push the app-facing URL to Vercel production and redeploy.
Write-Host "`n=== Updating Vercel production DATABASE_URL ===" -ForegroundColor Cyan
vercel env rm DATABASE_URL --environment production --confirm-name DATABASE_URL
if ($LASTEXITCODE -ne 0) { throw "Could not remove the existing DATABASE_URL" }

# Piping is how `vercel env add` reads the value; otherwise it prompts.
$dbUrl | vercel env add DATABASE_URL --environment production
if ($LASTEXITCODE -ne 0) { throw "Could not add DATABASE_URL to Vercel" }

Write-Host "`n=== Deploying to production ===" -ForegroundColor Cyan
vercel --prod
if ($LASTEXITCODE -ne 0) { throw "vercel --prod failed" }

# 6. Smoke-test the live deployment.
Write-Host "`n=== Checking $PublicBaseUrl ===" -ForegroundColor Cyan
foreach ($path in "/status", "/health", "/ready") {
    try {
        $response = Invoke-WebRequest -Uri "$PublicBaseUrl$path" -UseBasicParsing -TimeoutSec 60
        Write-Host "$path -> $($response.StatusCode) $($response.Content)" -ForegroundColor Green
    } catch {
        $code = $_.Exception.Response.StatusCode.value__
        Write-Host "$path -> $code $($_.ErrorDetails.Message)" -ForegroundColor Red
    }
}
