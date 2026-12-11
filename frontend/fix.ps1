$p = 'src/App.jsx'
$lines = [System.IO.File]::ReadAllLines($p)
$dangling = '{message.role === "assistant" && message.struct'
$removed = 0
$out = New-Object System.Collections.ArrayList
foreach ($line in $lines) {
    if ($line.Trim() -eq $dangling) {
        $removed++
        continue
    }
    $out.Add($line) | Out-Null
}
if ($removed -gt 0) {
    [System.IO.File]::WriteAllLines($p, $out.ToArray())
    "REMOVED $removed dangling line(s)"
} else {
    "NOT FOUND"
}
