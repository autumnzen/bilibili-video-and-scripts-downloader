param([Parameter(Mandatory=$true)][string]$Msi)
$ErrorActionPreference = "Stop"
if (-not (Test-Path $Msi)) { throw "MSI not found: $Msi" }
$hash = Get-FileHash $Msi -Algorithm SHA256
$signature = Get-AuthenticodeSignature $Msi
[pscustomobject]@{ Path=$hash.Path; SHA256=$hash.Hash; Signature=$signature.Status; Size=(Get-Item $Msi).Length } | Format-List
if ((Get-Item $Msi).Length -lt 100MB) { throw "Offline MSI is unexpectedly small; Fixed WebView2/ffmpeg may be missing" }

