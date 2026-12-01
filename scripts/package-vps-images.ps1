param(
    [string]$OutputDirectory = "dist"
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker is required." }
$dirty = git status --porcelain
if ($LASTEXITCODE -ne 0) { throw "The project must be a Git repository." }
if ($dirty) { throw "Refusing to package an uncommitted production release. Commit or intentionally clean the working tree first." }
$releaseCommit = (git rev-parse --short=12 HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or -not $releaseCommit) { throw "Could not determine the release commit." }

$sdkVersion = "zatca-einvoicing-sdk-Java-238-R3.4.8"
$sdkManifest = "vendor/zatca_sdk/$sdkVersion/source-manifest.json"
if (!(Test-Path -LiteralPath $sdkManifest)) {
    $sdkArchive = @("temp/$sdkVersion.zip", "../temp/$sdkVersion.zip") | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if (!$sdkArchive) { throw "Place the official $sdkVersion.zip archive in temp/ beside the project." }
    python scripts/install_zatca_sdk.py $sdkArchive
    if ($LASTEXITCODE -ne 0) { throw "ZATCA SDK installation failed." }
}

$images = @(
    "cs-fatoora-backend:release-$releaseCommit",
    "cs-fatoora-frontend:release-$releaseCommit",
    "cs-fatoora-rust-runtime:release-$releaseCommit",
    "cs-fatoora-rust-zatca:release-$releaseCommit"
)
$outputPath = Join-Path $projectRoot $OutputDirectory
New-Item -ItemType Directory -Force -Path $outputPath | Out-Null
$archive = Join-Path $outputPath "cs-fatoora-images-release-$releaseCommit.tar"
$manifest = Join-Path $outputPath "cs-fatoora-images-release-$releaseCommit.manifest.json"

docker build --file Dockerfile.production --tag $images[0] .
if ($LASTEXITCODE -ne 0) { throw "Backend image build failed." }
docker build --file frontend/fatoora/Dockerfile.vps --tag $images[1] frontend/fatoora
if ($LASTEXITCODE -ne 0) { throw "Frontend image build failed." }
docker build --file rust/Dockerfile --target runtime --build-arg "DOCGEN_RUST_BUILD_SHA=$releaseCommit" --tag $images[2] .
if ($LASTEXITCODE -ne 0) { throw "Rust runtime image build failed." }
docker build --file rust/Dockerfile --target zatca-runtime --build-arg "DOCGEN_RUST_BUILD_SHA=$releaseCommit" --tag $images[3] .
if ($LASTEXITCODE -ne 0) { throw "Rust ZATCA runtime image build failed." }

$records = @()
foreach ($image in $images) {
    $id = (docker image inspect --format '{{.Id}}' $image).Trim()
    $size = [int64](docker image inspect --format '{{.Size}}' $image).Trim()
    $created = (docker image inspect --format '{{.Created}}' $image).Trim()
    if (-not $id) { throw "Could not inspect candidate image $image" }
    $records += [pscustomobject]@{ tag = $image; id = $id; size_bytes = $size; created = $created; repo_digests = @() }
}

$manifestObject = [ordered]@{
    schema_version = 1
    commit = $releaseCommit
    created_at_utc = [DateTime]::UtcNow.ToString("o")
    images = $records
    promoted = $false
}
$manifestObject | ConvertTo-Json -Depth 6 | Set-Content -Encoding utf8 $manifest

docker save --output $archive $images
if ($LASTEXITCODE -ne 0) { throw "Docker image export failed." }

$archiveHash = (Get-FileHash -Algorithm SHA256 $archive).Hash.ToLowerInvariant()
Set-Content -Encoding ascii -NoNewline -Path "$archive.sha256" -Value "$archiveHash  $(Split-Path -Leaf $archive)`n"
$manifestHash = (Get-FileHash -Algorithm SHA256 $manifest).Hash.ToLowerInvariant()
Set-Content -Encoding ascii -NoNewline -Path "$manifest.sha256" -Value "$manifestHash  $(Split-Path -Leaf $manifest)`n"

Write-Host "Created candidate archive $archive"
Write-Host "Created release manifest $manifest"
Write-Host "The archive contains release-$releaseCommit tags only. It cannot overwrite production tags when loaded."
