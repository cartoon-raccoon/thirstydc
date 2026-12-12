#!/usr/bin/env python3
"""
Fetches weather traces from the OpenMeteo Historical API.

Uses the normalized date of 2024-03-01, as seen in both thirstydc and OpenDC-STEAM.

Writes two files per workload to WEATHER_DIR:

- <workload>.csv: the raw Open-Meteo response, with a 3-line site header.
- <workload>.parquet: the hourly data only.
"""

import argparse
import sys
import urllib.parse
import urllib.request
from datetime import timedelta
from pathlib import Path

import pandas as pd
import pyarrow.compute as pc
import pyarrow.parquet as pq

# this file is in scripts/, so the project root is one level up
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from thirstydc.config import SUBMISSION_TIME, WORKLOAD_TRACES, WORKLOADS, WEATHER_DIR  # noqa: E402

API_URL = "https://archive-api.open-meteo.com/v1/archive"

# the hourly variables the water model needs
HOURLY_VARIABLES = ("temperature_2m", "relative_humidity_2m")

# use ERA5 for every site, so that all sites and years come from the same reanalysis.
# ERA5 has a 0.25 degree grid (about 25 km), so the site coordinates only need to be
# approximate.
MODEL = "era5"

# weather is fetched for this long before the trace starts and after it ends
PADDING = timedelta(hours=2)

# approximate coordinates of the datacenter that ran each workload
SITES = {
    # SURF datacenter, Amsterdam Science Park, the Netherlands
    "surf": {"latitude": 52.356, "longitude": 4.955},
    # CINECA datacenter (Marconi100), Casalecchio di Reno, Bologna, Italy
    "marconi": {"latitude": 44.479, "longitude": 11.273},
    # Borg cell locations are not disclosed, so Google's datacenter in
    # Lenoir, NC, USA is used as a stand-in.
    "borg": {"latitude": 35.899, "longitude": -81.543},
}


def trace_length(workload: str) -> timedelta:
    """
    Return how long the workload trace lasts: from the first task submission to the
    latest task finish (submission + duration). Both columns are in milliseconds.
    """
    tasks = pq.read_table(WORKLOAD_TRACES / workload / "tasks.parquet",
                          columns=["submission_time", "duration"])
    start_ms = pc.min(tasks["submission_time"]).as_py()
    end_ms = pc.max(pc.add(tasks["submission_time"], tasks["duration"])).as_py()
    return timedelta(milliseconds=end_ms - start_ms)


def normalised_window(workload: str) -> tuple[str, str]:
    """
    Return the first and last UTC hour (YYYY-MM-DDTHH:MM) of the workload, after it
    is moved to start at the normalisation date, with PADDING on both sides.
    """
    start = pd.Timestamp(SUBMISSION_TIME, tz="UTC")
    end = start + trace_length(workload)
    # the API takes whole hours, so round outwards to keep the full padding
    start = (start - PADDING).floor("h")
    end = (end + PADDING).ceil("h")
    return start.strftime("%Y-%m-%dT%H:%M"), end.strftime("%Y-%m-%dT%H:%M")


def fetch_csv(latitude: float, longitude: float, start: str, end: str) -> bytes:
    """Fetch hourly weather for one site and an inclusive date range, as CSV."""
    query = urllib.parse.urlencode({
        "latitude": latitude,
        "longitude": longitude,
        "start_hour": start,
        "end_hour": end,
        "hourly": ",".join(HOURLY_VARIABLES),
        "models": MODEL,
        "timezone": "GMT",
        "format": "csv",
    })
    request = urllib.request.Request(f"{API_URL}?{query}",
                                     headers={"User-Agent": "thirstydc-weather-fetch"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def csv_to_parquet(csv_path: Path, parquet_path: Path):
    """
    Convert an Open-Meteo CSV file to Parquet.

    The first 3 lines of the CSV are the site header and a blank line, so they are
    skipped. The units are removed from the column names, for example
    "temperature_2m (°C)" becomes "temperature_2m". The values are not changed.
    """
    weather = pd.read_csv(csv_path, skiprows=3)
    weather.columns = [name.split(" (")[0] for name in weather.columns]
    # Open-Meteo writes the times without a timezone, but they are in GMT (see fetch_csv).
    weather["time"] = pd.to_datetime(weather["time"], utc=True)
    weather.to_parquet(parquet_path, index=False)


def main():
    parser = argparse.ArgumentParser(description="fetch historical weather for each workload site")
    parser.add_argument("-w", "--workloads", nargs="+", choices=WORKLOADS, default=list(WORKLOADS),
                        help="workloads to fetch weather for (default: all)")
    parser.add_argument("-o", "--output", type=Path, default=WEATHER_DIR,
                        help=f"directory to write the CSV and Parquet files to (default: {WEATHER_DIR})")
    args = parser.parse_args()

    args.output.mkdir(parents=True, exist_ok=True)

    for workload in args.workloads:
        site = SITES[workload]
        start, end = normalised_window(workload)
        print(f"{workload}: {start} to {end} at ({site['latitude']}, {site['longitude']})")

        data = fetch_csv(site["latitude"], site["longitude"], start, end)

        csv_path = args.output / f"{workload}.csv"
        csv_path.write_bytes(data)
        print(f"  wrote {csv_path}")

        parquet_path = csv_path.with_suffix(".parquet")
        csv_to_parquet(csv_path, parquet_path)
        print(f"  wrote {parquet_path}")


if __name__ == "__main__":
    main()
