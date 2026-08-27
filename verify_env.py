"""
TechTorch Prototype — environment verifier.
Run INSIDE the activated venv:  python verify_env.py

Confirms every tool in the arsenal actually works BEFORE the session.
The Spark check creates a real SparkSession (the thing that fails on Java
mismatch) — not just an import.
"""
import importlib
import sys

GREEN = "\033[92m"; RED = "\033[91m"; YELL = "\033[93m"; DIM = "\033[2m"; END = "\033[0m"

def ok(m):   print(f"  {GREEN}✓{END} {m}")
def bad(m):  print(f"  {RED}✗{END} {m}")
def warn(m): print(f"  {YELL}⚠{END} {m}")

results = {"ok": 0, "fail": 0, "warn": 0}

print("\n" + "="*56)
print(" ENVIRONMENT VERIFICATION")
print("="*56)

# --- Python version ---
print("\n[Python]")
v = sys.version_info
msg = f"Python {v.major}.{v.minor}.{v.micro}"
if (v.major, v.minor) == (3, 11):
    ok(msg + "  (ideal for PySpark)")
else:
    warn(msg + "  (3.11 recommended for PySpark; others may work)")
    results["warn"] += 1

# --- Core imports ---
print("\n[Core libraries]")
core = ["pandas","duckdb","pyarrow","polars","numpy","openpyxl",
        "pydantic","pandera","dotenv","openai","anthropic","tiktoken",
        "fastapi","uvicorn","httpx","requests","pytest","rich"]
for mod in core:
    try:
        importlib.import_module(mod)
        ok(mod); results["ok"] += 1
    except Exception as e:
        bad(f"{mod}  ({type(e).__name__})"); results["fail"] += 1

# --- DuckDB functional test ---
print("\n[DuckDB functional test]")
try:
    import duckdb
    con = duckdb.connect()
    n = con.execute("SELECT count(*) FROM range(1000)").fetchone()[0]
    con.close()
    ok(f"DuckDB query ran (counted {n})"); results["ok"] += 1
except Exception as e:
    bad(f"DuckDB failed: {e}"); results["fail"] += 1

# --- pandas + Excel test ---
print("\n[pandas functional test]")
try:
    import pandas as pd
    df = pd.DataFrame({"a":[1,2,3],"b":["x","y","z"]})
    assert df.shape == (3,2)
    ok("pandas DataFrame ops OK"); results["ok"] += 1
except Exception as e:
    bad(f"pandas failed: {e}"); results["fail"] += 1

# --- Optional: PySpark (the real test — start a session) ---
print("\n[PySpark — creates a real SparkSession]")
try:
    import pyspark  # noqa
    try:
        from pyspark.sql import SparkSession
        spark = (SparkSession.builder
                 .appName("verify")
                 .master("local[1]")
                 .config("spark.ui.enabled","false")
                 .getOrCreate())
        c = spark.createDataFrame([(1,),(2,),(3,)], ["n"]).count()
        spark.stop()
        ok(f"SparkSession started and ran (counted {c}) — Spark is GO"); results["ok"] += 1
    except Exception as e:
        warn(f"pyspark imports but SparkSession FAILED: {type(e).__name__}: {str(e)[:120]}")
        warn("  → usually Java: install Temurin 17 and set JAVA_HOME. Non-Spark path unaffected.")
        results["warn"] += 1
except ImportError:
    warn("pyspark not installed (optional). Skip if you're using DuckDB/pandas."); results["warn"] += 1

# --- Optional: dbt-duckdb ---
print("\n[dbt-duckdb]")
try:
    import dbt.adapters.duckdb  # noqa
    ok("dbt-duckdb importable"); results["ok"] += 1
except Exception:
    warn("dbt-duckdb not installed (optional)"); results["warn"] += 1

# --- Optional: chromadb ---
print("\n[chromadb]")
try:
    import chromadb  # noqa
    ok("chromadb importable"); results["ok"] += 1
except Exception:
    warn("chromadb not installed (optional)"); results["warn"] += 1

# --- Summary ---
print("\n" + "="*56)
print(f" SUMMARY:  {GREEN}{results['ok']} ok{END}   "
      f"{YELL}{results['warn']} warn{END}   "
      f"{RED}{results['fail']} fail{END}")
print("="*56)
if results["fail"] == 0:
    print(f"{GREEN} Core arsenal is READY. Warnings are optional tools you can ignore\n"
          f" unless the task needs them.{END}\n")
    sys.exit(0)
else:
    print(f"{RED} Fix the failures above before 7:30 — core tools must work.{END}\n")
    sys.exit(1)
