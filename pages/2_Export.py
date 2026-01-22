import streamlit as st
import pandas as pd
import json
import os
import io
import zipfile
from datetime import datetime
from pathlib import Path

# Cache directory
CACHE_DIR = Path("cache")


def get_cache_path(cache_type: str, identifier: str = "") -> Path:
    """Get the path for a cache file."""
    if identifier:
        return CACHE_DIR / f"{cache_type}_{identifier}.json"
    return CACHE_DIR / f"{cache_type}.json"


def load_from_cache(cache_type: str, identifier: str = "") -> dict | list | None:
    """Load data from cache file."""
    cache_path = get_cache_path(cache_type, identifier)
    if cache_path.exists():
        try:
            with open(cache_path, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return None
    return None


def save_to_cache(data: dict | list, cache_type: str, identifier: str = ""):
    """Save data to cache file."""
    cache_path = get_cache_path(cache_type, identifier)
    try:
        with open(cache_path, "w") as f:
            json.dump(data, f)
    except IOError:
        pass


def load_hr_zones() -> list | None:
    """Load saved HR zones from local file."""
    zones_path = CACHE_DIR / "hr_zones.json"
    if zones_path.exists():
        try:
            with open(zones_path, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return None
    return None


def get_default_hr_zones() -> list:
    """Get default HR zone configuration."""
    return [
        {"min": 0, "max": 120},
        {"min": 121, "max": 140},
        {"min": 141, "max": 160},
        {"min": 161, "max": 180},
        {"min": 181, "max": 999},
    ]


def get_activity_streams(access_token: str, activity_id: int, keys: str = "heartrate,time", use_cache: bool = True) -> dict:
    """Get detailed streams for an activity with optional caching."""
    import requests

    requested_keys = set(keys.split(","))

    if use_cache:
        cached = load_from_cache("stream", str(activity_id))
        if cached:
            cached_keys = set(cached.keys())
            if requested_keys.issubset(cached_keys):
                return cached
            all_keys = requested_keys.union(cached_keys)
            keys = ",".join(all_keys)

    response = requests.get(
        f"https://www.strava.com/api/v3/activities/{activity_id}/streams",
        headers={"Authorization": f"Bearer {access_token}"},
        params={"keys": keys, "key_by_type": "true"}
    )
    if response.status_code == 200:
        data = response.json()
        if use_cache:
            cached = load_from_cache("stream", str(activity_id))
            if cached:
                cached.update(data)
                data = cached
        save_to_cache(data, "stream", str(activity_id))
        return data
    return {}


def get_week_start(date: datetime) -> datetime:
    """Get the Monday of the week for a given date."""
    return date - pd.Timedelta(days=date.weekday())


def mps_to_pace_seconds_km(mps: float) -> float | None:
    """Convert meters per second to pace (seconds per kilometer)."""
    if mps <= 0:
        return None
    return 1000 / mps


def get_pace_bin(pace_seconds_km: float, min_pace: float) -> int:
    """Get the pace bin for a given pace in seconds/km."""
    bin_start = int(min_pace // 10) * 10
    bin_index = int((pace_seconds_km - bin_start) // 10)
    return bin_start + (bin_index * 10)


def get_hr_zone_number(hr: int, zones: list) -> int:
    """Get the zone number (1-5) for a given heart rate."""
    for zone_idx, zone in enumerate(zones):
        zone_min = zone.get("min", 0)
        zone_max = zone.get("max", 999)
        if zone_min <= hr < zone_max:
            return zone_idx + 1
    return 5


def calculate_metres_in_window(distance_data: list, time_data: list, current_idx: int, window_seconds: int = 20) -> float:
    """Calculate metres travelled in the last N seconds."""
    if current_idx < 1 or not distance_data or not time_data:
        return 0.0

    current_time = time_data[current_idx]
    current_distance = distance_data[current_idx]
    window_start_time = current_time - window_seconds

    start_idx = current_idx
    for i in range(current_idx - 1, -1, -1):
        if time_data[i] <= window_start_time:
            start_idx = i
            break
        start_idx = i

    start_distance = distance_data[start_idx]
    return current_distance - start_distance


def calculate_metres_in_range(distance_data: list, time_data: list, current_idx: int,
                               start_seconds_ago: int, end_seconds_ago: int) -> float:
    """Calculate metres travelled between two time offsets ago."""
    if current_idx < 1 or not distance_data or not time_data:
        return 0.0

    current_time = time_data[current_idx]
    range_start_time = current_time - start_seconds_ago
    range_end_time = current_time - end_seconds_ago

    start_idx = 0
    for i in range(current_idx - 1, -1, -1):
        if time_data[i] <= range_start_time:
            start_idx = i
            break

    end_idx = current_idx
    for i in range(current_idx - 1, -1, -1):
        if time_data[i] <= range_end_time:
            end_idx = i
            break
        end_idx = i

    if end_idx <= start_idx:
        return 0.0

    return distance_data[end_idx] - distance_data[start_idx]


def calculate_vertical_in_window(altitude_data: list, time_data: list, current_idx: int, window_seconds: int = 20) -> float:
    """Calculate vertical metres (elevation change) in the last N seconds."""
    if current_idx < 1 or not altitude_data or not time_data:
        return 0.0

    current_time = time_data[current_idx]
    current_altitude = altitude_data[current_idx]
    window_start_time = current_time - window_seconds

    start_idx = current_idx
    for i in range(current_idx - 1, -1, -1):
        if time_data[i] <= window_start_time:
            start_idx = i
            break
        start_idx = i

    start_altitude = altitude_data[start_idx]
    return current_altitude - start_altitude


def calculate_distance_at_pace(velocity_data: list, distance_data: list, time_data: list,
                                current_idx: int, pace_tolerance_sec_km: float = 5.0) -> float:
    """Calculate how far the runner has been at the current pace (within tolerance)."""
    if current_idx < 1 or not velocity_data or not distance_data:
        return 0.0

    current_velocity = velocity_data[current_idx]
    if current_velocity <= 0:
        return 0.0

    current_pace = 1000 / current_velocity

    start_idx = current_idx
    for i in range(current_idx - 1, -1, -1):
        vel = velocity_data[i]
        if vel <= 0:
            break
        pace = 1000 / vel
        if abs(pace - current_pace) > pace_tolerance_sec_km:
            break
        start_idx = i

    return distance_data[current_idx] - distance_data[start_idx]


def calculate_cumulative_elevation_gain(altitude_data: list, current_idx: int) -> float:
    """Calculate cumulative elevation gain from start to current position."""
    if current_idx < 1 or not altitude_data:
        return 0.0

    total_gain = 0.0
    for i in range(1, current_idx + 1):
        diff = altitude_data[i] - altitude_data[i - 1]
        if diff > 0:
            total_gain += diff

    return total_gain


def format_duration(seconds: int) -> str:
    """Format seconds into HH:MM:SS."""
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def meters_to_miles(meters: float) -> float:
    """Convert meters to miles."""
    return meters * 0.000621371


def meters_to_feet(meters: float) -> float:
    """Convert meters to feet."""
    return meters * 3.28084


# Page config
st.set_page_config(page_title="Export", page_icon="📊", layout="wide")

st.title("Export")

# Check if user is authenticated
if "access_token" not in st.session_state or not st.session_state.access_token:
    st.warning("Please connect to Strava on the main page first.")
    st.stop()

# Check for activities
if "filtered_activities" not in st.session_state or not st.session_state.filtered_activities:
    st.warning("Please load activities on the main page first.")
    st.stop()

# Get HR zones
if "custom_hr_zones" not in st.session_state:
    saved_zones = load_hr_zones()
    st.session_state.custom_hr_zones = saved_zones if saved_zones else get_default_hr_zones()

use_cache = st.sidebar.checkbox("Use cached data", value=True)

# Download All Activities as ZIP Section
st.subheader("Download All Activities")
st.markdown("Export all loaded activities with their stream data as a ZIP file containing CSVs.")

activities = st.session_state.filtered_activities
st.info(f"{len(activities)} activities loaded from main page")

if st.button("Generate Activities ZIP"):
    with st.spinner("Fetching stream data and generating ZIP... This may take a while."):
        zip_buffer = io.BytesIO()
        progress_bar = st.progress(0)

        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
            # Create summary CSV
            summary_data = []

            for idx, activity in enumerate(activities):
                progress_bar.progress((idx + 1) / len(activities))

                activity_id = activity["id"]
                activity_date = activity.get("_parsed_date") or datetime.fromisoformat(
                    activity["start_date_local"].replace("Z", "")
                )
                activity_name = activity.get("name", "Unnamed").replace("/", "-").replace("\\", "-")
                safe_name = f"{activity_date.strftime('%Y%m%d')}_{activity_id}_{activity_name[:30]}"

                # Add to summary
                summary_data.append({
                    "activity_id": activity_id,
                    "date": activity_date.strftime("%Y-%m-%d %H:%M"),
                    "name": activity.get("name", ""),
                    "type": activity.get("sport_type", activity.get("type", "")),
                    "distance_m": activity.get("distance", 0),
                    "moving_time_s": activity.get("moving_time", 0),
                    "elevation_gain_m": activity.get("total_elevation_gain", 0),
                    "avg_hr": activity.get("average_heartrate", ""),
                    "max_hr": activity.get("max_heartrate", ""),
                    "avg_speed_mps": activity.get("average_speed", ""),
                })

                # Fetch streams
                streams = get_activity_streams(
                    st.session_state.access_token,
                    activity_id,
                    "heartrate,time,velocity_smooth,distance,altitude,cadence,watts",
                    use_cache
                )

                if streams:
                    # Build stream dataframe
                    stream_data = {}
                    max_len = 0

                    for key in ["time", "heartrate", "velocity_smooth", "distance", "altitude", "cadence", "watts"]:
                        if key in streams and "data" in streams[key]:
                            data = streams[key]["data"]
                            stream_data[key] = data
                            max_len = max(max_len, len(data))

                    if stream_data:
                        # Pad shorter arrays with None
                        for key in stream_data:
                            if len(stream_data[key]) < max_len:
                                stream_data[key].extend([None] * (max_len - len(stream_data[key])))

                        stream_df = pd.DataFrame(stream_data)
                        csv_content = stream_df.to_csv(index=False)
                        zip_file.writestr(f"streams/{safe_name}.csv", csv_content)

            # Write summary CSV
            summary_df = pd.DataFrame(summary_data)
            zip_file.writestr("activities_summary.csv", summary_df.to_csv(index=False))

        progress_bar.empty()
        zip_buffer.seek(0)

        st.success(f"ZIP file generated with {len(activities)} activities!")

        st.download_button(
            label="Download ZIP",
            data=zip_buffer.getvalue(),
            file_name=f"strava_activities_{datetime.now().strftime('%Y%m%d')}.zip",
            mime="application/zip"
        )

st.divider()

# ML Dataset Builder Section
st.subheader("ML Dataset Builder")
st.markdown("Build a dataset for training an HR prediction model based on pace.")

# Filter to runs only
all_activities = st.session_state.filtered_activities
runs = [
    act for act in all_activities
    if act.get("sport_type", act.get("type", "")).lower() == "run"
    and act.get("has_heartrate", False)
]

if not runs:
    st.warning("No runs with HR data found in the filtered activities.")
else:
    # Group runs by 4-week periods
    periods_with_runs = {}
    for run in runs:
        week_start = get_week_start(run["_parsed_date"])
        all_week_starts = sorted(set(
            get_week_start(r["_parsed_date"]) for r in runs
        ))
        if all_week_starts:
            earliest_week = min(all_week_starts)
            weeks_since_start = (week_start - earliest_week).days // 7
            period_index = weeks_since_start // 4
            period_start = earliest_week + pd.Timedelta(weeks=period_index * 4)
            period_end = period_start + pd.Timedelta(weeks=4) - pd.Timedelta(days=1)
            period_key = f"{period_start.strftime('%Y-%m-%d')} to {period_end.strftime('%Y-%m-%d')}"

            if period_key not in periods_with_runs:
                periods_with_runs[period_key] = []
            periods_with_runs[period_key].append(run)

    # Period selector
    sorted_periods = sorted(periods_with_runs.keys(), reverse=True)
    selected_period = st.selectbox(
        "Select 4-week period",
        sorted_periods,
        format_func=lambda p: f"{p} ({len(periods_with_runs[p])} runs)"
    )

    if selected_period:
        period_runs = periods_with_runs[selected_period]
        st.markdown(f"**{len(period_runs)} runs in selected 4-week period:**")

        for run in period_runs:
            distance_km = run.get("distance", 0) / 1000
            run_date = run["_parsed_date"].strftime("%Y-%m-%d")
            st.caption(f"- {run_date}: {run.get('name', 'Unnamed')} ({distance_km:.1f} km)")

        if st.button("Build Dataset"):
            with st.spinner("Fetching stream data and building dataset..."):
                hr_zones = st.session_state.custom_hr_zones
                dataset_rows = []
                progress_bar = st.progress(0)

                # First pass: collect all paces to find minimum
                all_paces = []
                streams_cache = {}

                for idx, run in enumerate(period_runs):
                    progress_bar.progress((idx + 1) / (len(period_runs) * 2))
                    activity_id = run["id"]

                    streams = get_activity_streams(
                        st.session_state.access_token,
                        activity_id,
                        "heartrate,time,velocity_smooth,distance,altitude",
                        use_cache
                    )
                    streams_cache[activity_id] = streams

                    if streams and "velocity_smooth" in streams:
                        velocity_data = streams["velocity_smooth"].get("data", [])
                        for vel in velocity_data:
                            if vel > 0:
                                pace = mps_to_pace_seconds_km(vel)
                                if pace and pace < 1000:
                                    all_paces.append(pace)

                if not all_paces:
                    st.error("No valid pace data found in selected runs.")
                else:
                    min_pace = min(all_paces)

                    # Second pass: build dataset
                    for idx, run in enumerate(period_runs):
                        progress_bar.progress(0.5 + (idx + 1) / (len(period_runs) * 2))
                        activity_id = run["id"]
                        streams = streams_cache.get(activity_id, {})

                        if not streams:
                            continue

                        hr_data = streams.get("heartrate", {}).get("data", [])
                        time_data = streams.get("time", {}).get("data", [])
                        velocity_data = streams.get("velocity_smooth", {}).get("data", [])
                        distance_data = streams.get("distance", {}).get("data", [])
                        altitude_data = streams.get("altitude", {}).get("data", [])

                        if not (hr_data and time_data and velocity_data):
                            continue

                        min_len = min(len(hr_data), len(time_data), len(velocity_data))
                        has_distance = len(distance_data) >= min_len
                        has_altitude = len(altitude_data) >= min_len

                        for i in range(min_len):
                            hr = hr_data[i]
                            vel = velocity_data[i]

                            if vel <= 0:
                                continue

                            pace_sec_km = mps_to_pace_seconds_km(vel)
                            if pace_sec_km is None or pace_sec_km > 1000:
                                continue

                            hr_zone = get_hr_zone_number(hr, hr_zones)
                            pace_bin = get_pace_bin(pace_sec_km, min_pace)

                            metres_last_30s = 0.0
                            metres_30_to_60s = 0.0
                            if has_distance:
                                metres_last_30s = calculate_metres_in_window(
                                    distance_data, time_data, i, window_seconds=30
                                )
                                metres_30_to_60s = calculate_metres_in_range(
                                    distance_data, time_data, i,
                                    start_seconds_ago=60, end_seconds_ago=30
                                )

                            acceleration = metres_last_30s - metres_30_to_60s

                            vert_metres_last_30s = 0.0
                            if has_altitude:
                                vert_metres_last_30s = calculate_vertical_in_window(
                                    altitude_data, time_data, i, window_seconds=30
                                )

                            dataset_rows.append({
                                "hr_zone": hr_zone,
                                "pace_bin_sec_km": pace_bin,
                                "metres_last_30s": round(metres_last_30s, 1),
                                "metres_30_to_60s": round(metres_30_to_60s, 1),
                                "acceleration": round(acceleration, 1),
                                "vert_metres_last_30s": round(vert_metres_last_30s, 1),
                                "minutes_elapsed": round(time_data[i] / 60, 2),
                                "raw_hr": hr,
                                "raw_pace_sec_km": round(pace_sec_km, 1),
                                "activity_id": activity_id,
                                "time_seconds": time_data[i]
                            })

                    progress_bar.empty()

                    if dataset_rows:
                        dataset_df = pd.DataFrame(dataset_rows)
                        st.session_state.ml_dataset = dataset_df
                        st.success(f"Dataset built with {len(dataset_df)} data points!")

                        # Display summary
                        st.markdown("### Dataset Summary")
                        col1, col2, col3 = st.columns(3)

                        with col1:
                            st.markdown("**HR Zone Distribution:**")
                            zone_counts = dataset_df["hr_zone"].value_counts().sort_index()
                            for zone, count in zone_counts.items():
                                pct = count / len(dataset_df) * 100
                                st.caption(f"Zone {zone}: {count} ({pct:.1f}%)")

                        with col2:
                            st.markdown("**Pace Bin Distribution:**")
                            pace_counts = dataset_df["pace_bin_sec_km"].value_counts().sort_index()
                            for pace_bin, count in list(pace_counts.items())[:10]:
                                pace_min = pace_bin // 60
                                pace_sec = pace_bin % 60
                                st.caption(f"{pace_min}:{pace_sec:02d}-{pace_min}:{pace_sec+9:02d}/km: {count}")
                            if len(pace_counts) > 10:
                                st.caption(f"... and {len(pace_counts) - 10} more bins")

                        with col3:
                            st.markdown("**Additional Features:**")
                            st.caption(f"Metres/30s: {dataset_df['metres_last_30s'].min():.0f} - {dataset_df['metres_last_30s'].max():.0f}")
                            st.caption(f"Acceleration: {dataset_df['acceleration'].min():.1f} to {dataset_df['acceleration'].max():.1f}")
                            st.caption(f"Vert/30s: {dataset_df['vert_metres_last_30s'].min():.1f} to {dataset_df['vert_metres_last_30s'].max():.1f}")
                            st.caption(f"Duration: {dataset_df['minutes_elapsed'].min():.1f} - {dataset_df['minutes_elapsed'].max():.1f} mins")

                        # Show sample data
                        st.markdown("### Sample Data (first 20 rows)")
                        st.dataframe(dataset_df.head(20), use_container_width=True)

                        # Download button
                        period_filename = selected_period.replace(" to ", "_to_").replace(" ", "_")
                        csv = dataset_df.to_csv(index=False)
                        st.download_button(
                            label="Download Dataset (CSV)",
                            data=csv,
                            file_name=f"hr_pace_dataset_{period_filename}.csv",
                            mime="text/csv"
                        )
                    else:
                        st.error("No valid data points could be extracted.")

        # Show existing dataset if available
        if "ml_dataset" in st.session_state and st.session_state.ml_dataset is not None:
            if not st.session_state.ml_dataset.empty:
                dataset_df = st.session_state.ml_dataset
                st.markdown("---")
                st.markdown("### Current Dataset")
                st.caption(f"{len(dataset_df)} data points")

                csv = dataset_df.to_csv(index=False)
                st.download_button(
                    label="Download Current Dataset (CSV)",
                    data=csv,
                    file_name="hr_pace_dataset.csv",
                    mime="text/csv",
                    key="download_existing"
                )

st.divider()

# 5K Time Predictor Dataset Builder Section
st.subheader("5K Time Predictor Dataset")
st.markdown("Build a dataset to predict elapsed time from HR zone, distance at pace, and elevation.")

runs_5k = [
    act for act in all_activities
    if act.get("sport_type", act.get("type", "")).lower() == "run"
    and act.get("has_heartrate", False)
]

if not runs_5k:
    st.warning("No runs with HR data found in the filtered activities.")
else:
    # Group runs by 4-week periods
    periods_5k = {}
    for run in runs_5k:
        week_start = get_week_start(run["_parsed_date"])
        all_week_starts = sorted(set(
            get_week_start(r["_parsed_date"]) for r in runs_5k
        ))
        if all_week_starts:
            earliest_week = min(all_week_starts)
            weeks_since_start = (week_start - earliest_week).days // 7
            period_index = weeks_since_start // 4
            period_start = earliest_week + pd.Timedelta(weeks=period_index * 4)
            period_end = period_start + pd.Timedelta(weeks=4) - pd.Timedelta(days=1)
            period_key = f"{period_start.strftime('%Y-%m-%d')} to {period_end.strftime('%Y-%m-%d')}"

            if period_key not in periods_5k:
                periods_5k[period_key] = []
            periods_5k[period_key].append(run)

    # Period selector
    sorted_periods_5k = sorted(periods_5k.keys(), reverse=True)
    selected_period_5k = st.selectbox(
        "Select 4-week period for 5K predictor",
        sorted_periods_5k,
        format_func=lambda p: f"{p} ({len(periods_5k[p])} runs)",
        key="period_5k"
    )

    if selected_period_5k:
        period_runs_5k = periods_5k[selected_period_5k]
        st.markdown(f"**{len(period_runs_5k)} runs in selected period**")

        pace_tolerance = st.slider("Pace tolerance (sec/km)", 3, 15, 5,
                                  help="How much pace can vary and still count as 'same pace'")

        if st.button("Build 5K Predictor Dataset"):
            with st.spinner("Fetching stream data and building dataset..."):
                hr_zones = st.session_state.custom_hr_zones
                dataset_rows_5k = []
                progress_bar = st.progress(0)

                for idx, run in enumerate(period_runs_5k):
                    progress_bar.progress((idx + 1) / len(period_runs_5k))
                    activity_id = run["id"]

                    streams = get_activity_streams(
                        st.session_state.access_token,
                        activity_id,
                        "heartrate,time,velocity_smooth,distance,altitude",
                        use_cache
                    )

                    if not streams:
                        continue

                    hr_data = streams.get("heartrate", {}).get("data", [])
                    time_data = streams.get("time", {}).get("data", [])
                    velocity_data = streams.get("velocity_smooth", {}).get("data", [])
                    distance_data = streams.get("distance", {}).get("data", [])
                    altitude_data = streams.get("altitude", {}).get("data", [])

                    if not (hr_data and time_data and velocity_data and distance_data):
                        continue

                    min_len = min(len(hr_data), len(time_data), len(velocity_data), len(distance_data))
                    has_altitude = len(altitude_data) >= min_len

                    # Sample every 10 seconds to reduce dataset size
                    for i in range(0, min_len, 10):
                        hr = hr_data[i]
                        vel = velocity_data[i]
                        elapsed_time = time_data[i]
                        distance_elapsed = distance_data[i]

                        if vel <= 0 or distance_elapsed < 100:
                            continue

                        hr_zone = get_hr_zone_number(hr, hr_zones)

                        dist_at_pace = calculate_distance_at_pace(
                            velocity_data, distance_data, time_data, i, pace_tolerance
                        )

                        elev_gain = 0.0
                        if has_altitude:
                            elev_gain = calculate_cumulative_elevation_gain(altitude_data, i)

                        dataset_rows_5k.append({
                            "elapsed_time_sec": elapsed_time,
                            "hr_zone": hr_zone,
                            "distance_at_pace_m": round(dist_at_pace, 1),
                            "elevation_gain_m": round(elev_gain, 1),
                            "distance_elapsed_m": round(distance_elapsed, 1),
                            "raw_hr": hr,
                            "activity_id": activity_id
                        })

                progress_bar.empty()

                if dataset_rows_5k:
                    dataset_5k_df = pd.DataFrame(dataset_rows_5k)
                    st.session_state.dataset_5k = dataset_5k_df
                    st.success(f"Dataset built with {len(dataset_5k_df)} data points!")

                    # Display summary
                    st.markdown("### Dataset Summary")
                    col1, col2, col3 = st.columns(3)

                    with col1:
                        st.markdown("**HR Zone Distribution:**")
                        zone_counts = dataset_5k_df["hr_zone"].value_counts().sort_index()
                        for zone, count in zone_counts.items():
                            pct = count / len(dataset_5k_df) * 100
                            st.caption(f"Zone {zone}: {count} ({pct:.1f}%)")

                    with col2:
                        st.markdown("**Distance Stats:**")
                        st.caption(f"Elapsed: {dataset_5k_df['distance_elapsed_m'].min():.0f} - {dataset_5k_df['distance_elapsed_m'].max():.0f}m")
                        st.caption(f"At pace: {dataset_5k_df['distance_at_pace_m'].min():.0f} - {dataset_5k_df['distance_at_pace_m'].max():.0f}m")
                        st.caption(f"Elev gain: {dataset_5k_df['elevation_gain_m'].min():.0f} - {dataset_5k_df['elevation_gain_m'].max():.0f}m")

                    with col3:
                        st.markdown("**Time Stats:**")
                        st.caption(f"Min: {format_duration(int(dataset_5k_df['elapsed_time_sec'].min()))}")
                        st.caption(f"Max: {format_duration(int(dataset_5k_df['elapsed_time_sec'].max()))}")
                        st.caption(f"Mean: {format_duration(int(dataset_5k_df['elapsed_time_sec'].mean()))}")

                    # Show sample data
                    st.markdown("### Sample Data (first 20 rows)")
                    st.dataframe(dataset_5k_df.head(20), use_container_width=True)

                    # Download button
                    period_filename = selected_period_5k.replace(" to ", "_to_").replace(" ", "_")
                    csv = dataset_5k_df.to_csv(index=False)
                    st.download_button(
                        label="Download 5K Dataset (CSV)",
                        data=csv,
                        file_name=f"5k_predictor_dataset_{period_filename}.csv",
                        mime="text/csv",
                        key="download_5k"
                    )
                else:
                    st.error("No valid data points could be extracted.")
