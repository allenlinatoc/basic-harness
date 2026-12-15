[CmdletBinding()]
param([Parameter(Mandatory = $true)][string]$ProjectRoot)

$ErrorActionPreference = 'Stop'
$failed = $false

function Report($skill, $path, $check, $status, $detail = '') {
    [pscustomobject]@{ Skill = $skill; Path = $path; Check = $check; Status = $status; Detail = $detail }
    if ($status -ne 'match') { $script:failed = $true }
}

function Resolve-ConfinedPath([string]$base, [string]$relative) {
    if ([string]::IsNullOrWhiteSpace($relative) -or [IO.Path]::IsPathRooted($relative) -or
        $relative -match '(^|[/\\])(\.|\.\.)([/\\]|$)' -or $relative -match '[:*?"<>|]') {
        throw "Invalid relative path: $relative"
    }
    $full = [IO.Path]::GetFullPath((Join-Path $base $relative))
    if (-not $full.StartsWith($base.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "Path escapes root: $relative"
    }
    $current = $base
    foreach ($part in ($relative -split '[/\\]')) {
        $current = Join-Path $current $part
        if (Test-Path -LiteralPath $current) {
            if ((Get-Item -LiteralPath $current -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "Reparse point: $current"
            }
        }
    }
    return $full
}

function Get-SkillFiles([string]$directory) {
    foreach ($item in Get-ChildItem -LiteralPath $directory -Force) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Reparse point: $($item.FullName)" }
        if ($item.PSIsContainer) { Get-SkillFiles $item.FullName } else { $item }
    }
}

try {
    $project = (Resolve-Path -LiteralPath $ProjectRoot).ProviderPath
    $agents = Resolve-ConfinedPath $project '.agents'
    $root = Resolve-ConfinedPath $agents 'skills'
    $manifestPath = Resolve-ConfinedPath $agents 'skills.lock.json'
    $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($manifest.formatVersion -ne 1 -or !$manifest.skills) { throw 'Invalid manifest format' }
    Write-Host "Expected digests: $manifestPath"
    $names = @{}
    $folders = @{}
    foreach ($skill in $manifest.skills) {
        $name = [string]$skill.name
        if ($name -notmatch '^[a-z0-9-]+$' -or $names.ContainsKey($name)) { throw "Invalid or duplicate skill: $name" }
        $names[$name] = $true
        if ($skill.origin -eq 'project-authored') {
            $relative = [string]$skill.source.path
            if ($relative -cne ".custom/$name") { throw "Invalid local skill path: $relative" }
        } elseif ($skill.origin -eq 'github') {
            $relative = $name
        } else { throw "Invalid origin for $name" }
        $folder = Resolve-ConfinedPath $root $relative
        if ($folders.ContainsKey($folder)) { throw "Duplicate skill path: $folder" }
        $folders[$folder] = $true
        if (!(Test-Path -LiteralPath $folder -PathType Container)) {
            Report $name $relative 'skill' 'missing'
            continue
        }
        $expected = @{}
        foreach ($file in $skill.files) {
            $filePath = [string]$file.path
            $null = Resolve-ConfinedPath $folder $filePath
            if ($expected.ContainsKey($filePath) -or $file.sha256 -notmatch '^[0-9a-fA-F]{64}$') {
                throw "Invalid or duplicate file entry: $name/$filePath"
            }
            $expected[$filePath] = $file.sha256
        }
        if ($skill.folderSha256 -notmatch '^[0-9a-fA-F]{64}$') { throw "Invalid folder digest: $name" }
        $actual = @{}
        foreach ($file in @(Get-SkillFiles $folder)) {
            $filePath = $file.FullName.Substring($folder.Length + 1).Replace('\', '/')
            $digest = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
            $actual[$filePath] = $digest
            if (!$expected.ContainsKey($filePath)) { Report $name $filePath 'file' 'unexpected' }
            elseif ($digest -ne $expected[$filePath]) { Report $name $filePath 'file' 'mismatch' "expected=$($expected[$filePath]) actual=$digest" }
            else { Report $name $filePath 'file' 'match' $digest }
        }
        foreach ($filePath in $expected.Keys) {
            if (!$actual.ContainsKey($filePath)) { Report $name $filePath 'file' 'missing' }
        }
        [string[]]$paths = @($actual.Keys)
        [Array]::Sort($paths, [StringComparer]::Ordinal)
        $lines = foreach ($filePath in $paths) { "$($actual[$filePath])  $filePath" }
        $lf = [string][char]10
        $bytes = [Text.Encoding]::UTF8.GetBytes(($lines -join $lf) + $lf)
        $sha = [Security.Cryptography.SHA256]::Create()
        try { $digest = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '').ToLowerInvariant() }
        finally { $sha.Dispose() }
        if ($digest -ne $skill.folderSha256) { Report $name $relative 'folder' 'mismatch' "expected=$($skill.folderSha256) actual=$digest" }
        else { Report $name $relative 'folder' 'match' $digest }
    }
    foreach ($directory in @(Get-ChildItem -LiteralPath $root -Directory -Force)) {
        if ($directory.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            $canonical = Join-Path (Join-Path $root '.custom') $directory.Name
            $target = @($directory.Target)
            if (!$folders.ContainsKey($canonical) -or $target.Count -ne 1 -or
                [IO.Path]::GetFullPath($target[0]).TrimEnd('\') -ine $canonical.TrimEnd('\')) {
                throw "Unrecognized skill link: $($directory.FullName)"
            }
            continue
        }
        if ($directory.Name -eq '.custom') {
            foreach ($custom in @(Get-ChildItem -LiteralPath $directory.FullName -Directory -Force)) {
                if ($custom.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Reparse point: $($custom.FullName)" }
                if (!$folders.ContainsKey($custom.FullName)) { Report $custom.Name $custom.FullName 'skill' 'unexpected' }
            }
        } elseif (!$folders.ContainsKey($directory.FullName)) { Report $directory.Name $directory.FullName 'skill' 'unexpected' }
    }
} catch {
    [Console]::Error.WriteLine("Verification error: $($_.Exception.Message)")
    $failed = $true
}
if ($failed) { exit 1 }
