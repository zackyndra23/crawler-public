param(
    [string]$EnvFile = ".\.env",
    [string]$OutputName = "ResilientCrawler",
    [switch]$SkipPlaywright,
    [string]$IconPath,
    [string]$Version
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$pyExe = Join-Path $repoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $pyExe)) {
    Write-Host "[INFO] Creating virtual environment..."
    Push-Location $repoRoot
    try {
        & python -m venv .venv
    }
    finally {
        Pop-Location
    }
}

Write-Host "[INFO] Using Python: $pyExe"
& $pyExe -m pip install --upgrade pip | Out-Null
& $pyExe -m pip install -r (Join-Path $repoRoot "requirements.txt") | Out-Null

$browserDir = Join-Path $repoRoot "ms-playwright"
$previousPwPath = $env:PLAYWRIGHT_BROWSERS_PATH
if (-not $SkipPlaywright) {
    Write-Host "[INFO] Installing Playwright Chromium to $browserDir"
    $env:PLAYWRIGHT_BROWSERS_PATH = $browserDir
    & $pyExe -m playwright install chromium | Out-Null
}
if ($previousPwPath) {
    $env:PLAYWRIGHT_BROWSERS_PATH = $previousPwPath
} else {
    Remove-Item Env:PLAYWRIGHT_BROWSERS_PATH -ErrorAction SilentlyContinue
}

$runtimeDir = Join-Path $repoRoot "runtime"
if (-not (Test-Path $runtimeDir)) {
    New-Item -ItemType Directory -Path $runtimeDir | Out-Null
}
$envPrivate = Join-Path $runtimeDir ".env.private"
$sourceEnvPath = (Resolve-Path $EnvFile).ProviderPath
$destEnvPath = ""
if (Test-Path $envPrivate) {
    $destEnvPath = (Resolve-Path $envPrivate).ProviderPath
}
if ($sourceEnvPath -ne $destEnvPath) {
    Copy-Item -LiteralPath $sourceEnvPath -Destination $envPrivate -Force
}
attrib +h $envPrivate | Out-Null

$distDir = Join-Path $repoRoot "dist"
$buildDir = Join-Path $repoRoot "build\single_exe"
if (-not (Test-Path $buildDir)) {
    New-Item -ItemType Directory -Path $buildDir -Force | Out-Null
}

$pyInstallerArgs = @(
    "-m", "PyInstaller",
    "--onefile",
    "--clean",
    "--name", $OutputName,
    "--distpath", $distDir,
    "--workpath", $buildDir,
    "--specpath", $buildDir,
    "--add-data", ("{0};runtime" -f $envPrivate)
)

$iconToUse = $null
if ($IconPath) {
    if (Test-Path $IconPath) {
        $iconToUse = (Resolve-Path $IconPath).ProviderPath
    } else {
        Write-Warning "IconPath '$IconPath' not found. Continuing without custom icon."
    }
} else {
    $defaultIcon = Join-Path $repoRoot "assets\app.ico"
    if (Test-Path $defaultIcon) {
        $iconToUse = (Resolve-Path $defaultIcon).ProviderPath
    }
}

if ($iconToUse) {
    $pyInstallerArgs += @("--icon", $iconToUse)
}

if ($Version) {
    $parts = $Version.Split(".")
    while ($parts.Count -lt 4) { $parts += "0" }
    $parts = $parts[0..3] | ForEach-Object { [int]$_ }
    $tuple = ($parts -join ", ")
    $versionFile = Join-Path $buildDir "version_info.txt"
    $versionText = @"
# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=($tuple),
    prodvers=($tuple),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'Acme Services'),
          StringStruct('FileDescription', '$OutputName'),
          StringStruct('FileVersion', '$Version'),
          StringStruct('InternalName', '$OutputName'),
          StringStruct('OriginalFilename', '$OutputName.exe'),
          StringStruct('ProductName', 'ResilientCrawler'),
          StringStruct('ProductVersion', '$Version')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@
    Set-Content -Path $versionFile -Value $versionText -Encoding UTF8
    $pyInstallerArgs += @("--version-file", $versionFile)
}

if (Test-Path $browserDir) {
    $pyInstallerArgs += @("--add-data", ("{0};ms-playwright" -f $browserDir))
}

$pyInstallerArgs += "main.py"

Push-Location $repoRoot
try {
    Write-Host "[INFO] Building single executable..."
    & $pyExe $pyInstallerArgs
}
finally {
    Pop-Location
}

$exePath = Join-Path $distDir "$OutputName.exe"
Write-Host "[DONE] Single executable ready at $exePath"
