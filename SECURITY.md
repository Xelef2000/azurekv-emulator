# Security and scope

This project is a development/test emulator, not a secure key management service.
Never use it with production secrets or production OpenBao data, and never expose
its API or identity endpoint to an untrusted network.

- Public test credentials are enabled by default. The HTTP identity endpoint can
  issue bearer tokens to callers with the shared identity header.
- It has no Azure RBAC, Entra validation, tenant isolation, audit guarantees,
  throttling, production hardening or high availability.
- RSA private keys are stored unencrypted on disk. Filesystem access exposes them.
- State loss or removal of old key versions can permanently prevent auto-unsealing
  associated OpenBao data. Preserve state and independent backups.
- TLS certificates are generated locally and self-signed. Trust the certificate
  explicitly; do not disable client TLS verification.
- This project is not affiliated with or endorsed by Microsoft or OpenBao.

Do not include tokens, keys, state archives or private OpenBao configuration in
public issues. For security issues, use the repository's private vulnerability
reporting feature if enabled; otherwise contact the maintainer privately through
GitHub before posting sensitive details.
