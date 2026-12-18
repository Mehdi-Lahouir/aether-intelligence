param([string]$Release)
$ErrorActionPreference = 'Stop'
$compose = @('compose','-f','compose.yaml','-f','compose.stage.yaml')
function Confirm-DockerExit {
    if ($LASTEXITCODE -ne 0) { throw "Docker command failed ($LASTEXITCODE)" }
}
docker @compose up -d --wait cluster
Confirm-DockerExit
$node = docker @compose ps -q cluster
if ($node -notmatch '^[0-9a-f]{12,64}$') { throw 'No staging node' }
$kube = @('exec','-i',$node,'kubectl','--kubeconfig=/auth/local.kubeconfig')
Get-Content ops/cloud/workloads.yaml | docker @kube apply --dry-run=server -f -
Confirm-DockerExit
docker @kube create namespace aether-stage --dry-run=client -o json | docker @kube apply -f -
Confirm-DockerExit
Get-Content ops/stage.py | docker @compose exec -T api python - secret | docker @kube -n aether-stage apply --server-side -f -
Confirm-DockerExit
$env:TF_VAR_hosts = Get-Content ops/stage.py | docker @compose exec -T api python - hosts
Confirm-DockerExit
if (!$Release) {
    $ids = foreach ($service in 'api','web') {
        $container = docker @compose ps -q $service
        docker inspect --format '{{.Image}}' $container
        Confirm-DockerExit
    }
    $Release = $ids[0].Substring(7,12)+$ids[1].Substring(7,12)
    docker tag $ids[0] "aether-api:$Release"
    Confirm-DockerExit
    docker tag $ids[1] "aether-web:$Release"
    Confirm-DockerExit
}
if ($Release -cnotmatch '^[0-9a-f]{24}$') { throw 'Invalid release' }
# Keep binary image streams out of PowerShell text pipelines.
$stream = "docker image save aether-api:$Release aether-web:$Release | docker exec -i $node ctr images import -"
if ($env:OS -eq 'Windows_NT') { cmd.exe /d /c $stream } else { bash -o pipefail -c $stream }
Confirm-DockerExit
$tf = @('run','--rm','--no-deps','-T','-e','TF_VAR_hosts','-e',"TF_VAR_release=$Release",'tf')
docker @compose @tf init -input=false
Confirm-DockerExit
docker @compose @tf fmt -check
Confirm-DockerExit
docker @compose @tf validate
Confirm-DockerExit
docker @compose @tf apply -input=false -auto-approve
Confirm-DockerExit
docker @kube -n aether-stage rollout status deployment/aether --timeout=120s
Confirm-DockerExit
docker @compose exec -T api python -c "from urllib.request import urlopen; print(urlopen('http://cluster:30420/api/v1/health/ready',timeout=10).read()); assert b'<html' in urlopen('http://cluster:30420/').read()"
Confirm-DockerExit
Write-Output "Staged $Release"
