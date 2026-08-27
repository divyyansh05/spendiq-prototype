#!/usr/bin/env bash
# ============================================================
# TechTorch Prototype — one-shot environment setup (macOS / Linux)
# Run from inside your project root:  bash setup_mac_linux.sh
# Safe to re-run.
# ============================================================
set -u  # (intentionally NOT -e: we want to tolerate optional-install failures)

VENV="techtorch-venv"
PYBIN="python3.11"

echo "──────────────────────────────────────────────"
echo " TechTorch prototype environment setup"
echo "──────────────────────────────────────────────"

# 1) Python 3.11 check
if ! command -v $PYBIN >/dev/null 2>&1; then
  echo "⚠  $PYBIN not found. PySpark is happiest on Python 3.11."
  echo "   Install it:  macOS:  brew install python@3.11"
  echo "                Linux:  sudo apt install python3.11 python3.11-venv"
  echo "   Falling back to 'python3' — Spark may misbehave on 3.12/3.13."
  PYBIN="python3"
fi
echo "→ Using: $($PYBIN --version 2>&1)"

# 2) Java check (needed for Spark)
if command -v java >/dev/null 2>&1; then
  echo "→ Java: $(java -version 2>&1 | head -1)"
  echo "   (Spark 3.5 wants Java 8/11/17. If Spark fails later, install Temurin 17:"
  echo "     macOS: brew install --cask temurin@17 )"
else
  echo "⚠  Java not found. Spark won't run without it. Non-Spark path still works."
  echo "   macOS: brew install --cask temurin@17   |   Linux: sudo apt install openjdk-17-jdk"
fi

# 3) Folder structure
echo "→ Creating folder structure..."
mkdir -p data/raw data/processed \
         src/ingestion src/transform src/quality src/ai src/serving \
         docs tests notebooks
touch data/raw/.gitkeep data/processed/.gitkeep notebooks/.gitkeep

# 4) Virtual environment
if [ ! -d "$VENV" ]; then
  echo "→ Creating virtual environment: $VENV"
  $PYBIN -m venv "$VENV"
else
  echo "→ venv $VENV already exists, reusing."
fi
# shellcheck disable=SC1091
source "$VENV/bin/activate"
python -m pip install --upgrade pip wheel setuptools >/dev/null 2>&1
echo "→ venv active: $(python --version 2>&1)  |  pip $(pip --version | awk '{print $2}')"

# 5) Core install (must succeed)
echo "→ Installing CORE requirements..."
if pip install -r requirements-core.txt; then
  echo "✓ Core install OK"
else
  echo "✗ Core install FAILED — stop and fix this before the session."
  exit 1
fi

# 6) Optional/heavy installs (each isolated; failure tolerated)
echo "→ Installing OPTIONAL/HEAVY packages (isolated)..."
while IFS= read -r line; do
  # skip comments/blank
  case "$line" in \#*|"") continue ;; esac
  pkg="$line"
  echo "   • $pkg"
  if pip install "$pkg" >/tmp/pipopt.log 2>&1; then
    echo "     ✓ ok"
  else
    echo "     ⚠ FAILED (continuing) — see /tmp/pipopt.log for why"
  fi
done < requirements-optional.txt

# 7) Freeze
pip freeze > requirements-lock.txt
echo "→ Wrote requirements-lock.txt (exact versions installed)"

echo "──────────────────────────────────────────────"
echo " Now run the verifier:   python verify_env.py"
echo "──────────────────────────────────────────────"
