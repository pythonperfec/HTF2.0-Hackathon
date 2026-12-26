$base = "http://127.0.0.1:8790"
function Post($p, $b) {
  $b.contract = "agent-search/1"
  Invoke-RestMethod "$base$p" -Method Post -ContentType "application/json" -Body ($b | ConvertTo-Json -Depth 5)
}
$tests = @(
  @("IANA HTTP status code registry Teapot Conflict Gone reference", $null),
  @("biography birth year of the architect who designed the Sydney Opera House", $null),
  @("1996 Atlanta Summer Olympics overall medal table Italy", $null),
  @("newest Rust stable release as of April 1 2025 official Rust blog", $null),
  @("Nike FY2023 Form 10-K consolidated balance sheets inventories", $null),
  @("Marbury v. Madison 5 U.S. 137 majority opinion judicial review", $null),
  @("2008 Beijing Summer Olympics medal table Germany", $null),
  @("RFC 9110 HTTP semantics idempotent methods", $null),
  @("Azure Functions review", "finance"),
  @("Azure Functions review", "security")
)
foreach ($t in $tests) {
  "`n##### $($t[0]) [$($t[1])]"
  try {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $f = Post "/find" @{ query = $t[0]; role = $t[1]; freshness = $null }
    "find: $($sw.ElapsedMilliseconds) ms"
    $f.results | Select-Object -First 5 | ForEach-Object { "  $($_.trust)  $($_.url)" }
    $u = $f.results[0].url
    $i = Post "/inspect" @{ url = $u; query = $t[0] }
    "warnings: $($i.warnings | ConvertTo-Json -Compress)"
    foreach ($s in ($i.outline | Select-Object -First 3)) {
      "  [$($s.kind)] $($s.tokens) $($s.title)"
      $c = (Post "/open" @{ url = $u; slice_id = $s.slice_id }).content -replace '\s+', ' '
      "     " + $c.Substring(0, [Math]::Min(200, $c.Length))
    }
  } catch { "  FAILED: $($_.Exception.Message) $($_.ErrorDetails.Message)" }
}