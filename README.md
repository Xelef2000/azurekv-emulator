# Azure Key Vault emulator for OpenBao

> **DEVELOPMENT AND TESTING ONLY. Never use with production secrets or expose
> this service publicly. Public test credentials and unencrypted private keys
> are intentional limitations. This is not an Azure Key Vault replacement.**

Python implementation of the Azure Key Vault API subset used by OpenBao's
`seal "azurekeyvault"` stanza. Includes TLS, persistent versioned RSA keys,
key lookup, RSA-OAEP / RSA-OAEP-256 wrap/unwrap and encrypt/decrypt, and a local
App Service managed identity token endpoint. No Azure account is required.

This is a development emulator. Its default credentials are public test values,
private keys are stored unencrypted with mode 0600, and it does not implement Azure
RBAC, Entra ID, secrets, certificates, deletion, or the complete Key Vault API.
Keep it on a trusted development network. Back up the emulator state: losing its
keys prevents OpenBao from auto-unsealing.

## Install

Requires Python 3.11+ and an OpenBao build containing the Azure Key Vault seal.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
```

## Run locally

From this directory, start the emulator:

```sh
azurekv-emulator
```

On first start it creates `.state/emulator/tls.crt`, `tls.key`, and `keys/`.
The certificate is self-signed with an IP SAN for `127.0.0.1`. Restarting reuses
both certificate and sealing keys. The HTTPS API listens on port 8443; the local
managed identity endpoint listens on HTTP port 8081.

In another terminal, from this directory:

```sh
export IDENTITY_ENDPOINT=http://127.0.0.1:8081/metadata/identity/oauth2/token
export IDENTITY_HEADER=local-emulator-identity
export SSL_CERT_FILE="$PWD/.state/emulator/tls.crt"
export NO_PROXY=127.0.0.1,localhost
bao server -config=examples/openbao.hcl
```

Then initialize it once:

```sh
export BAO_ADDR=http://127.0.0.1:8200
bao operator init -recovery-shares=1 -recovery-threshold=1
bao status
```

Save the recovery key and root token securely. Stop and restart the OpenBao
server with the same configuration and environment; it should automatically
unseal using the emulator. Recovery keys are not ordinary Shamir unseal keys.
The sample disables mlock and listener TLS for a loopback development server.

The sample's `vault_name = "127"` and `resource = "0.0.1:8443"` produce
`https://127.0.0.1:8443/` because the Azure wrapper constructs its URL as
`https://<vault_name>.<resource>/`. Authentication uses `managed_identity` with
a test client ID. `IDENTITY_ENDPOINT` and `IDENTITY_HEADER` direct the Azure SDK
to the local App Service identity emulator, avoiding real Azure authentication.

## Tests

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 scripts/test_openbao.py
```

The first command tests handlers without network sockets, including authentication,
bad requests, key rotation, and decrypting with a persisted older key version.
The integration test starts real emulator and OpenBao processes on loopback ports
18443, 18081, 18200 and 18201, initializes OpenBao, writes a secret, restarts both
processes, and verifies automatic unsealing and secret recovery. It uses a temporary
directory, prints logs on failure, and cleans up processes and state. It requires
permission to create local sockets. It does not print the root token or recovery key.


## Key rotation

Stop the emulator before rotating, then restart it:

```sh
azurekv-emulator --rotate
```

This adds a version and changes the latest pointer; existing versions remain
available to decrypt existing OpenBao data. Do not delete old versions.

## Using several OpenBao nodes

All nodes must reach the same emulator HTTPS endpoint and trust its certificate.
For example, use a DNS name `keyvault.dev.example` resolving to your emulator host:

```sh
azurekv-emulator --host 0.0.0.0 --public-url https://keyvault.dev.example:8443
```

Use a fresh state directory or provision a matching `tls.crt` / `tls.key` when
changing the hostname. Configure each node with `vault_name = "keyvault"`,
`resource = "dev.example:8443"`, and the same `key_name = "openbao"` plus
`auth_method = "managed_identity"` and `client_id = "local-openbao"`.
Set each node's `IDENTITY_ENDPOINT` to the emulator host on port 8081, set
`IDENTITY_HEADER`, and install the emulator certificate through `SSL_CERT_FILE`.
Configure OpenBao's Raft storage, listeners, addresses and node IDs as usual;
`examples/openbao.hcl` uses single-node file storage for the local smoke test.
The identity endpoint sends bearer tokens over HTTP, so remote use requires a
trusted isolated network. This emulator is a single service, not an HA key store.

Override `AZUREKV_TOKEN` and `IDENTITY_HEADER` on the emulator to change its test
credentials. Set the matching `IDENTITY_HEADER` on every OpenBao node.

Protocol references: [OpenBao Azure seal configuration](https://openbao.org/docs/configuration/seal/azurekeyvault/)
and the [Azure wrapper implementation](https://github.com/openbao/go-kms-wrapping/blob/main/wrappers/azurekeyvault/azurekeyvault.go).

## Docker

Build and test locally before use (requires a running Docker daemon):

```sh
docker build -t azurekv-emulator:test .
python3 scripts/test_container.py azurekv-emulator:test
docker volume create azurekv-state
docker run --rm --name azurekv \
  -p 127.0.0.1:8443:8443 -p 127.0.0.1:8081:8081 \
  -v azurekv-state:/data azurekv-emulator:test
```

The image runs as UID/GID 10001. A named volume preserves keys and the certificate.
For a bind mount, pre-create the directory writable by UID 10001. Never delete state
while associated OpenBao data is still needed. Copy the public certificate for the
local OpenBao instructions above:

```sh
docker cp azurekv:/data/tls.crt /tmp/azurekv-tls.crt
export SSL_CERT_FILE=/tmp/azurekv-tls.crt
```

After a successful public release, use
`ghcr.io/xelef2000/azurekv-emulator:0.1.0` in place of the local image. Availability
and public package access must be verified after publishing. The default public
URL and certificate match `127.0.0.1:8443`; pass `--public-url` for other endpoints
before creating the state. Keep the identity port on a trusted development network.

## Kubernetes and releases

The [Helm chart](charts/azurekv-emulator) lives in this same repository. See the
[Kubernetes guide](docs/kubernetes.md) for installation, certificate trust,
OpenBao settings and persistence warnings. GitHub releases trigger tests and
publish the image plus an OCI Helm chart on GHCR, with package archives attached
to the release. See [release instructions](docs/releasing.md) and
[security limitations](SECURITY.md). No Azure account is needed, and tests should
only target disposable environments you control.
