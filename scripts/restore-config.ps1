#!/usr/bin/env pwsh
<#
.SYNOPSIS
  Restores a previously exported ERP config backup into AgentTrust.

.USAGE
  .\scripts\restore-config.ps1 -BackupDir .\config-backup\2026-11-25_1430
#>
param(
    [Parameter(Mandatory)]
    [string]$BackupDir
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$PgContainer = "agenttrust-postgres-1"
$PgUser      = "agenttrust"
$PgDb        = "agenttrust"

function Run-Query([string]$sql) {
    docker exec $PgContainer psql -U $PgUser -d $PgDb -t -A -c $sql
}

function Import-JsonTable([string]$table, [string]$file) {
    if (-not (Test-Path $file)) { Write-Host "  Skipping $table (file not found)"; return }
    $json = Get-Content $file -Raw
    if ($json.Trim() -eq "[]" -or $json.Trim() -eq "null") { Write-Host "  Skipping $table (empty)"; return }
    # Use json_populate_recordset to insert from JSON array
    $sql = "INSERT INTO $table SELECT * FROM json_populate_recordset(null::$table, '$($json.Replace("'","''"))') ON CONFLICT DO NOTHING;"
    Run-Query $sql | Out-Null
    Write-Host "  Restored $table"
}

Write-Host "`nAgentTrust — restore config from backup" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "Backup dir: $BackupDir"

try { Run-Query "SELECT 1;" | Out-Null }
catch { Write-Error "Cannot reach $PgContainer. Run: docker compose up -d"; exit 1 }

Import-JsonTable "connectors"              (Join-Path $BackupDir "connectors.json")
Import-JsonTable "connector_endpoint_groups" (Join-Path $BackupDir "connector_endpoint_groups.json")
Import-JsonTable "policies"               (Join-Path $BackupDir "policies.json")
Import-JsonTable "auth_providers"         (Join-Path $BackupDir "auth_providers.json")
Import-JsonTable "auth_adapters"          (Join-Path $BackupDir "auth_adapters.json")
Import-JsonTable "identity_providers"     (Join-Path $BackupDir "identity_providers.json")

Write-Host "`nRestore complete." -ForegroundColor Green
Write-Host "Note: users are NOT restored (re-create them manually or via POST /v1/auth/users)."
Write-Host "Note: indexed document chunks are NOT restored — re-sync the connector to re-index."
