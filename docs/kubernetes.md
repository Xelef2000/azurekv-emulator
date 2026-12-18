# Kubernetes development deployment

**Testing only.** This is a single-instance emulator with unencrypted private keys
and public default credentials. ClusterIP is not an authentication or network
isolation boundary. Keep both ports reachable only from trusted test workloads;
use namespace/network isolation appropriate to your cluster. Do not use an Ingress,
LoadBalancer or public NodePort. The HTTP identity endpoint issues reusable bearer
tokens. Custom credentials do not make this a production Key Vault replacement.

The chart source lives in this repository. Releases publish a `.tgz` on GitHub and
an OCI chart alongside the container image on GHCR; no GitHub Pages index is needed.
The following remote command requires a successfully published release and public
GHCR packages:

```sh
helm install azurekv oci://ghcr.io/xelef2000/azurekv-emulator/charts/azurekv-emulator \
  --version 0.1.0 --namespace testing --create-namespace
# Or install directly from a checkout:
helm install azurekv ./charts/azurekv-emulator --namespace testing --create-namespace
kubectl -n testing rollout status deployment/azurekv
```

The default service and certificate hostname is
`azurekv.testing.svc.cluster.local`. For OpenBao:

```hcl
seal "azurekeyvault" {
  vault_name = "azurekv"
  resource = "testing.svc.cluster.local:8443"
  key_name = "openbao"
  auth_method = "managed_identity"
  client_id = "local-openbao"
}
```

Set these environment variables on the **OpenBao workload**:

```text
IDENTITY_ENDPOINT=http://azurekv.testing.svc.cluster.local:8081/metadata/identity/oauth2/token
IDENTITY_HEADER=local-emulator-identity
SSL_CERT_FILE=/etc/azurekv/tls.crt
NO_PROXY=azurekv.testing.svc.cluster.local,localhost,127.0.0.1
```

Copy the emulator's public TLS certificate and mount it read-only into OpenBao:

```sh
POD=$(kubectl -n testing get pods -l app.kubernetes.io/instance=azurekv -o jsonpath='{.items[0].metadata.name}')
kubectl -n testing exec "$POD" -- cat /data/tls.crt > /tmp/azurekv-tls.crt
kubectl -n testing create configmap azurekv-ca --from-file=tls.crt=/tmp/azurekv-tls.crt
```

Mount that ConfigMap at `/etc/azurekv` in the OpenBao Pod specification. Never copy
`tls.key` or the contents of `/data/keys` into the repository or ConfigMap. If a
cluster uses a different DNS suffix, set `publicUrl` before the first start and
adjust `vault_name`, `resource` and `IDENTITY_ENDPOINT` to match it. The generated
certificate is reused, so changing the URL later requires provisioning a matching
certificate/key in the existing state without removing the sealing keys.

## Chart settings

| Value | Default | Purpose |
| --- | --- | --- |
| `image.repository` | `ghcr.io/xelef2000/azurekv-emulator` | Container repository |
| `image.tag` | Chart appVersion | Released image version |
| `imagePullSecrets` | `[]` | Optional registry credentials |
| `publicUrl` | Release and namespace service DNS URL | API key IDs and certificate hostname |
| `keyName` | `openbao` | Emulated RSA key name |
| `existingSecret` | empty | Secret with `AZUREKV_TOKEN` and `IDENTITY_HEADER` |
| `persistence.enabled` | `true` | Persist certificate and keys |
| `persistence.size` | `1Gi` | State PVC request |
| `persistence.storageClass` | empty | Cluster default storage class |
| `resources` | See values.yaml | CPU/memory requests and limits |

Custom credentials may be provided in an existing Kubernetes Secret; configure the
same identity header on the OpenBao workload. Avoid committing secret manifests.
The pod runs as UID/GID 10001 with a read-only root filesystem. Storage must support
`fsGroup: 10001` or be pre-provisioned with matching permissions. A default storage
class or suitable PV is required when persistence is enabled.

There is exactly one replica and upgrades use Recreate because the state directory
has no cross-process coordination. The PVC is retained on uninstall to reduce
accidental loss. Reinstalling with the same release name may require manually
reusing/adopting the retained PVC; inspect it before reinstalling. Back up the
whole volume and keep all old key versions. Only delete the PVC when no associated
OpenBao data is needed. `persistence.enabled=false` uses `emptyDir` and loses keys
when the pod is replaced; it is suitable only for disposable tests.
