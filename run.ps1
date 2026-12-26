param(
    [ValidateSet("check","practice","serve")][string]$Mode = "check",
    [string]$Query = "RFC 9110 HTTP semantics"
)
Get-Content .env.local | ForEach-Object {
    if ($_ -match '^\s*([^#=\s]+)\s*=\s*(.*)$') { Set-Item "env:$($Matches[1])" $Matches[2].Trim() }
}
$env:FIXTURE_MODE = "0"; $env:PORT = "8790"
if ($Mode -eq "serve") { & .\.venv\Scripts\python.exe server.py --port 8790; exit }
$env:MODE = $Mode; $env:QUERY = $Query
$env:NAME = "Kanishk"; $env:TEAM_NAME = "AltF4"; $env:EMAIL = $env:CONTACT_EMAIL
$env:ENGINE_NAME = "altFfour"
$env:ENGINE_CMD = ".venv/Scripts/python.exe server.py --port 8790"
& "C:\Program Files\Git\bin\bash.exe" run-benchmark.sh
$env:MODE = "check"