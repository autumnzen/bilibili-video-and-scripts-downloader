param(
  [switch]$SkipTests,
  [switch]$SkipMsi,
  [string]$CertificateThumbprint = ""
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = "C:\Python314\python.exe"
$AppName = "Bilibili Video and Scripts Downloader"
$DistRoot = Join-Path $Root "app-dist"
$Dist = Join-Path $DistRoot $AppName
$Release = Join-Path $Root "release"
$ThirdParty = Join-Path $Root "packaging\third_party"
$Ffmpeg = Join-Path $ThirdParty "ffmpeg\ffmpeg.exe"
$WebView = Join-Path $ThirdParty "webview2-fixed-runtime\msedgewebview2.exe"

function Find-BuildToolsRoot {
  if ($env:BILI_BUILD_TOOLS_ROOT) {
    return $env:BILI_BUILD_TOOLS_ROOT
  }
  $cursor = Get-Item $Root
  while ($cursor) {
    $candidate = Join-Path $cursor.FullName ".build-tools"
    if (Test-Path (Join-Path $candidate "dotnet\dotnet.exe")) {
      return $candidate
    }
    $cursor = $cursor.Parent
  }
  return $null
}

function Find-SignTool {
  $Command = Get-Command signtool.exe -ErrorAction SilentlyContinue
  if ($Command) { return $Command.Source }
  $WindowsKits = Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin"
  if (-not (Test-Path $WindowsKits)) { return $null }
  return Get-ChildItem $WindowsKits -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match '\\x64\\signtool\.exe$' } |
    Sort-Object FullName -Descending |
    Select-Object -First 1 -ExpandProperty FullName
}

if (-not (Test-Path $Python)) { throw "Python 3.14 runtime not found: $Python" }
if (-not (Test-Path $Ffmpeg)) { throw "Release blocked: missing offline ffmpeg at $Ffmpeg" }
if (-not (Test-Path $WebView)) { throw "Release blocked: missing Fixed WebView2 Runtime at $WebView" }
if (-not (Test-Path (Join-Path $Root "tools\yt-dlp.exe"))) { throw "Release blocked: bundled yt-dlp.exe is missing" }
$FfmpegVersion = (& $Ffmpeg -version 2>&1 | Select-Object -First 1 | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $FfmpegVersion -notmatch '^ffmpeg version') { throw "Release blocked: bundled ffmpeg cannot run with only its packaged dependencies" }
$WebViewFiles = @(Get-ChildItem (Split-Path $WebView) -Recurse -File)
$WebViewSignature = Get-AuthenticodeSignature $WebView
if ($WebViewFiles.Count -lt 100) { throw "Release blocked: Fixed WebView2 tree is incomplete" }
if ($WebViewSignature.Status -ne "Valid") { throw "Release blocked: Fixed WebView2 signature is not valid" }

if (-not $SkipTests) {
  & $Python -m compileall -q (Join-Path $Root "run_app.py") (Join-Path $Root "app") (Join-Path $Root "desktop")
  & $Python (Join-Path $Root "app\tests\run_tests.py")
  & $Python (Join-Path $Root "tests\run_desktop_tests.py")
  if ($LASTEXITCODE -ne 0) { throw "Test gate failed" }
}

& $Python -m pip install --disable-pip-version-check -r (Join-Path $Root "requirements-desktop.lock")
if (Test-Path $DistRoot) { Remove-Item -LiteralPath $DistRoot -Recurse -Force }
New-Item -ItemType Directory -Force -Path $DistRoot, $Release | Out-Null
& $Python -m PyInstaller --noconfirm --clean --distpath $DistRoot --workpath (Join-Path $Root "build\pyinstaller") (Join-Path $Root "packaging\pyinstaller\bili_desktop.spec")
if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $Dist "$AppName.exe"))) { throw "PyInstaller onedir build failed" }

$VersionLine = Get-Content (Join-Path $Root "app\version.py") | Select-String 'APP_VERSION\s*=\s*"([^"]+)"' | Select-Object -First 1
if (-not $VersionLine -or $VersionLine.Line -notmatch 'APP_VERSION\s*=\s*"([^"]+)"') { throw "Unable to read APP_VERSION" }
$Version = $Matches[1]
$MsiPath = Join-Path $Release "$AppName-$Version-x64.msi"
$Manifest = [ordered]@{
  app = $AppName; version = $Version; architecture = "x64"; python = (& $Python --version 2>&1 | Out-String).Trim()
  pyinstaller = (& $Python -m PyInstaller --version | Out-String).Trim(); webview2 = (Get-Item $WebView).VersionInfo.ProductVersion
  webview2_files = $WebViewFiles.Count; webview2_signer = $WebViewSignature.SignerCertificate.Subject
  ffmpeg = $FfmpegVersion; ffmpeg_sha256 = (Get-FileHash $Ffmpeg -Algorithm SHA256).Hash
  python_dependencies = @(& $Python -m pip --disable-pip-version-check freeze); built_at_utc = [DateTime]::UtcNow.ToString("o")
}
$Manifest | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $Dist "build-manifest.json")

if (-not $SkipMsi) {
  $BuildToolsRoot = Find-BuildToolsRoot
  if ($BuildToolsRoot) {
    $env:DOTNET_ROOT = Join-Path $BuildToolsRoot "dotnet"
    $env:DOTNET_CLI_TELEMETRY_OPTOUT = "1"
  }
  $Wix = (Get-Command wix -ErrorAction SilentlyContinue).Source
  if (-not $Wix -and $BuildToolsRoot) {
    $LocalWix = Join-Path $BuildToolsRoot "wix\wix.exe"
    if (Test-Path $LocalWix) { $Wix = $LocalWix }
  }
  if (-not $Wix) { throw "Release blocked: WiX CLI is not installed" }
  $Generated = Join-Path $Root "build\wix\AppFiles.wxs"
  & $Python (Join-Path $Root "packaging\scripts\generate_wix_files.py") $Dist $Generated
  & $Wix extension add WixToolset.UI.wixext/6.0.2
  & $Wix build (Join-Path $Root "packaging\wix\Product.wxs") $Generated -arch x64 -culture zh-CN -ext WixToolset.UI.wixext/6.0.2 -d "ProjectRoot=$Root" -d "ProductVersion=$Version" -out $MsiPath
  if ($LASTEXITCODE -ne 0) { throw "WiX MSI build failed" }
}

if ($CertificateThumbprint) {
  if (-not (Test-Path $MsiPath)) { throw "MSI to sign was not found: $MsiPath" }
  $SignTool = Find-SignTool
  if (-not $SignTool) { throw "Windows SDK signtool.exe was not found" }
  & $SignTool sign /sha1 $CertificateThumbprint /fd SHA256 /tr http://timestamp.acs.microsoft.com /td SHA256 $MsiPath
  if ($LASTEXITCODE -ne 0) { throw "Authenticode signing failed: $LASTEXITCODE" }
  & $SignTool verify /pa /all /v $MsiPath
  if ($LASTEXITCODE -ne 0) { throw "Authenticode verification failed: $LASTEXITCODE" }
  $Signature = Get-AuthenticodeSignature $MsiPath
  if ($Signature.Status -ne "Valid") { throw "Authenticode signature is not valid: $($Signature.Status)" }
}
$ChecksumFile = Join-Path $Release "SHA256SUMS.txt"
Get-ChildItem $Release -File |
  Where-Object { $_.FullName -ne $ChecksumFile } |
  ForEach-Object { "{0}  {1}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash, $_.Name } |
  Set-Content -Encoding ASCII $ChecksumFile
Write-Host "Build complete: $Release"
