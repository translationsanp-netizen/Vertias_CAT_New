#requires -Version 7.0
<#
.SYNOPSIS
  Creates a local, read-only export of the isolated TMU CAT staging Neon DB and R2 prefix.
.DESCRIPTION
  Uses pg_dump custom format and AWS CLI against Cloudflare R2. Credentials are
  requested interactively and held only in this PowerShell process environment.
  This script never uploads, deletes, syncs with --delete, or restores cloud data.
  The resulting local backup is NOT encrypted by this script.
#>
[CmdletBinding()]
param(
    [string]$BackupRoot = (Join-Path $env:USERPROFILE "TMU-CAT-Backups"),
    [string]$Bucket = "tmu-cat-staging-artifacts",
    [string]$Prefix = "tmu-cat-staging/",
    [string]$CloudflareAccountId = "a540b57d2b5dcb4c517554ae006e164a"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function ConvertFrom-SecurePrompt {
    param([Parameter(Mandatory)][Security.SecureString]$SecureValue)
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureValue)
    try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}

function Invoke-NativeChecked {
    param([Parameter(Mandatory)][string]$File, [Parameter(Mandatory)][string[]]$Arguments)
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$([IO.Path]::GetFileName($File)) failed with exit code $LASTEXITCODE."
    }
}

$pgDump = Get-Command pg_dump -ErrorAction SilentlyContinue
$pgRestore = Get-Command pg_restore -ErrorAction SilentlyContinue
$aws = Get-Command aws -ErrorAction SilentlyContinue
if (-not $pgDump -or -not $pgRestore) {
    throw "PostgreSQL client tools pg_dump and pg_restore are required on PATH. Install the PostgreSQL command-line tools, then reopen PowerShell."
}
if (-not $aws) {
    throw "AWS CLI v2 is required on PATH for the R2 S3-compatible read-only copy. Install AWS CLI v2, then reopen PowerShell."
}
if ([string]::IsNullOrWhiteSpace($CloudflareAccountId) -or $CloudflareAccountId -notmatch '^[a-f0-9]{32}$') {
    throw "Cloudflare account ID is not in the expected 32-character hexadecimal format."
}
if (-not $Prefix.EndsWith("/")) { $Prefix += "/" }

$stamp = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssZ")
$checkpoint = "tmu-cat-staging-$stamp"
$destination = Join-Path $BackupRoot $checkpoint
$dbDir = Join-Path $destination "database"
$objectsDir = Join-Path $destination "r2-objects"
New-Item -ItemType Directory -Path $dbDir,$objectsDir -Force | Out-Null

# Restrict the backup folder to the current Windows account.
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls $destination /inheritance:r /grant:r "$($identity):(OI)(CI)F" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Could not restrict backup-folder permissions with icacls." }

$previousEnv = @{}
foreach ($name in @("PGPASSWORD","PGSSLMODE","AWS_ACCESS_KEY_ID","AWS_SECRET_ACCESS_KEY","AWS_DEFAULT_REGION")) {
    $previousEnv[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
}

try {
    Write-Host "Enter the Neon staging connection URL (input is hidden). Do not paste it into chat or save it in a file."
    $dbUrlSecure = Read-Host "Neon staging DATABASE_URL" -AsSecureString
    $dbUrl = ConvertFrom-SecurePrompt $dbUrlSecure
    $dbUri = [Uri]$dbUrl
    if ($dbUri.Scheme -notin @("postgres","postgresql") -or -not $dbUri.Host -or -not $dbUri.UserInfo -or -not $dbUri.AbsolutePath.Trim("/")) {
        throw "The connection URL must be a PostgreSQL URL containing username, password, host, and database."
    }
    $userinfo = $dbUri.UserInfo.Split(":",2)
    if ($userinfo.Count -ne 2) { throw "The PostgreSQL URL does not contain a username/password pair." }
    $dbUser = [Uri]::UnescapeDataString($userinfo[0])
    $dbPassword = [Uri]::UnescapeDataString($userinfo[1])
    $dbName = [Uri]::UnescapeDataString($dbUri.AbsolutePath.TrimStart("/"))
    $dbPort = if ($dbUri.Port -lt 1) { 5432 } else { $dbUri.Port }
    $sslMode = "require"
    if ($dbUri.Query -match '(?:^|[?&])sslmode=([^&]+)') {
        $sslMode = [Uri]::UnescapeDataString($Matches[1])
    }
    if ($sslMode -notin @("require","verify-ca","verify-full")) {
        throw "Refusing a database connection that does not require TLS."
    }
    $env:PGPASSWORD = $dbPassword
    $env:PGSSLMODE = $sslMode
    $dbPassword = $null
    $dbUrl = $null

    $endpoint = "https://$CloudflareAccountId.r2.cloudflarestorage.com"
    $started = [DateTime]::UtcNow
    $dumpPath = Join-Path $dbDir "neon-staging.dump"
    Write-Host "Exporting PostgreSQL database (read-only logical dump)..."
    Invoke-NativeChecked $pgDump.Source @(
        "--host=$($dbUri.DnsSafeHost)", "--port=$dbPort", "--username=$dbUser",
        "--dbname=$dbName", "--no-password", "--format=custom", "--compress=6",
        "--file=$dumpPath"
    )
    Write-Host "Validating PostgreSQL archive structure..."
    $restoreList = & $pgRestore.Source --list $dumpPath 2>&1
    if ($LASTEXITCODE -ne 0 -or -not $restoreList) {
        throw "pg_restore could not read the dump archive."
    }
    # Do not expose the database password to the AWS CLI child process.
    $env:PGPASSWORD = $null
    $env:PGSSLMODE = $null

    Write-Host "Enter the R2 staging access key ID (input is hidden)."
    $r2KeySecure = Read-Host "R2 access key ID" -AsSecureString
    $env:AWS_ACCESS_KEY_ID = ConvertFrom-SecurePrompt $r2KeySecure
    $r2SecretSecure = Read-Host "R2 secret access key" -AsSecureString
    $env:AWS_SECRET_ACCESS_KEY = ConvertFrom-SecurePrompt $r2SecretSecure
    $env:AWS_DEFAULT_REGION = "auto"

    Write-Host "Reading the R2 object-key inventory (read-only)..."
    $remoteJson = & $aws.Source s3api list-objects-v2 --bucket $Bucket --prefix $Prefix --query "Contents[].Key" --output json --endpoint-url $endpoint --region auto
    if ($LASTEXITCODE -ne 0) { throw "Could not list the R2 staging prefix." }
    $remoteKeys = @($remoteJson | ConvertFrom-Json)
    $remoteKeys = @($remoteKeys | Where-Object { $_ })
    if ($remoteKeys.Count -eq 0) {
        throw "The configured R2 prefix contains no objects. Refusing to create an incomplete backup."
    }
    foreach ($key in $remoteKeys) {
        $relativeKey = $key.Substring($Prefix.Length)
        if ([string]::IsNullOrWhiteSpace($relativeKey) -or $relativeKey.Split("/") -contains ".." -or $relativeKey.StartsWith("/")) {
            throw "R2 inventory contains an unsafe or unexpected object key; refusing to copy."
        }
    }

    Write-Host "Copying R2 objects under s3://$Bucket/$Prefix (copy-only; no cloud writes)..."
    $sourceUri = "s3://$Bucket/$Prefix"
    Invoke-NativeChecked $aws.Source @(
        "s3","cp",$sourceUri,$objectsDir,"--recursive",
        "--endpoint-url",$endpoint,"--region","auto","--no-progress","--only-show-errors"
    )

    $localObjects = @(Get-ChildItem -LiteralPath $objectsDir -File -Recurse)
    if ($localObjects.Count -ne $remoteKeys.Count) {
        throw "R2 copy count does not match the source inventory (source=$($remoteKeys.Count), local=$($localObjects.Count)). Backup is incomplete."
    }
    $expectedRelative = @($remoteKeys | ForEach-Object { $_.Substring($Prefix.Length) } | Sort-Object)
    $actualRelative = @($localObjects | ForEach-Object { [IO.Path]::GetRelativePath($objectsDir,$_.FullName).Replace("\\","/") } | Sort-Object)
    $keyDiff = Compare-Object -ReferenceObject $expectedRelative -DifferenceObject $actualRelative -CaseSensitive
    if ($keyDiff) {
        throw "R2 source and local object-key inventories differ. Backup is incomplete."
    }

    $objectEntries = @(
        foreach ($file in ($localObjects | Sort-Object FullName)) {
            $relative = [IO.Path]::GetRelativePath($objectsDir,$file.FullName).Replace("\","/")
            [ordered]@{
                key = "$Prefix$relative"
                local_path = "r2-objects/$relative"
                size_bytes = $file.Length
                sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
            }
        }
    )
    $dumpHash = (Get-FileHash -LiteralPath $dumpPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $dumpSize = (Get-Item -LiteralPath $dumpPath).Length
    $ended = [DateTime]::UtcNow

    $manifest = [ordered]@{
        format = "tmu-cat-cloud-staging-backup-v1"
        checkpoint_id = $checkpoint
        created_at_utc = $started.ToString("o")
        completed_at_utc = $ended.ToString("o")
        consistency_status = "operator_reconciliation_required"
        scope = "isolated staging only"
        database = [ordered]@{
            provider = "Neon PostgreSQL"
            host = $dbUri.DnsSafeHost
            database_name = $dbName
            dump_file = "database/neon-staging.dump"
            size_bytes = $dumpSize
            sha256 = $dumpHash
            archive_validation = "pg_restore --list passed"
        }
        object_store = [ordered]@{
            provider = "Cloudflare R2"
            bucket = $Bucket
            prefix = $Prefix
            endpoint = $endpoint
            object_count = $objectEntries.Count
            objects = $objectEntries
        }
        tools = [ordered]@{
            pg_dump = ((& $pgDump.Source --version) -join " ").Trim()
            pg_restore = ((& $pgRestore.Source --version) -join " ").Trim()
            aws_cli = ((& $aws.Source --version) -join " ").Trim()
            powershell = $PSVersionTable.PSVersion.ToString()
        }
        notes = @(
            "This is a local staging backup, not an offsite backup.",
            "The dump and R2 copy were taken sequentially; reconcile artifact metadata and object hashes before treating them as one recoverable point.",
            "This script does not encrypt backup files. Store only on a BitLocker-protected or otherwise encrypted volume.",
            "No cloud objects, database records, buckets, or configuration were modified."
        )
    }
    $manifestPath = Join-Path $destination "manifest.json"
    $manifest | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $manifestPath -Encoding utf8
    $manifestHash = (Get-FileHash -LiteralPath $manifestPath -Algorithm SHA256).Hash.ToLowerInvariant()
    "$manifestHash  manifest.json" | Set-Content -LiteralPath (Join-Path $destination "manifest.sha256") -Encoding ascii

    Write-Host ""
    Write-Host "BACKUP EXPORT COMPLETE"
    Write-Host "Checkpoint: $checkpoint"
    Write-Host "Location:   $destination"
    Write-Host "DB SHA-256: $dumpHash"
    Write-Host "R2 objects: $($objectEntries.Count)"
    Write-Host "Manifest:   $manifestHash"
    Write-Host "IMPORTANT: Keep this folder private and encrypted at rest. No restore was performed."
}
finally {
    foreach ($name in $previousEnv.Keys) {
        [Environment]::SetEnvironmentVariable($name, $previousEnv[$name], "Process")
    }
    $dbPassword = $null
    $dbUrl = $null
    [GC]::Collect()
}
