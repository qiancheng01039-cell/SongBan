$root = Split-Path -Parent $PSScriptRoot
$source = Join-Path $root "dist\win-unpacked"
$package = Get-Content (Join-Path $root "package.json") -Encoding UTF8 -Raw | ConvertFrom-Json
$target = Join-Path $root "dist\SongBan-$($package.version)-win-x64.zip"

if (-not (Test-Path -LiteralPath (Join-Path $source "$($package.build.productName).exe"))) {
  throw "Windows application not found. Run npm run build:win first."
}

Compress-Archive -Path (Join-Path $source "*") -DestinationPath $target -CompressionLevel Optimal -Force
Write-Output "Created $target"
