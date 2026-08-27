# ============================================================
# TechTorch Prototype — one-shot environment setup (Windows / PowerShell)
# Run from inside your project root:  powershell -ExecutionPolicy Bypass -File setup_windows.ps1
# Safe to re-run.
# ============================================================

$ErrorActionPreference = "Continue"
$VENV = "techtorch-venv"

Write-Host "──────────────────────────────────────────────"
Write-Host " TechTorch prototype environment setup (Windows)"
Write-Host "──────────────────────────────────────────────"

# 1) Python 3.11 check
$py = "python"
try {
  $ver = (& python --version) 2>&1
  Write-Host "→ Python found: $ver"
  if ($ver -notmatch "3\.11") {
    Write-Host "⚠  Not Python 3.11. PySpark is happiest on 3.11. If you have the launcher, this script will try 'py -3.11'."
    try { & py -3.11 --version | Out-Null; $py = "py -3.11" } catch { }
  }
} catch {
  Write-Host "✗ Python not found. Install Python 3.11 from https://www.python.org/downloads/"
  exit 1
}

# 2) Java check (for Spark)
try {
  $jv = (& java -version) 2>&1 | Select-Object -First 1
  Write-Host "→ Java: $jv  (Spark 3.5 wants Java 8/11/17)"
} catch {
  Write-Host "⚠  Java not found. Spark won't run. Install Temurin 17: https://adoptium.net/  (non-Spark path still works)"
}

# 3) Folder structure
Write-Host "→ Creating folder structure..."
$dirs = @("data\raw","data\processed","src\ingestion","src\transform","src\quality","src\ai","src\serving","docs","tests","notebooks")
foreach ($d in $dirs) { New-Item -ItemType Directory -Force -Path $d | Out-Null }
"" | Out-File -FilePath "data\raw\.gitkeep" -Encoding utf8
"" | Out-File -FilePath "data\processed\.gitkeep" -Encoding utf8
"" | Out-File -FilePath "notebooks\.gitkeep" -Encoding utf8

# 4) Virtual environment
if (-not (Test-Path $VENV)) {
  Write-Host "→ Creating virtual environment: $VENV"
  Invoke-Expression "$py -m venv $VENV"
} else {
  Write-Host "→ venv $VENV already exists, reusing."
}
& ".\$VENV\Scripts\Activate.ps1"
python -m pip install --upgrade pip wheel setuptools | Out-Null
Write-Host "→ venv active: $(python --version)"

# 5) Core install (must succeed)
Write-Host "→ Installing CORE requirements..."
pip install -r requirements-core.txt
if ($LASTEXITCODE -ne 0) { Write-Host "✗ Core install FAILED — fix before the session."; exit 1 }
Write-Host "✓ Core install OK"

# 6) Optional/heavy installs (isolated; tolerate failure)
Write-Host "→ Installing OPTIONAL/HEAVY packages (isolated)..."
Get-Content requirements-optional.txt | ForEach-Object {
  $line = $_.Trim()
  if ($line -eq "" -or $line.StartsWith("#")) { return }
  Write-Host "   • $line"
  pip install $line 2>&1 | Out-Null
  if ($LASTEXITCODE -eq 0) { Write-Host "     ✓ ok" } else { Write-Host "     ⚠ FAILED (continuing)" }
}

# 7) Freeze
pip freeze > requirements-lock.txt
Write-Host "→ Wrote requirements-lock.txt"

Write-Host "──────────────────────────────────────────────"
Write-Host " Now run the verifier:   python verify_env.py"
Write-Host "──────────────────────────────────────────────"
