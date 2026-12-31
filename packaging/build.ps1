# Builds dist/candy-snatcher/ and, with -Setup, dist/candy-snatcher-<version>-win-x64-setup.exe + SHA256SUMS.txt.
# Needs uv. -Setup also needs Inno Setup 6. -OnlyFfmpeg only fetches packaging/ffmpeg/ffmpeg.exe.
param([switch]$Setup, [switch]$OnlyFfmpeg)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
Set-Location $root

# A fixed ffmpeg build without GPL parts. BtbN keeps the last build of each month.
$ffmpegUrl = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-11-30-12-45/ffmpeg-n9.1-7-gb19b76de55-win64-lgpl-9.1.zip'
$ffmpegHash = 'b6542fbb6d391bab3c52f77210e2403b3804b90241c3099f8497d8f4ca772536'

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

if ($Setup) {
  $iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
  if (-not $iscc) { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
  & $iscc "/DAppVersion=$version" "/DAppNumVersion=$(($version -split '-')[0])" packaging/setup.iss
  if ($LASTEXITCODE) { throw 'Inno Setup failed.' }
  $name = "candy-snatcher-$version-win-x64-setup.exe"
  $hash = (Get-FileHash "dist/$name" -Algorithm SHA256).Hash.ToLower()
  [IO.File]::WriteAllText("$root/dist/SHA256SUMS.txt", "$hash  $name`n")
}
