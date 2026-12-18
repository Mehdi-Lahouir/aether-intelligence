$ErrorActionPreference = 'Stop'
$compose = @('compose','-f','compose.yaml','-f','compose.backup.yaml','--profile','drill')
$env:DRILL_PASSWORD = [guid]::NewGuid().ToString('N')
try {
    docker @compose up -d --wait --force-recreate drill-db drill-storage
    if ($LASTEXITCODE) { throw 'Drill dependencies failed' }
    docker @compose run --rm --no-deps -T restore
    if ($LASTEXITCODE) { throw 'Restore validation failed' }
} finally {
    docker @compose rm -sf drill-db drill-storage
    Remove-Item Env:DRILL_PASSWORD
}
