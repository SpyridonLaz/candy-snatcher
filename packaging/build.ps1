# Builds dist/candy-snatcher/. -Pack also packs it as dist/candy-snatcher-<version>-win-x64.zip.
# -Setup makes the zip and dist/candy-snatcher-<version>-win-x64-setup.exe. Both write SHA256SUMS.txt.
# Needs uv. -Setup also needs Inno Setup 6. -OnlyFfmpeg only fetches packaging/ffmpeg/ffmpeg.exe.
param([switch]$Setup, [switch]$Pack, [switch]$OnlyFfmpeg)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
Set-Location $root

# A fixed ffmpeg build without GPL parts. BtbN keeps the last build of each month.
# The app offers the same build in Settings, so its address and checksum are in tools.py.
$pinned = Select-String -Path hub/candy_hub/tools.py -Pattern '^FFMPEG_(?:URL|SHA256) = "([^"]+)"'
if (@($pinned).Count -ne 2) { throw 'The ffmpeg address and checksum were not found in hub/candy_hub/tools.py.' }
$ffmpegUrl = $pinned[0].Matches[0].Groups[1].Value
$ffmpegHash = $pinned[1].Matches[0].Groups[1].Value

$found = Select-String -Path hub/candy_hub/__init__.py -Pattern '__version__ = "([^"]+)"'
$version = $found.Matches[0].Groups[1].Value
$manifest = (Get-Content extension/manifest.json -Raw | ConvertFrom-Json).version
Write-Host "Candy Snatcher $version, extension $manifest"

$ffmpeg = 'packaging/ffmpeg'
if (-not (Test-Path "$ffmpeg/ffprobe.exe")) {
  New-Item -ItemType Directory -Force $ffmpeg | Out-Null
  $zip = "$ffmpeg/ffmpeg.zip"
  $ProgressPreference = 'SilentlyContinue'
  Invoke-WebRequest $ffmpegUrl -OutFile $zip
  if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $ffmpegHash) { Remove-Item $zip; throw 'The ffmpeg download is not the expected file.' }
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $archive = [IO.Compression.ZipFile]::OpenRead((Resolve-Path $zip))
  try {
    foreach ($entry in $archive.Entries) {
      # ffprobe is for the tests; only ffmpeg.exe ships.
      if ($entry.FullName -match '/bin/(ffmpeg|ffprobe)\.exe$') { [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, "$root/$ffmpeg/$($entry.Name)", $true) }
    }
  } finally { $archive.Dispose() }
  Remove-Item $zip
}

if ($OnlyFfmpeg) { return }

$numbers = (($version -split '-')[0] -split '\.') + '0'
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($($numbers -join ', ')), prodvers=($($numbers -join ', '))),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'SpyridonLaz'), StringStruct('FileDescription', 'Candy Snatcher'), StringStruct('ProductName', 'Candy Snatcher'),
    StringStruct('FileVersion', '$version'), StringStruct('ProductVersion', '$version')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
"@ | Out-File packaging/version.txt -Encoding utf8

if (-not $env:UV_PROJECT_ENVIRONMENT) { $env:UV_PROJECT_ENVIRONMENT = "$root/build/venv" }
uv sync --project hub --locked --no-dev --group package
if ($LASTEXITCODE) { throw 'uv sync failed.' }
& "$env:UV_PROJECT_ENVIRONMENT/Scripts/pyinstaller.exe" packaging/candy-snatcher.spec --noconfirm --distpath dist --workpath build/pyinstaller
if ($LASTEXITCODE) { throw 'PyInstaller failed.' }
if (-not (Test-Path 'dist/candy-snatcher/_internal/PySide6/plugins/multimedia/ffmpegmediaplugin.dll')) { throw 'The video plugins are missing: the player would not play.' }

$packages = @()

if ($Pack -or $Setup) {
  # Forge Launcher up to 0.12.0 only offers a release that has a zip, although it then runs the setup.
  $name = "candy-snatcher-$version-win-x64.zip"
  if (Test-Path "dist/$name") { Remove-Item "dist/$name" }
  # Windows' own tar: Compress-Archive in PowerShell 5.1 writes paths the launcher refuses.
  & "$env:SystemRoot/System32/tar.exe" -a -c -f "dist/$name" -C dist/candy-snatcher candy-snatcher.exe _internal
  if ($LASTEXITCODE) { throw 'Making the zip failed.' }
  $packages += $name
}

if ($Setup) {
  $iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
  if (-not $iscc) { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
  & $iscc "/DAppVersion=$version" "/DAppNumVersion=$(($version -split '-')[0])" packaging/setup.iss
  if ($LASTEXITCODE) { throw 'Inno Setup failed.' }
  $packages += "candy-snatcher-$version-win-x64-setup.exe"
}

if ($packages) {
  $lines = $packages | ForEach-Object { "$((Get-FileHash "dist/$_" -Algorithm SHA256).Hash.ToLower())  $_`n" }
  [IO.File]::WriteAllText("$root/dist/SHA256SUMS.txt", -join $lines)
}
