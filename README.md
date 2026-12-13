# Observable Password Checker

A password-checking web app built as three Python microservices plus Redis, deployed on a
kubeadm Kubernetes cluster and observed end to end with OpenTelemetry, Prometheus, and Grafana.

CNIT 48101 final project, Luke Spranza (lspranza@purdue.edu)

## Repository layout

```
gateway/            Flask gateway: web form, input validation, parallel calls to both backends
strength-service/   Flask service: zxcvbn strength score and crack time
breach-service/     Flask service: breach-list lookup in Redis (seeds wordlist.txt at startup)
k8s/                Kubernetes manifests, applied in numeric order
k8s/dashboards/     Grafana dashboard JSON (pwcheck.json)
scripts/            traffic.sh (load generator), show-trace.sh (prints one end-to-end trace)
```

Each service folder holds `app.py`, `telemetry.py` (shared OpenTelemetry setup), `requirements.txt`,
and a `Dockerfile`.

## Prerequisites

- A Kubernetes cluster (built here with kubeadm v1.37: 1 control plane, 2 workers, containerd)
- Calico CNI (required: it enforces the NetworkPolicy)
- MetalLB with an address pool (this cluster uses 44.41.4.200-44.41.4.220)
- Docker with buildx on the build machine, and a Docker Hub account
- `kubectl` access to the cluster

## 1. Build and push the images

Run from the repository root. `--platform linux/amd64` is required when building on an ARM
machine (such as an Apple M1) for x86 nodes.

```bash
docker login
for svc in gateway strength-service breach-service; do
  name=${svc%-service}
  docker buildx build --platform linux/amd64 -t lspranza/pwcheck-$name:v2 --push ./$svc
done
```

Use a new tag (v3, v4, ...) for every rebuild and update the image line in the matching manifest,
so the nodes pull the new image instead of a cached one.

## 2. Create the Grafana admin Secret

The Secret manifest is not committed because it contains the password. Generate it locally:

```bash
kubectl create secret generic grafana-admin -n pwcheck \
  --from-literal=password='CHOOSE-A-PASSWORD' \
  --dry-run=client -o yaml > k8s/05-grafana-secret.yaml
chmod 600 k8s/05-grafana-secret.yaml
```

## 3. Create the dashboard ConfigMap

```bash
kubectl create configmap grafana-dashboards -n pwcheck \
  --from-file=pwcheck.json=k8s/dashboards/pwcheck.json \
  --dry-run=client -o yaml > k8s/65-grafana-dashboards.yaml
```

## 4. Deploy

```bash
kubectl apply -f k8s/ --dry-run=server     # optional: validate everything first
kubectl apply -f k8s/
kubectl -n pwcheck get pods -w             # Ctrl+C once all 10 pods are 1/1 Running (~30 s)
```

Manifests, in apply order:

| File | Creates |
| --- | --- |
| 00-namespace.yaml | Namespace `pwcheck` |
| 05-grafana-secret.yaml | Grafana admin password (generated in step 2) |
| 10-strength.yaml | strength-service Deployment (2 replicas) + ClusterIP Service |
| 20-redis.yaml | Redis Deployment (1) + ClusterIP Service |
| 30-breach.yaml | breach-service Deployment (2) + ClusterIP Service |
| 40-gateway.yaml | gateway Deployment (2) + LoadBalancer Service (80 -> 5000) |
| 50-otel-collector.yaml | Collector config, Deployment, Service (4317, 4318, 8889) |
| 60-prometheus.yaml | Scrape config, Deployment, Service (9090) |
| 65-grafana-dashboards.yaml | Dashboard ConfigMap (generated in step 3) |
| 70-grafana.yaml | Data source + provider ConfigMaps, Deployment, LoadBalancer Service (80 -> 3000) |
| 80-networkpolicy.yaml | Allows only `app=breach-service` to reach Redis on TCP 6379 |

## 5. Verify

```bash
kubectl -n pwcheck get pods -o wide        # pods spread across both workers
kubectl -n pwcheck get svc                 # EXTERNAL-IP only on gateway and grafana
```

- Web app: `http://<gateway EXTERNAL-IP>` (44.41.4.200 here)
- Grafana: `http://<grafana EXTERNAL-IP>` (44.41.4.201 here), user `admin`, password from step 2,
  dashboard "Password Checker - Observability"

API check:

```bash
curl -s -X POST http://44.41.4.200/check -H 'Content-Type: application/json' -d '{"password":"password123"}'
# {"breached":true,"strength":{"crack_time":"less than a second","label":"Very weak","score":0},"unavailable":[]}

curl -s -X POST http://44.41.4.200/check -H 'Content-Type: application/json' -d '{"password":""}'
# 400 {"error":"password required"}
```

## 6. Generate traffic and view telemetry

```bash
./scripts/traffic.sh http://44.41.4.200 600   # ~5 req/s for 10 minutes: 40% weak, 40% strong, 20% invalid
```

Start traffic at least a minute before opening the dashboard: rate panels need two samples of each
counter before they show values.

Print one request traced end to end (run on a machine with kubectl access, with traffic running):

```bash
./scripts/show-trace.sh
```

## 7. Test the NetworkPolicy

```bash
kubectl -n pwcheck get networkpolicy
kubectl -n pwcheck exec deploy/gateway -- python -c "import socket; socket.create_connection(('redis',6379),3); print('connected')"
# TimeoutError: timed out   (blocked)
kubectl -n pwcheck exec deploy/breach-service -- python -c "import socket; socket.create_connection(('redis',6379),3); print('connected')"
# connected                 (allowed)
```

## 8. Scale

```bash
kubectl -n pwcheck scale deploy/gateway --replicas=3
kubectl -n pwcheck get pods -l app=gateway -o wide
```

## 9. Tear down

```bash
kubectl delete namespace pwcheck
```

This removes every resource in the app and releases both LoadBalancer IPs. Redis, Prometheus, and
Grafana use temporary storage, so nothing persists; `kubectl apply -f k8s/` redeploys identically.

## Troubleshooting

| Symptom | Check | Fix |
| --- | --- | --- |
| Grafana pod restarts | `kubectl -n pwcheck describe pod -l app=grafana` shows `OOMKilled` | Raise its memory limit (set to 1Gi in 70-grafana.yaml) |
| Dashboard panels empty | Is traffic running? | Run `scripts/traffic.sh`; wait 30-60 s |
| `"unavailable":["breach"]` in responses | `kubectl -n pwcheck logs deploy/breach-service` | Redis down or breach list not seeded; check the Redis pod |
| Pods stuck in `ImagePullBackOff` | `kubectl -n pwcheck describe pod <pod>` | Image tag missing on Docker Hub, or built for the wrong architecture |
