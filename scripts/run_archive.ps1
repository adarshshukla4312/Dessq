# Runs Dessq verify-before-prune Cloudflare archive check.
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot
try {
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        uv run python scripts/archive_cloudflare.py --auto --prune
    } else {
        python scripts/archive_cloudflare.py --auto --prune
    }
} finally {
    Pop-Location
}
