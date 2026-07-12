# Authenticode Signing

The repository supports three signing routes. A signing script cannot create public trust by itself; production signing requires an identity-verified certificate whose private key is held by a certificate provider or HSM.

## Recommended: Azure Artifact Signing with GitHub Actions

The manual workflow `.github/workflows/sign-msi-azure.yml` downloads an unsigned MSI from an existing GitHub Release, authenticates to Azure with GitHub OIDC, signs and timestamps the MSI, verifies it with both PowerShell and `signtool`, and replaces the release asset with the signed file.

Create an Azure Artifact Signing account and a public-trust certificate profile, grant the federated GitHub identity the `Artifact Signing Certificate Profile Signer` role, and configure a protected GitHub environment named `release-signing`.

Required GitHub environment secrets:

- `AZURE_CLIENT_ID`
- `AZURE_TENANT_ID`
- `AZURE_SUBSCRIPTION_ID`
- `AZURE_ARTIFACT_SIGNING_ENDPOINT`
- `AZURE_ARTIFACT_SIGNING_ACCOUNT`
- `AZURE_ARTIFACT_SIGNING_PROFILE`

Upload the unsigned MSI to a GitHub Release, then run **Actions > Sign Windows MSI > Run workflow**. Restrict environment deployment access to trusted maintainers and require approval for release signing.

Official implementation: https://github.com/Azure/artifact-signing-action

## Free option for eligible open-source projects: SignPath Foundation

SignPath Foundation provides free code-signing certificates for approved public open-source projects. It requires a public source repository, a reproducible trusted build system, origin verification, and project approval. MSI Authenticode and nested/deep signing are supported.

Apply at https://signpath.org/ after publishing the repository and documenting its release build. Do not create a fake project identity or use an unrelated repository to obtain a certificate.

## Local certificate store

For an existing production certificate installed in Windows, pass its SHA-1 thumbprint:

```powershell
.\packaging\scripts\build_desktop.ps1 -CertificateThumbprint YOUR_THUMBPRINT
```

The build signs only the current-version MSI with SHA-256 and an RFC 3161 timestamp, then blocks the release unless both `signtool verify /pa /all /v` and `Get-AuthenticodeSignature` report a valid signature.

Self-signed certificates are suitable only for isolated testing and do not remove Unknown Publisher warnings on other computers.
