[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$ProjectRoot,
    [switch]$Apply,
    [DateTimeOffset]$Now = [DateTimeOffset]::UtcNow
)
. (Join-Path $PSScriptRoot 'cache-common.ps1')
$failed = $false
try {
    $root = Get-CacheRoot $ProjectRoot
    $entries = @(Get-CacheEntries $root $Now)
    foreach ($entry in $entries) {
        if ($entry.Status -in @('review', 'linked')) {
            Write-Warning "Review cache entry: $($entry.Path) $($entry.Reason)"
        }
        if ($entry.Status -ne 'obsolete') { continue }
        if (!$Apply) {
            [pscustomobject]@{ Path = $entry.Path; Status = 'preview'; Obtained = $entry.Obtained }
            continue
        }
        try {
            $checkedRoot = Get-CacheRoot $ProjectRoot
            if ($checkedRoot -cne $root -or
                [IO.Path]::GetDirectoryName($entry.Path) -cne $root) { throw 'Cache root changed' }
            $file = Get-Item -LiteralPath $entry.Path -Force
            $current = Get-CacheEntry $file $Now
            if ($current.Status -ne 'obsolete' -or $current.Hash -ne $entry.Hash -or
                $current.Created -ne $entry.Created) {
                Write-Warning "Skipped changed cache entry: $($entry.Path)"
                [pscustomobject]@{ Path = $entry.Path; Status = 'skipped'; Obtained = $entry.Obtained }
                $failed = $true
                continue
            }
            Remove-Item -LiteralPath $entry.Path -ErrorAction Stop
            Write-Host "Removed cache entry: $($entry.Path)"
            [pscustomobject]@{ Path = $entry.Path; Status = 'removed'; Obtained = $entry.Obtained }
        } catch {
            Write-Warning "Failed to remove cache entry: $($entry.Path) $($_.Exception.Message)"
            [pscustomobject]@{ Path = $entry.Path; Status = 'failed'; Reason = $_.Exception.Message }
            $failed = $true
        }
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    $failed = $true
}
if ($failed) { exit 1 }
