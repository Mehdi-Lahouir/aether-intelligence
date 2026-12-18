# Local deployment and recovery

The local release pipeline uses Docker Desktop Linux containers. Run PowerShell from the project root. Docker pulls the tool images and installs dependencies inside containers. No cloud account, external registry publishing or host language installation is needed.

## Release

Start the [development stack](../README.md#local-development) first. On a new machine, prepare the optional monitoring images once.

~~~powershell
if (!(Select-String -Quiet -Path .env -Pattern '^GRAFANA_PASSWORD=')) {
  Add-Content -Encoding ascii .env "GRAFANA_PASSWORD=$([guid]::NewGuid().ToString('N'))"
}
docker compose -f compose.yaml -f compose.ops.yaml pull prometheus grafana
./ops/release.ps1
~~~

Existing GitHub Actions run backend and frontend CI. The local release command builds Docker images, runs the backend tests, updates Compose, checks alert rules, snapshots data, restores it into an isolated network and deploys a Kubernetes revision through Terraform. A failed gate stops subsequent steps. The existing Compose migration job runs before tests. Take a separate snapshot before schema changes. The pipeline requires the existing model volumes and a trusted Docker host.

The staging cluster is a privileged single-node k3s container with no published Kubernetes port. Its node data, kubeconfig and Terraform state live in named volumes. The script imports tagged API and web images through a binary Docker pipe and creates an API Secret over stdin. Terraform manages the Deployment and Service. Both containers share a pod. The web proxy points at the API on loopback. The deployment uses the development database, identity, inference and workers. Test writes affect that environment. Keep real data out of this stack.

The browser stays on [localhost:4200](http://localhost:4200) for the existing Keycloak callback. The Kubernetes service is internal. Check it from Docker.

~~~powershell
docker compose exec -T api python -c "from urllib.request import urlopen;print(urlopen('http://cluster:30420/api/v1/health/ready').read())"
docker compose -f compose.yaml -f compose.stage.yaml exec -T cluster kubectl --kubeconfig=/auth/local.kubeconfig -n aether-stage get pods
~~~

Rerun ./ops/stage.ps1 when Compose dependency IPs change. The script discovers the current addresses and generates pod host aliases. After credential rotation, restart the deployment to pick up updated environment variables.

## Operations

- [Grafana](http://localhost:3000/d/aether) permits local anonymous viewing. The admin password is stored in the ignored .env file. Keep these loopback ports private.
- [Prometheus alerts](http://localhost:9090/alerts) show unhealthy dependencies, queued work older than two minutes, dead letters, failed model calls and elevated API p95. Alerts stay local. No email or paging service is configured.
- The API returns X-Trace-ID. Match it against JSON events in Docker logs. Model calls use the same trace ID. Upload events carry an ingestion ID to match worker logs. These are structured log traces. Request timings stop at response headers. The dashboard covers the Compose API and dependencies.
- For DeadLetters, inspect the failed ingestion error code. Invalid documents need a corrected version. Check dependencies before retrying operational failures. A historical dead letter can keep the alert active. Preserve evidence before clearing any queue.

~~~powershell
docker compose logs --since 15m api worker
docker compose -f compose.yaml -f compose.backup.yaml logs --tail 10 backup
~~~

## Backup and restore

The backup service runs at startup and every 24 hours while Docker is running. It retains seven completed snapshots in the snapshots Docker volume. Each contains a PostgreSQL custom dump and immutable MinIO document bodies visible in the same exported database snapshot. The job checks each SHA-256 and publishes a complete directory by atomic rename.

~~~powershell
docker compose -f compose.yaml -f compose.backup.yaml exec -T backup python -u /recovery.py once
./ops/drill.ps1
~~~

The drill mounts snapshots read-only and restores the newest into fresh PostgreSQL and MinIO containers on an internal network. It verifies the dump checksum, selected table counts, pgvector query and every restored object by reading it back. The two containers use temporary storage and are removed after the check. Recovery roles have login disabled.

This covers application data. Keycloak identities, credentials, broker queues, dashboards and model files are outside the snapshots. A full disaster recovery plan also needs identity backups, encrypted off-device copies, credential recovery and reconciliation of in-flight jobs. Avoid volume deletion. A local Docker volume alone cannot recover from disk loss.

## Rollback

List locally retained release tags and select the last healthy pair. Save its 24-character tag before each deployment.

~~~powershell
docker image ls aether-api --format '{{.Tag}}'
./ops/stage.ps1 -Release <previous-tag>
~~~

Replace the placeholder with the tag. Terraform reapplies the matching API and web images, waits for rollout and probes readiness through the web proxy. Check the dashboard and logs. A staging rollback leaves the Compose services, database and identity unchanged. For Compose, rebuild the last compatible source revision and rerun the pipeline. If a schema is incompatible, stop writes and validate the matching backup in isolation before planning a cutover. No automatic live data replacement is performed.

## Cloud preparation

[Managed Kubernetes templates](../ops/cloud/workloads.yaml) define private web and API services with placeholder images. The pipeline checks these manifests with a server-side dry run in local k3s. There is no cloud apply step. Before using a managed cluster, supply registry digests, secrets, TLS, a real identity issuer and browser origins, internal service DNS, managed data services and worker capacity. Review the [architecture limitations](architecture.md) and cost estimates before provisioning.
