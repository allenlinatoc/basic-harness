$ErrorActionPreference = 'Stop'

function Get-CacheRoot([string]$ProjectRoot) {
    $project = (Resolve-Path -LiteralPath $ProjectRoot -ErrorAction Stop).ProviderPath
    $agents = Join-Path $project '.agents'
    $cache = Join-Path $agents 'webcache'
    foreach ($path in @($agents, $cache)) {
        if (Test-Path -LiteralPath $path) {
            $item = Get-Item -LiteralPath $path -Force
            if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or !$item.PSIsContainer) {
                throw "Cache path is not a regular directory: $path"
            }
        }
    }
    return $cache
}

function Get-CacheEntry([System.IO.FileInfo]$File, [DateTimeOffset]$Now) {
    if ($File.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        return [pscustomobject]@{ Path = $File.FullName; Status = 'linked' }
    }
    try {
        $text = [IO.File]::ReadAllText($File.FullName, [Text.Encoding]::UTF8)
        $sections = $text -split '(?:\r?\n){2}', 2
        $lines = @($sections[0] -split '\r?\n')
        $fields = @{}
        foreach ($line in $lines) {
            if ($line -notmatch '^- (Date and time obtained|Reason for caching|Original URL): (.+)$') {
                throw 'Invalid header line'
            }
            $key = $matches[1]
            if ($fields.ContainsKey($key)) { throw "Duplicate header: $key" }
            $fields[$key] = $matches[2].Trim()
        }
        if ($sections.Count -ne 2 -or $fields.Count -ne 3 -or
            [string]::IsNullOrWhiteSpace($fields['Reason for caching'])) { throw 'Incomplete header' }
        $stamp = $fields['Date and time obtained']
        if ($stamp -notmatch '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$') {
            throw 'Timestamp needs an explicit offset'
        }
        $obtained = [DateTimeOffset]::Parse($stamp, [Globalization.CultureInfo]::InvariantCulture)
        $uri = $null
        if (![Uri]::TryCreate($fields['Original URL'], [UriKind]::Absolute, [ref]$uri) -or
            $uri.Scheme -notin @('http', 'https')) { throw 'Invalid URL' }
        if ($obtained -gt $Now) { throw 'Future timestamp' }
        $status = if (($Now - $obtained).TotalHours -gt 72) { 'obsolete' } else { 'fresh' }
        $hash = (Get-FileHash -LiteralPath $File.FullName -Algorithm SHA256).Hash
        return [pscustomobject]@{
            Path = $File.FullName; Status = $status; Url = $fields['Original URL']
            Obtained = $obtained; Hash = $hash; Created = $File.CreationTimeUtc
        }
    } catch {
        return [pscustomobject]@{ Path = $File.FullName; Status = 'review'; Reason = $_.Exception.Message }
    }
}

function Get-CacheEntries([string]$Root, [DateTimeOffset]$Now) {
    if (!(Test-Path -LiteralPath $Root)) { return }
    foreach ($entry in Get-ChildItem -LiteralPath $Root -Force) {
        if ($entry.PSIsContainer -or $entry.Extension -ine '.md') { continue }
        Get-CacheEntry $entry $Now
    }
}
