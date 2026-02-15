import os
import requests
from datetime import datetime, timedelta, timezone
from supabase import create_client, Client

# ---------------------------------
# Supabase Setup
# ---------------------------------

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY")

if not SUPABASE_URL or not SUPABASE_KEY:
    raise Exception("Missing Supabase environment variables.")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# ---------------------------------
# Configuration
# ---------------------------------

stations = {
    "NYC_Central_Park": {"id": "KNYC", "lat": 40.78333, "lon": -73.96667},
    "Newark_EWR": {"id": "KEWR", "lat": 40.68250, "lon": -74.16944},
    "JFK": {"id": "KJFK", "lat": 40.63915, "lon": -73.76393},
    "LaGuardia": {"id": "KLGA", "lat": 40.77917, "lon": -73.88000},
    "Teterboro": {"id": "KTEB", "lat": 40.85889, "lon": -74.05667}
}

headers = {
    "User-Agent": "weather-collector-script",
    "Accept": "application/geo+json"
}

utc = timezone.utc

# ---------------------------------
# Helper Functions
# ---------------------------------

def c_to_f(c):
    if c is None:
        return None
    return round((c * 9/5) + 32, 2)

def ms_to_mph(ms):
    if ms is None:
        return None
    return round(ms * 2.23694, 2)

def format_hour_label(hour_24):
    hour = hour_24 % 24
    suffix = "am" if hour < 12 else "pm"
    hour12 = hour % 12
    if hour12 == 0:
        hour12 = 12
    return f"{hour12}{suffix}"

# ---------------------------------
# Forecast Window (UTC)
# ---------------------------------

now_utc = datetime.now(utc)

today_date = now_utc.date()
tomorrow_date = today_date + timedelta(days=1)

forecast_start = now_utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
forecast_end = forecast_start + timedelta(hours=37)

# Hard stop at tomorrow 23:00 UTC
tomorrow_23utc = datetime.combine(
    tomorrow_date,
    datetime.strptime("23:00", "%H:%M").time(),
    tzinfo=utc
)

if forecast_end > tomorrow_23utc:
    forecast_end = tomorrow_23utc

rows = []

# ---------------------------------
# Main Loop
# ---------------------------------

for location_name, info in stations.items():

    station_id = info["id"]
    lat = info["lat"]
    lon = info["lon"]

    # ---------------------------------
    # Current Observation
    # ---------------------------------

    obs_url = f"https://api.weather.gov/stations/{station_id}/observations/latest"
    obs_response = requests.get(obs_url, headers=headers)
    obs_response.raise_for_status()
    obs = obs_response.json()["properties"]

    nws_dt_utc = datetime.fromisoformat(obs["timestamp"]).astimezone(utc)

    row_data = {
        "location": location_name,
        "obs_date": now_utc.date().isoformat(),
        "obs_time": now_utc.time().strftime("%H:%M:%S"),
        "nws_obs_ts": nws_dt_utc.isoformat(),
        "current_temp_f": c_to_f(obs["temperature"]["value"]),
        "current_dewpoint_f": c_to_f(obs["dewpoint"]["value"]),
        "relative_humidity_pct": obs["relativeHumidity"]["value"],
        "wind_chill_f": c_to_f(obs["windChill"]["value"] if obs["windChill"] else None),
        "wind_direction_deg": obs["windDirection"]["value"],
        "wind_speed_mph": ms_to_mph(obs["windSpeed"]["value"]),
        "six_hr_high_temp_f": c_to_f(obs.get("maxTemperatureLast6Hours", {}).get("value")),
        "six_hr_low_temp_f": c_to_f(obs.get("minTemperatureLast6Hours", {}).get("value")),
        "yday_high_temp_f": None,
        "yday_low_temp_f": None
    }

    # ---------------------------------
    # Yesterday High / Low (UTC-based)
    # ---------------------------------

    yesterday_date = today_date - timedelta(days=1)

    yday_url = f"https://api.weather.gov/stations/{station_id}/observations?limit=300"
    yday_response = requests.get(yday_url, headers=headers)
    yday_response.raise_for_status()
    yday_data = yday_response.json()["features"]

    temps = []

    for obs_entry in yday_data:
        obs_time = datetime.fromisoformat(
            obs_entry["properties"]["timestamp"]
        ).astimezone(utc)

        if obs_time.date() == yesterday_date:
            temp_c = obs_entry["properties"]["temperature"]["value"]
            if temp_c is not None:
                temps.append(c_to_f(temp_c))

    if temps:
        row_data["yday_high_temp_f"] = max(temps)
        row_data["yday_low_temp_f"] = min(temps)

    # ---------------------------------
    # Pre-build Forecast Columns
    # ---------------------------------

    for suffix in ["td", "tm"]:
        for hour in range(24):
            hour_label = format_hour_label(hour)
            row_data[f"{hour_label}_{suffix}_temp"] = None

    # ---------------------------------
    # Grid Lookup
    # ---------------------------------

    points_url = f"https://api.weather.gov/points/{lat},{lon}"
    points_response = requests.get(points_url, headers=headers)
    points_response.raise_for_status()
    points_data = points_response.json()["properties"]

    grid_id = points_data["gridId"]
    grid_x = points_data["gridX"]
    grid_y = points_data["gridY"]

    hourly_url = f"https://api.weather.gov/gridpoints/{grid_id}/{grid_x},{grid_y}/forecast/hourly"
    hourly_response = requests.get(hourly_url, headers=headers)
    hourly_response.raise_for_status()
    periods = hourly_response.json()["properties"]["periods"]

    # ---------------------------------
    # Fill Forecast Temps (UTC)
    # ---------------------------------

    for period in periods:

        dt = datetime.fromisoformat(period["startTime"]).astimezone(utc)

        if dt < forecast_start or dt > forecast_end:
            continue

        if dt.date() == today_date:
            suffix = "td"
        elif dt.date() == tomorrow_date:
            suffix = "tm"
        else:
            continue

        hour_label = format_hour_label(dt.hour)
        row_data[f"{hour_label}_{suffix}_temp"] = period["temperature"]

    rows.append(row_data)

# ---------------------------------
# UPSERT INTO SUPABASE
# ---------------------------------

response = supabase.table("weather_snapshots") \
    .upsert(rows, on_conflict="location,nws_obs_ts") \
    .execute()

print("UTC Run complete. Rows processed:", len(rows))
