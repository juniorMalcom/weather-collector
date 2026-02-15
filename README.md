# Weather Collector

Python script that pulls NWS observations + hourly forecast temps for multiple stations and logs to Supabase.

## Setup (local)
Set env vars:

PowerShell:
```powershell
$env:SUPABASE_URL="YOUR_URL"
$env:SUPABASE_SERVICE_KEY="YOUR_SERVICE_KEY"
python main.py
