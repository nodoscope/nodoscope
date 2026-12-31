# Everything CI checks, on Windows. The steps are in ci.py.
#   powershell -ExecutionPolicy Bypass -File scripts/ci.ps1 [--only python|editor] [--skip-e2e]
uv run --no-project --python 3.12 python (Join-Path $PSScriptRoot 'ci.py') @args
exit $LASTEXITCODE
