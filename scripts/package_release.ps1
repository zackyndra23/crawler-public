param(
    [string]$EnvFile = ".\.env",
    [string]$ReleaseName,
    [switch]$SkipBuild,
    [switch]$NoZip
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$envSource = Resolve-Path -LiteralPath $EnvFile
if (-not $ReleaseName) {
    $ReleaseName = "resilient-crawler_" + (Get-Date -Format "yyyyMMdd_HHmmss")
}

$releaseRoot = Join-Path $repoRoot "release\$ReleaseName"
$workersDir = Join-Path $releaseRoot "workers"
$runtimeDir = Join-Path $releaseRoot "runtime"

Push-Location $repoRoot
try {
    if (Test-Path $releaseRoot) {
        Remove-Item -Recurse -Force $releaseRoot
    }
    New-Item -ItemType Directory -Force -Path $releaseRoot, $workersDir, $runtimeDir | Out-Null

    if (-not $SkipBuild) {
        Write-Host "[INFO] Building launcher executables..."
        & cmd /c launcher\build_launcher.bat | Out-String | Write-Verbose
    }

    $launcherPattern = Join-Path $repoRoot "dist\Crawler_0*.exe"
    $launchers = Get-ChildItem -Path $launcherPattern -ErrorAction Stop
    Copy-Item -Force $launchers -Destination $workersDir

    $payload = @(
        "crawler",
        "progress_extraction",
        "main.py",
        "progress_extraction.py",
        "README.md"
    )
    foreach ($item in $payload) {
        $sourcePath = Join-Path $repoRoot $item
        if (-not (Test-Path $sourcePath)) {
            continue
        }
        Copy-Item -Path $sourcePath -Destination $releaseRoot -Recurse -Force
    }

    $hiddenEnv = Join-Path $runtimeDir ".env.private"
    Copy-Item -Force $envSource $hiddenEnv
    attrib +h $hiddenEnv | Out-Null

    if (-not $NoZip) {
        $zipPath = "$releaseRoot.zip"
        if (Test-Path $zipPath) {
            Remove-Item -Force $zipPath
        }
        Compress-Archive -Path $releaseRoot -DestinationPath $zipPath
        Write-Host "[INFO] Release archive created at $zipPath"
    }

    Write-Host "[DONE] Release bundle available at $releaseRoot"
}
finally {
    Pop-Location
}
