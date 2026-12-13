# AC3 demo: the public edge answers 404 for /metrics while the private
# listener serves 200. Requires the API + metrics listener to be running
# (python -m app.serve) and curl.exe (shipped with Windows 10+).
#
# The captured log masks the loopback host as <loopback>; the status line and
# headers are unmodified curl output.
param(
  [int]$EdgePort = 8080,
  [int]$MetricsPort = 9100,
  [string]$Out = 'docs/checks/ac3-edge-404.txt',
  [string]$Token = 'local-demo-edge'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = if ($env:PYTHON) { $env:PYTHON } else { 'python' }
$loop = [System.Net.IPAddress]::Loopback.ToString()
$edgeBase = 'http://' + $loop + ':' + $EdgePort
$metricsBase = 'http://' + $loop + ':' + $MetricsPort
$env:DEMO_INTERNAL_TOKEN = $Token
$env:METRICS_UPSTREAM = $metricsBase

$edge = Start-Process -FilePath $py -ArgumentList '-m','uvicorn','app.edge_demo:edge_app','--host',$loop,'--port',"$EdgePort",'--log-level','warning' -PassThru -WindowStyle Hidden
try {
  $ready = $false
  for ($i = 0; $i -lt 40; $i++) {
    try { Invoke-WebRequest ($edgeBase + '/healthz') -UseBasicParsing -TimeoutSec 2 | Out-Null; $ready = $true; break }
    catch { Start-Sleep -Milliseconds 500 }
  }
  if (-not $ready) { throw 'edge listener did not start' }

  function Mask([string]$text) { return ($text -replace [regex]::Escape($loop), '<loopback>') }
  $lines = New-Object System.Collections.Generic.List[string]
  $lines.Add('# AC3: public edge vs private metrics listener')
  $lines.Add('generated_at=' + (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'))
  $lines.Add('edge_port=' + $EdgePort + ' metrics_port=' + $MetricsPort)
  $lines.Add('')
  $lines.Add('## 1. public path through the edge, no internal header')
  $lines.Add('$ curl -sS -D - -o NUL "' + (Mask $edgeBase) + '/metrics"')
  $public = & curl.exe -sS -D - -o NUL ($edgeBase + '/metrics') 2>&1
  foreach ($line in $public) { $lines.Add((Mask ([string]$line)).TrimEnd()) }
  $lines.Add('')
  $lines.Add('## 2. same edge, internal header present (control: the path exists upstream)')
  $lines.Add('$ curl -sS -o NUL -w "%{http_code}" -H "X-Internal-Edge: $Token" "' + (Mask $edgeBase) + '/metrics"')
  $control = & curl.exe -sS -o NUL -w '%{http_code}' -H "X-Internal-Edge: $Token" ($edgeBase + '/metrics') 2>&1
  $lines.Add('http_code=' + ([string]$control).Trim())
  $lines.Add('')
  $lines.Add('## 3. private listener directly, reachable only from the private network')
  $lines.Add('$ curl -sS -D - -o ac3-private-body.txt "' + (Mask $metricsBase) + '/metrics"')
  $privateHeaders = & curl.exe -sS -D - -o ac3-private-body.txt ($metricsBase + '/metrics') 2>&1
  foreach ($line in $privateHeaders) { $lines.Add((Mask ([string]$line)).TrimEnd()) }
  $lines.Add('')
  $lines.Add('private body: first 12 lines')
  Get-Content ac3-private-body.txt -TotalCount 12 | ForEach-Object { $lines.Add([string]$_) }
  Remove-Item ac3-private-body.txt -ErrorAction SilentlyContinue
  $lines.Add('')
  $lines.Add('RESULT=' + $(if (([string]$public -match '404') -and (([string]$control).Trim() -eq '200') -and ([string]$privateHeaders -match '200')) { 'PASS' } else { 'FAIL' }))

  $outPath = Join-Path $root $Out
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $outPath) | Out-Null
  Set-Content -Path $outPath -Value $lines -Encoding utf8
  Get-Content $outPath
}
finally {
  if ($edge -and -not $edge.HasExited) { Stop-Process -Id $edge.Id -Force -ErrorAction SilentlyContinue }
}
