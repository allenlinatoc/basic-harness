[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$ProjectRoot,
    [Parameter(Mandatory = $true)][string]$Url,
    [DateTimeOffset]$Now = [DateTimeOffset]::UtcNow
)
. (Join-Path $PSScriptRoot 'cache-common.ps1')
try {
    $uri = $null
    if (![Uri]::TryCreate($Url, [UriKind]::Absolute, [ref]$uri) -or
        $uri.Scheme -notin @('http', 'https')) { throw 'URL must be absolute HTTP(S)' }
    $root = Get-CacheRoot $ProjectRoot
    $entries = @(Get-CacheEntries $root $Now)
    foreach ($entry in $entries | Where-Object { $_.Status -in @('review', 'linked') }) {
        Write-Warning "Review cache entry: $($entry.Path) $($entry.Reason)"
    }
    $matching = @($entries | Where-Object {
        $_.Status -in @('fresh', 'obsolete') -and $_.Url -ceq $Url
    } | Sort-Object @{ Expression = 'Obtained'; Descending = $true }, @{ Expression = 'Path'; Descending = $false })
    if ($matching.Count -eq 0) {
        [pscustomobject]@{ Status = 'miss'; Path = $null; Obtained = $null }
    } else {
        $selected = $matching[0]
        $status = if (($Now - $selected.Obtained).TotalDays -le 7) { 'hit' } else { 'stale' }
        [pscustomobject]@{ Status = $status; Path = $selected.Path; Obtained = $selected.Obtained }
    }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
