#!/usr/bin/env pwsh
<#
.SYNOPSIS
  Exports ERP connector config (connectors, policies, auth providers/adapters,
  identity providers, users) to JSON files, then resets all runtime data so
  AgentTrust is clean for a different system.

.USAGE
  Start Docker first:  docker compose up -d
  Then run:            .\scripts\save-erp-config.ps1
  To skip the reset:   .\scripts\save-erp-config.ps1 -ExportOnly
#>
param(
    [switch]$ExportOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$BackupDir = Join-Path $PSScriptRoot "..\config-backup\$(Get-Date -Format 'yyyy-MM-dd_HHmm')"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

$PgContainer = "agenttrust-postgres-1"   # adjust if your container name differs
$PgUser      = "agenttrust"
$PgDb        = "agenttrust"

function Run-Query([string]$sql) {
    docker exec $PgContainer psql -U $PgUser -d $PgDb -t -A -c $sql
}

function Export-Table([string]$table, [string]$where = "1=1") {
    $out = Join-Path $BackupDir "$table.json"
    $sql = "SELECT json_agg(t) FROM (SELECT * FROM $table WHERE $where) t;"
    $result = Run-Query $sql
    if ($result -eq "" -or $result -eq $null) { $result = "[]" }
    # psql returns \n then result then \n — trim it
    $result.Trim() | Set-Content -Encoding utf8 $out
    Write-Host "  Exported $table  →  $out"
}

Write-Host "`nAgentTrust — ERP config export" -ForegroundColor Cyan
Write-Host "================================" -ForegroundColor Cyan

# --- 1. Verify container is reachable ---
try {
    Run-Query "SELECT 1;" | Out-Null
} catch {
    Write-Error "Cannot reach $PgContainer. Is Docker running? Run: docker compose up -d"
    exit 1
}

# --- 2. Export config tables ---
Write-Host "`nExporting config tables to: $BackupDir"

Export-Table "connectors"
Export-Table "connector_endpoint_groups"
Export-Table "policies"
Export-Table "auth_providers"
Export-Table "auth_adapters"
Export-Table "identity_providers"
# Export users minus passwords (bcrypt hashes stay, but flag them)
$userSql = "SELECT json_agg(t) FROM (SELECT id, tenant_id, email, roles, department, region, is_active, created_at FROM users) t;"
(Run-Query $userSql).Trim() | Set-Content -Encoding utf8 (Join-Path $BackupDir "users_no_passwords.json")
Write-Host "  Exported users (without password hashes)  →  users_no_passwords.json"

# ERP seed data is already in demo-erp/main.py — just note that
Write-Host "  ERP seed data is in demo-erp/main.py (already in git — no export needed)"

Write-Host "`nBackup saved to: $BackupDir" -ForegroundColor Green

if ($ExportOnly) {
    Write-Host "`n-ExportOnly flag set — skipping reset." -ForegroundColor Yellow
    exit 0
}

# --- 3. Confirm reset ---
Write-Host ""
Write-Host "WARNING: This will TRUNCATE all runtime data:" -ForegroundColor Red
Write-Host "  document_chunks, documents, connector_sync_logs, connector_endpoint_groups," -ForegroundColor Red
Write-Host "  connectors, approval_tasks, audit_events, agent_runs, agents," -ForegroundColor Red
Write-Host "  policies, auth_providers, auth_adapters, identity_providers," -ForegroundColor Red
Write-Host "  users (all except the default admin will be re-seeded on restart)" -ForegroundColor Red
Write-Host ""
$confirm = Read-Host "Type YES to proceed"
if ($confirm -ne "YES") {
    Write-Host "Aborted." -ForegroundColor Yellow
    exit 0
}

# --- 4. Truncate all runtime tables (order respects FK constraints) ---
Write-Host "`nTruncating runtime tables..." -ForegroundColor Cyan

$truncateSql = @"
BEGIN;

-- Vectors / RAG
TRUNCATE TABLE document_chunks  CASCADE;
TRUNCATE TABLE documents         CASCADE;

-- Connector runtime
TRUNCATE TABLE connector_sync_logs        CASCADE;
TRUNCATE TABLE connector_endpoint_groups  CASCADE;
TRUNCATE TABLE connectors                 CASCADE;

-- Approvals + orchestration
TRUNCATE TABLE approval_tasks  CASCADE;
TRUNCATE TABLE agent_runs      CASCADE;
TRUNCATE TABLE agents          CASCADE;

-- Audit (hash chain resets on next write)
TRUNCATE TABLE audit_events  CASCADE;

-- Policies
TRUNCATE TABLE policies  CASCADE;

-- Auth config
TRUNCATE TABLE identity_providers  CASCADE;
TRUNCATE TABLE auth_adapters       CASCADE;
TRUNCATE TABLE auth_providers      CASCADE;

-- Users (keep the tenant; backend re-seeds admin on startup)
TRUNCATE TABLE users  CASCADE;

COMMIT;
"@

Run-Query $truncateSql | Out-Null
Write-Host "  All tables truncated." -ForegroundColor Green

# --- 5. Restart backend so it re-seeds the default admin ---
Write-Host "`nRestarting backend to re-seed default admin..."
docker compose restart backend 2>&1 | Out-Null
Start-Sleep -Seconds 5
Write-Host "  Backend restarted." -ForegroundColor Green

Write-Host @"

Done!
  Config backup : $BackupDir
  AgentTrust    : clean slate — default admin re-seeded on startup.

Next steps:
  1. Log in at http://localhost:3000 (admin@agenttrust.io / Admin1234!)
  2. Add your new connector under Settings → Connectors
  3. Upload your documents under Documents → Upload
  4. Create policies under Access Control

To restore the ERP config later:
  Run .\scripts\restore-config.ps1 -BackupDir "$BackupDir"
"@ -ForegroundColor Cyan
