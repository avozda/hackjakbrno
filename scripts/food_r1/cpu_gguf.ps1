<#
CPU path for this Windows PC (Ryzen 5 PRO, 31 GB RAM, no GPU) with the READY-MADE community GGUF of Food-R1
(AKMESSI/Food-R1-GGUF; downloaded by the coordinator into models\Food-R1-GGUF: Q4_K_M 5.03 GB + mmproj F16 1.16 GB).
No conversion needed. PREPARED, NOT RUN: waits for the download to finish.

  scripts\food_r1\cpu_gguf.ps1 -Step verify     # sha256 of both files against checksums.sha256
  scripts\food_r1\cpu_gguf.ps1 -Step ollama     # try Ollama 0.40.17 (Modelfile, no new binaries) + check_food_r1
  scripts\food_r1\cpu_gguf.ps1 -Step llama      # only if Ollama cannot do the projector: llama-server b12818 (25 MB zip)

Whichever serves it, the API side is the same:
  $env:VISION_ESTIMATOR="food_r1"; $env:FOOD_R1_URL="<printed url>"; $env:FOOD_R1_MODEL="food-r1-cpu"; $env:FOOD_R1_TIMEOUT="1200"
  .venv\Scripts\python.exe -m training.check_food_r1
Expected RAM ~9 GB (5.0 + 1.2 GB files, KV 8192 x 147 KB = 1.2 GB, buffers). Expected time per pair 2-6 min (ESTIMATE, not measured).
#>
param(
    [ValidateSet("verify", "ollama", "llama")] [string]$Step = "verify",
    [string]$Dir = "models\Food-R1-GGUF",
    [string]$Name = "food-r1-cpu",
    [string]$Build = "b12818",
    [int]$Threads = 6,
    [int]$Port = 8080
)
$ErrorActionPreference = "Stop"
Set-Location (Resolve-Path "$PSScriptRoot\..\..")

function Find-Gguf([string]$pattern) {
    $f = Get-ChildItem $Dir -Recurse -Filter $pattern -File | Where-Object { $_.Name -notlike "*.incomplete" } | Select-Object -First 1
    if (-not $f) { throw "no $pattern in $Dir (download not finished?)" }
    $f
}
function Step-Verify {
    # checksums.sha256 lists every file of the repo (BF16, Q5, Q6, Q8 ...); only the two we use are required
    $need = @("Food-R1-Q4_K_M.gguf", "mmproj-Food-R1-F16.gguf")
    $sums = Get-Content (Join-Path $Dir "checksums.sha256") | Where-Object { $_.Trim() }
    $ok = @()
    foreach ($line in $sums) {
        $p = $line.Trim() -split "\s+", 2
        $leaf = Split-Path ($p[1].TrimStart("*")) -Leaf
        $file = Get-ChildItem $Dir -Recurse -Filter $leaf -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -notlike "*.incomplete" } | Select-Object -First 1
        if (-not $file) { continue }
        $h = (Get-FileHash $file.FullName -Algorithm SHA256).Hash.ToLower()
        if ($h -ne $p[0].ToLower()) { throw "BAD SHA256 $leaf (have $h, want $($p[0]))" }
        Write-Host "OK      $leaf"; $ok += $leaf
    }
    $miss = $need | Where-Object { $_ -notin $ok }
    if ($miss) { throw "not verified (missing or still downloading): $($miss -join ', ')" }
}
function Step-Ollama {
    $m = Find-Gguf "*Q4_K_M*.gguf"; $p = Find-Gguf "mmproj*.gguf"
    $mf = Join-Path $Dir "Modelfile"
    # Two FROM lines (language model + projector) are documented only for MiniCPM-V; for Qwen3-VL this is an attempt.
    @("FROM $($m.FullName)", "FROM $($p.FullName)", "PARAMETER temperature 0", "PARAMETER num_ctx 8192") | Set-Content $mf -Encoding ascii
    ollama create $Name -f $mf
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Ollama could not import the GGUF + projector. Needed instead: llama-server from llama.cpp $Build (llama-$Build-bin-win-cpu-x64.zip, 25 MB, github.com/ggml-org/llama.cpp/releases/tag/$Build); then -Step llama."
        exit 1
    }
    $env:FOOD_R1_URL = "http://127.0.0.1:11434/v1"; $env:FOOD_R1_MODEL = $Name; $env:FOOD_R1_TIMEOUT = "1200"; $env:VISION_ESTIMATOR = "food_r1"
    .venv\Scripts\python.exe -m training.check_food_r1
}
function Step-Llama {
    $m = Find-Gguf "*Q4_K_M*.gguf"; $p = Find-Gguf "mmproj*.gguf"
    $tools = "tools\llama.cpp"; New-Item -ItemType Directory -Force $tools | Out-Null
    if (-not (Test-Path "$tools\llama-server.exe")) {
        $zip = "$tools\llama-$Build-bin-win-cpu-x64.zip"
        Invoke-WebRequest "https://github.com/ggml-org/llama.cpp/releases/download/$Build/llama-$Build-bin-win-cpu-x64.zip" -OutFile $zip
        Expand-Archive $zip -DestinationPath $tools -Force
    }
    Write-Host "FOOD_R1_URL=http://127.0.0.1:$Port/v1  FOOD_R1_MODEL=$Name"
    # -ub 2048: one photo's image batch fits one micro-batch; --temp 0 as in the colleague's run; --alias = FOOD_R1_MODEL
    & "$tools\llama-server.exe" -m $m.FullName --mmproj $p.FullName --alias $Name -c 8192 -np 1 -t $Threads -tb $Threads -b 2048 -ub 2048 --temp 0 --jinja --host 127.0.0.1 --port $Port
}
switch ($Step) { "verify" { Step-Verify } "ollama" { Step-Verify; Step-Ollama } "llama" { Step-Verify; Step-Llama } }
