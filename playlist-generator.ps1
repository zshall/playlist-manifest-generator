Set-StrictMode -Version 2.0

$InstallUrl = 'https://github.com/yt-dlp/yt-dlp/wiki/Installation'

function Write-Usage {
    [Console]::Error.WriteLine(
        'Usage: .\playlist-generator.ps1 [--format youtube-playlist|loop] [-o|--output file] <youtube-playlist-url>'
    )
}

function Stop-WithError {
    param(
        [Parameter(Mandatory = $true)]
        [string] $Message,

        [int] $ExitCode = 1
    )

    [Console]::Error.WriteLine("Error: $Message")
    exit $ExitCode
}

$Format = 'youtube-playlist'
$OutputFile = $null
$PlaylistUrl = $null

for ($index = 0; $index -lt $args.Count; $index += 1) {
    $argument = [string] $args[$index]

    if ($argument -eq '--format' -or $argument -eq '-Format') {
        if ($index + 1 -ge $args.Count) {
            [Console]::Error.WriteLine('Error: --format requires a value.')
            Write-Usage
            exit 2
        }
        $index += 1
        $Format = [string] $args[$index]
    }
    elseif ($argument.StartsWith('--format=')) {
        $Format = $argument.Substring('--format='.Length)
    }
    elseif ($argument -eq '-o' -or $argument -eq '--output') {
        if ($index + 1 -ge $args.Count) {
            [Console]::Error.WriteLine("Error: $argument requires a file path.")
            Write-Usage
            exit 2
        }
        $index += 1
        $OutputFile = [string] $args[$index]
        if ([string]::IsNullOrWhiteSpace($OutputFile)) {
            [Console]::Error.WriteLine("Error: $argument requires a file path.")
            Write-Usage
            exit 2
        }
    }
    elseif ($argument.StartsWith('--output=')) {
        $OutputFile = $argument.Substring('--output='.Length)
        if ([string]::IsNullOrWhiteSpace($OutputFile)) {
            [Console]::Error.WriteLine('Error: --output requires a file path.')
            Write-Usage
            exit 2
        }
    }
    elseif ($argument -eq '-h' -or $argument -eq '--help') {
        Write-Usage
        exit 0
    }
    elseif ($argument.StartsWith('-')) {
        [Console]::Error.WriteLine("Error: unknown option: $argument")
        Write-Usage
        exit 2
    }
    elseif ($null -ne $PlaylistUrl) {
        [Console]::Error.WriteLine('Error: only one playlist URL may be provided.')
        Write-Usage
        exit 2
    }
    else {
        $PlaylistUrl = $argument
    }
}

if ([string]::IsNullOrWhiteSpace($PlaylistUrl)) {
    Write-Usage
    exit 2
}

if ($Format -notin @('youtube-playlist', 'loop')) {
    [Console]::Error.WriteLine("Error: unsupported format: $Format")
    Write-Usage
    exit 2
}

if ($null -eq (Get-Command 'yt-dlp' -ErrorAction SilentlyContinue)) {
$installMessage = @"
Error: yt-dlp is required but was not found.

Installation options:
  winget:     winget install --source winget --id yt-dlp.yt-dlp
  Scoop:      scoop install yt-dlp
  Chocolatey: choco install yt-dlp

See the official installation guide for other methods:
  $InstallUrl
"@
    [Console]::Error.WriteLine($installMessage)
    exit 1
}

# Extract the list query parameter without requiring an additional URL parser.
$playlistMatch = [regex]::Match($PlaylistUrl, '(?:^|[?&])list=([^&#]+)')
if (-not $playlistMatch.Success) {
    [Console]::Error.WriteLine(
        'Error: URL does not contain a playlist ID in a "list" query parameter.'
    )
    Write-Usage
    exit 2
}

$playlistId = [Uri]::UnescapeDataString($playlistMatch.Groups[1].Value)
if ($playlistId -notmatch '^[A-Za-z0-9_-]+$') {
    Stop-WithError -Message "playlist ID contains unexpected characters: $playlistId" -ExitCode 2
}

# --yes-playlist is needed when the input is a watch URL containing a playlist.
# Flat extraction retrieves playlist metadata without downloading any videos.
$printTemplate = "%(id)s`t%(duration)s"
$ytDlpArguments = @(
    '--yes-playlist',
    '--flat-playlist',
    '--print', $printTemplate,
    '--', $PlaylistUrl
)

$entries = @(& yt-dlp @ytDlpArguments)
$ytDlpExitCode = $LASTEXITCODE

if ($ytDlpExitCode -ne 0) {
    Stop-WithError -Message 'yt-dlp could not read the playlist.'
}

if ($entries.Count -eq 0) {
    Stop-WithError -Message "yt-dlp returned no videos for playlist $playlistId."
}

$items = New-Object 'System.Collections.Generic.List[object]'
$skipped = 0

foreach ($entry in $entries) {
    $parts = ([string] $entry) -split "`t", 2
    if ($parts.Count -ne 2) {
        Stop-WithError -Message 'yt-dlp returned an invalid playlist entry.'
    }

    $videoId = $parts[0]
    $durationText = $parts[1]

    if ($videoId -notmatch '^[A-Za-z0-9_-]+$') {
        Stop-WithError -Message 'yt-dlp returned an invalid or missing video ID.'
    }

    if ([string]::IsNullOrWhiteSpace($durationText) -or
        $durationText -in @('NA', 'none', 'null')) {
        [Console]::Error.WriteLine(
            "Warning: skipping video $videoId because its duration is unavailable."
        )
        $skipped += 1
        continue
    }

    if ($durationText -notmatch '^[0-9]+([.][0-9]+)?$') {
        Stop-WithError -Message "video $videoId has an invalid duration: $durationText"
    }

    $duration = [decimal]::Parse(
        $durationText,
        [Globalization.CultureInfo]::InvariantCulture
    )

    if ($Format -eq 'youtube-playlist') {
        $items.Add([PSCustomObject]@{
            id       = $videoId
            duration = $duration
        })
    }
    else {
        $items.Add([PSCustomObject]@{
            engine   = 'video'
            props    = "https://www.youtube.com/watch?v=$videoId"
            duration = $duration
        })
    }
}

if ($items.Count -eq 0) {
    Stop-WithError -Message 'no playlist videos had an available duration.'
}

if ($null -eq $OutputFile) {
    $OutputFile = "$playlistId.json"
}

try {
    if ([IO.Path]::IsPathRooted($OutputFile)) {
        $outputPath = [IO.Path]::GetFullPath($OutputFile)
    }
    else {
        $outputPath = [IO.Path]::GetFullPath(
            (Join-Path -Path (Get-Location).Path -ChildPath $OutputFile)
        )
    }
}
catch {
    Stop-WithError -Message "invalid output path: $OutputFile" -ExitCode 2
}

if (Test-Path -LiteralPath $outputPath -PathType Container) {
    Stop-WithError -Message "output path is a directory: $OutputFile" -ExitCode 2
}

$outputDirectory = [IO.Path]::GetDirectoryName($outputPath)
if (-not (Test-Path -LiteralPath $outputDirectory -PathType Container)) {
    Stop-WithError -Message "output directory does not exist: $outputDirectory" -ExitCode 2
}

$outputName = [IO.Path]::GetFileName($outputPath)
$outputTemp = Join-Path -Path $outputDirectory -ChildPath ".$outputName.$([Guid]::NewGuid().ToString('N')).tmp"

try {
    if ($Format -eq 'youtube-playlist') {
        # -InputObject preserves the array even for a one-video playlist.
        $json = ConvertTo-Json -InputObject ($items.ToArray()) -Depth 2
    }
    else {
        $manifest = [PSCustomObject]@{
            version = 1
            content = $items.ToArray()
        }
        $json = ConvertTo-Json -InputObject $manifest -Depth 3
    }
    $utf8WithoutBom = New-Object System.Text.UTF8Encoding -ArgumentList $false
    [IO.File]::WriteAllText(
        $outputTemp,
        $json + [Environment]::NewLine,
        $utf8WithoutBom
    )
    Move-Item -LiteralPath $outputTemp -Destination $outputPath -Force
}
catch {
    Stop-WithError -Message "could not write output file: $($_.Exception.Message)"
}
finally {
    if (Test-Path -LiteralPath $outputTemp) {
        Remove-Item -LiteralPath $outputTemp -Force -ErrorAction SilentlyContinue
    }
}

Write-Host "Wrote $($items.Count) video(s) to $OutputFile"
if ($skipped -gt 0) {
    [Console]::Error.WriteLine(
        "Skipped $skipped video(s) with unavailable durations."
    )
}
