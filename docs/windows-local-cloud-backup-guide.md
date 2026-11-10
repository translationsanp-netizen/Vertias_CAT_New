# Windows operator guide — local cloud staging backup

**Status:** implementation prepared for review; no backup has been run.  
**Scope:** isolated TMU CAT staging only.  
**Script:** `scripts/backup_cloud_staging.ps1`

## What it does

The script creates a timestamped folder under `%USERPROFILE%\TMU-CAT-Backups` containing:

- A PostgreSQL custom-format logical dump from the Neon staging database, validated with `pg_restore --list`.
- A read-only copy of every object under the configured Cloudflare R2 staging prefix.
- A JSON manifest with the database dump SHA-256, each local object's SHA-256 and key mapping, source inventory count, timestamps, and tool versions.
- A SHA-256 sidecar for the manifest.

It checks the remote R2 key inventory against the downloaded local inventory and fails if counts or relative keys differ. The script uses copy operations only. It does not upload, delete, restore, change Neon, or modify R2.

## Important limitations

- This is a **local interim staging backup**, not offsite disaster recovery.
- The database dump and R2 copy are taken sequentially. The manifest deliberately labels the checkpoint `operator_reconciliation_required`; do not call it a fully consistent recovery point until database artifact metadata has been reconciled against the copied objects.
- The script does not encrypt files. Use a BitLocker-protected or otherwise encrypted local volume and restrict access to the backup folder. Do not store this backup in a public/shared folder.
- No backup or restore has yet been executed or evidenced by this document.
- Never use production/TMU client data or production credentials in this staging procedure.

## Prerequisites

Install these tools on the Windows computer and reopen PowerShell:

1. PostgreSQL command-line tools containing `pg_dump` and `pg_restore` (major version compatible with the Neon PostgreSQL server; PostgreSQL 17 client tools are suitable for this staging setup).
2. AWS CLI v2 (used only as an S3-compatible client for Cloudflare R2).
3. PowerShell 7 or later.

Check availability:

```powershell
$PSVersionTable.PSVersion
Get-Command pg_dump, pg_restore, aws
```

If a command is missing, stop and install the relevant official tool; do not try to work around it by pasting credentials into a command.

## Run

From the repository root in PowerShell 7:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\backup_cloud_staging.ps1
```

The script prompts interactively (hidden input) for:

- The Neon **staging** database connection URL.
- A Cloudflare R2 access key ID scoped to read/list access for the staging artifact bucket.
- The corresponding R2 secret access key.

Use the Neon staging connection string from the Neon Console and the R2 credentials created for the staging bucket. Never paste either credential into ChatGPT, a GitHub issue, a source file, or a command line. Credentials are placed in process environment variables only for the child tools and restored/cleared when the script exits. They are not written into the backup manifest.

The configured target is the staging bucket `tmu-cat-staging-artifacts`, prefix `tmu-cat-staging/`, under the existing Cloudflare account. Review these values in the script before running if the staging topology has changed.

## Expected result

The script prints a checkpoint ID and local folder path. Preserve the complete folder, including:

- `database/neon-staging.dump`
- `r2-objects/...`
- `manifest.json`
- `manifest.sha256`

Do not send the dump, artifacts, connection string, or access keys in chat. If the script stops with an error, share only the error text with secrets and local usernames/paths redacted.

## After the first export

The first successful export only closes the initial export/integrity evidence portion of Stage G. It does not close the isolated restore gate. The next step is a separate, explicitly isolated recovery target and a read-only reconciliation of artifact registry records to the local object hashes. Never restore over the live staging Neon branch or primary R2 bucket during a rehearsal.
