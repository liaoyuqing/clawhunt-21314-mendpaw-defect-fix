param(
    [string]$Patch = "",
    [string]$BasePatch = ""
)
$repoRoot = Split-Path -Parent $PSScriptRoot
$tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("mendpaw-" + [guid]::NewGuid().ToString("N"))
Copy-Item -Recurse -Force (Join-Path $repoRoot "starter") $tmp
git -C $tmp init -q
if ($BasePatch) {
    $baseFull = if ([System.IO.Path]::IsPathRooted($BasePatch)) { $BasePatch } else { Join-Path $repoRoot $BasePatch }
    git -C $tmp apply --whitespace=nowarn $baseFull
}
if ($Patch) {
    $patchFull = if ([System.IO.Path]::IsPathRooted($Patch)) { $Patch } else { Join-Path $repoRoot $Patch }
    git -C $tmp apply --whitespace=nowarn $patchFull
}
$env:TARGET_DIR = $tmp
$env:WEB_PORT = "0"
$proj = "mendpaw-eval-" + [guid]::NewGuid().ToString("N").Substring(0, 8)
$composeFile = Join-Path $repoRoot "docker-compose.yml"
$code = 1
try {
    & docker compose -p $proj -f $composeFile up -d --build web
    if ($LASTEXITCODE -ne 0) { Write-Error "docker compose up failed"; exit 1 }
    & docker compose -p $proj -f $composeFile --profile test run --rm verifier
    $code = $LASTEXITCODE
} finally {
    & docker compose -p $proj -f $composeFile down -v *> $null
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
}
exit $code