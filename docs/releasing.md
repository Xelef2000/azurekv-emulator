# Releases

Source, Dockerfile and Helm chart belong in the same public GitHub repository.
The release workflow publishes the **tested image** to GHCR, the chart as an OCI
artifact under a separate `/charts` path, and Python wheel/sdist plus chart archive
as GitHub release assets. It does not publish to PyPI. Only stable `vX.Y.Z` release
tags are supported. The image is Linux amd64, matching the hosted runner.

Before the first publication, inspect the exact staged file list. Never include
`.state/`, credentials, private keys, local environments or OpenBao initialization
output. `.dockerignore` uses an allowlist so these files cannot enter the image.

Local validation:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install . build
python -m unittest discover -s tests -v
python scripts/test_openbao.py  # Requires bao with azurekeyvault support
helm lint --strict charts/azurekv-emulator
helm template azurekv charts/azurekv-emulator --namespace testing > /tmp/azurekv.yaml
docker build -t azurekv-emulator:test .
python scripts/test_container.py azurekv-emulator:test
python -m build
helm package charts/azurekv-emulator --destination dist
```

The container smoke test checks managed identity, verified HTTPS, RSA wrap/unwrap
and persistence after restart. CI repeats unit tests, Helm validation, Docker build
and the container test. The release workflow repeats these checks before pushing.
The real OpenBao test is a local check and is not part of hosted CI.

For each release, update `pyproject.toml`, chart `version` and `appVersion` together.
Update documentation version examples as appropriate. Commit, push, then create a
GitHub release whose tag matches the versions:

```sh
gh release create v0.1.0 --target main --title 'v0.1.0' --generate-notes
gh run list --workflow release.yaml
```

The workflow uses the repository `GITHUB_TOKEN` with `packages: write` and
`contents: write`; no personal access token is required. Enable Actions and allow
these permissions in repository/organization policy. After first publication,
check **both** GHCR packages and change their visibility to public if necessary:
public source does not automatically guarantee public packages. Verify anonymous
`docker pull` and `helm pull` before announcing availability. Chart and image
publication are sequential, not atomic; inspect the workflow if a release fails.
Correct the problem and rerun it; release asset uploads allow replacement.

```sh
docker pull ghcr.io/xelef2000/azurekv-emulator:0.1.0
helm pull oci://ghcr.io/xelef2000/azurekv-emulator/charts/azurekv-emulator --version 0.1.0
```

References: [GitHub image publishing](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images),
[GHCR access and visibility](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry),
[Helm OCI registries](https://docs.helm.sh/docs/topics/registries/).
