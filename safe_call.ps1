param([string]$Spec, [int]$Timeout = 90, [switch]$Full)
$t0 = Get-Date
$j = Start-Job -ArgumentList $Spec { param($Spec) Set-Location C:\Users\fortd\work\win-fast; uv run --offline python call.py $Spec 2>&1 | Where-Object { $_ -notmatch 'INFO|comtypes|^\s{10,}' } }
if (Wait-Job $j -Timeout $Timeout) {
    $out = Receive-Job $j
    if ($Full) { $out } else { $out | Where-Object { $_ -match '^--- |failed|^macro |^win |error' } }
} else {
    "TIMEOUT nach $Timeout s"
    Stop-Job $j
    Get-Process python -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '*win-fast*' } | Stop-Process -Force
}
Remove-Job $j -Force
"gesamt: {0:N1} s" -f ((Get-Date) - $t0).TotalSeconds
