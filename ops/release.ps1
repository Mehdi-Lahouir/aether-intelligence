# Run from the repository root. No registry publishing or cloud credentials.
$ErrorActionPreference = 'Stop'
$env:COMPOSE_IGNORE_ORPHANS = 'true'
$stack = @('compose','-f','compose.yaml','-f','compose.ops.yaml','-f','compose.backup.yaml')
function Invoke-Stack {
    docker @stack @args
    if ($LASTEXITCODE) { throw "Compose failed ($LASTEXITCODE)" }
}
Invoke-Stack config --quiet
Invoke-Stack build api web worker relay indexer research migrate tests backup multilingual
Invoke-Stack run --rm -T tests
Invoke-Stack up -d --no-build --pull never
Invoke-Stack exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
Invoke-Stack exec -T backup python -u /recovery.py once
& ./ops/drill.ps1
& ./ops/stage.ps1
