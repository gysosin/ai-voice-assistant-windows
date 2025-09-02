$ErrorActionPreference = 'Stop'

if (!(Test-Path .venv)) {
  Write-Host 'Creating virtual environment (.venv)...'
  py -3.11 -m venv .venv
}

Write-Host 'Activating virtual environment...'
. .\.venv\Scripts\Activate.ps1

Write-Host 'Installing requirements...'
pip install -r requirements.txt

if (Test-Path .env) {
  Write-Host 'Loaded .env for configuration.'
} else {
  Write-Warning 'No .env found. Copy .env.example to .env and set PERPLEXITY_API_KEY.'
}

Write-Host 'Starting Perplexity Chat app...'
python -m src.app

