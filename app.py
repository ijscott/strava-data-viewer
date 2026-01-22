import streamlit as st
import requests
import pandas as pd
import json
import os
from datetime import datetime
from urllib.parse import urlencode
from pathlib import Path
import plotly.graph_objects as go

# Cache directory
CACHE_DIR = Path("cache")
CACHE_DIR.mkdir(exist_ok=True)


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
        pass  # Silently fail if can't write cache


def clear_cache():
    """Clear all cached data."""
    for file in CACHE_DIR.glob("*.json"):
        # Don't clear user settings like HR zones
        if file.name == "hr_zones.json":
            continue
        try:
            file.unlink()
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


def save_hr_zones(zones: list):
    """Save HR zones to local file."""
    zones_path = CACHE_DIR / "hr_zones.json"
    try:
        with open(zones_path, "w") as f:
            json.dump(zones, f)
    except IOError:
        pass


def get_default_hr_zones() -> list:
    """Get default HR zone configuration."""
    return [
        {"min": 0, "max": 120},
        {"min": 121, "max": 140},
        {"min": 141, "max": 160},
        {"min": 161, "max": 180},
        {"min": 181, "max": 999},
    ]



# Page config
st.set_page_config(page_title="Strava Data Viewer", page_icon="🏃", layout="wide")

st.title("Strava Data Viewer")

# Initialize session state
if "access_token" not in st.session_state:
    st.session_state.access_token = None
if "athlete" not in st.session_state:
    st.session_state.athlete = None

# Load credentials from environment variables first
env_client_id = os.environ.get("STRAVA_CLIENT_ID", "")
env_client_secret = os.environ.get("STRAVA_CLIENT_SECRET", "")

# If env vars are set, use them directly; otherwise show sidebar inputs
if env_client_id and env_client_secret:
    client_id = env_client_id
    client_secret = env_client_secret
else:
    st.sidebar.header("Strava API Credentials")
    client_id = st.sidebar.text_input("Client ID", type="default")
    client_secret = st.sidebar.text_input("Client Secret", type="password")
    if not client_id or not client_secret:
        st.sidebar.caption("Or set STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET environment variables")

# Cache settings
st.sidebar.divider()
st.sidebar.header("Cache Settings")
use_cache = st.sidebar.checkbox("Use cached data", value=True, help="Load data from cache to avoid API rate limits")

# Count cached files
cached_streams = len(list(CACHE_DIR.glob("stream_*.json")))
cached_activities = len(list(CACHE_DIR.glob("activities_*.json")))
st.sidebar.caption(f"Cached: {cached_activities} activity lists, {cached_streams} HR streams")

if st.sidebar.button("Clear Cache"):
    clear_cache()
    if "activities" in st.session_state:
        del st.session_state.activities
    if "activities_zone_data" in st.session_state:
        del st.session_state.activities_zone_data
    if "streams_prefetched" in st.session_state:
        del st.session_state.streams_prefetched
    if "peak_speeds_data" in st.session_state:
        del st.session_state.peak_speeds_data
    st.rerun()

# Get the current URL for the redirect
# When running locally, this will be http://localhost:8501
REDIRECT_URI = "http://localhost:8501"

def get_authorization_url(client_id: str) -> str:
    """Generate Strava OAuth authorization URL."""
    params = {
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "read,activity:read_all,profile:read_all"
    }
    return f"https://www.strava.com/oauth/authorize?{urlencode(params)}"


def exchange_code_for_token(client_id: str, client_secret: str, code: str) -> dict:
    """Exchange authorization code for access token."""
    response = requests.post(
        "https://www.strava.com/oauth/token",
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "grant_type": "authorization_code"
        }
    )
    return response.json()


def get_athlete(access_token: str) -> dict:
    """Get authenticated athlete info."""
    response = requests.get(
        "https://www.strava.com/api/v3/athlete",
        headers={"Authorization": f"Bearer {access_token}"}
    )
    return response.json()


def get_activities(access_token: str, per_page: int = 30, use_cache: bool = True) -> list:
    """Get athlete activities with optional caching."""
    if use_cache:
        cached = load_from_cache("activities", str(per_page))
        if cached:
            return cached

    response = requests.get(
        "https://www.strava.com/api/v3/athlete/activities",
        headers={"Authorization": f"Bearer {access_token}"},
        params={"per_page": per_page}
    )
    data = response.json()

    if isinstance(data, list):
        save_to_cache(data, "activities", str(per_page))

    return data


def get_all_activities(access_token: str, use_cache: bool = True, progress_callback=None) -> list:
    """Get all athlete activities with pagination."""
    if use_cache:
        cached = load_from_cache("activities", "all")
        if cached:
            return cached

    all_activities = []
    page = 1
    per_page = 100  # Max allowed by Strava API

    while True:
        response = requests.get(
            "https://www.strava.com/api/v3/athlete/activities",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"per_page": per_page, "page": page}
        )
        data = response.json()

        if not isinstance(data, list) or len(data) == 0:
            break

        all_activities.extend(data)

        if progress_callback:
            progress_callback(len(all_activities))

        if len(data) < per_page:
            break

        page += 1

    if all_activities:
        save_to_cache(all_activities, "activities", "all")

    return all_activities


def get_athlete_zones(access_token: str) -> dict:
    """Get athlete's HR and power zones."""
    response = requests.get(
        "https://www.strava.com/api/v3/athlete/zones",
        headers={"Authorization": f"Bearer {access_token}"}
    )
    return response.json()


def get_activity_streams(access_token: str, activity_id: int, keys: str = "heartrate,time", use_cache: bool = True) -> dict:
    """Get detailed streams for an activity with optional caching."""
    requested_keys = set(keys.split(","))

    if use_cache:
        cached = load_from_cache("stream", str(activity_id))
        if cached:
            # Check if cached data has all requested keys
            cached_keys = set(cached.keys())
            if requested_keys.issubset(cached_keys):
                return cached
            # Otherwise, refetch with all keys (merge requested + cached)
            all_keys = requested_keys.union(cached_keys)
            keys = ",".join(all_keys)

    response = requests.get(
        f"https://www.strava.com/api/v3/activities/{activity_id}/streams",
        headers={"Authorization": f"Bearer {access_token}"},
        params={"keys": keys, "key_by_type": "true"}
    )
    if response.status_code == 200:
        data = response.json()
        # Merge with existing cache if present
        if use_cache:
            cached = load_from_cache("stream", str(activity_id))
            if cached:
                cached.update(data)
                data = cached
        save_to_cache(data, "stream", str(activity_id))
        return data
    return {}


def calculate_time_in_zones(hr_data: list, time_data: list, zones: list) -> dict:
    """
    Calculate time spent in each HR zone.

    Args:
        hr_data: List of heart rate values
        time_data: List of time values (seconds from start)
        zones: List of zone dicts with 'min' and 'max' keys

    Returns:
        Dict with zone index as key and seconds in zone as value
    """
    zone_times = {i: 0 for i in range(len(zones))}

    if not hr_data or not time_data or len(hr_data) != len(time_data):
        return zone_times

    for i in range(1, len(hr_data)):
        hr = hr_data[i]
        duration = time_data[i] - time_data[i-1]

        # Find which zone this HR falls into
        for zone_idx, zone in enumerate(zones):
            zone_min = zone.get("min", 0)
            zone_max = zone.get("max", 999)
            if zone_min <= hr < zone_max:
                zone_times[zone_idx] += duration
                break

    return zone_times


def get_week_start(date: datetime) -> datetime:
    """Get the Monday of the week for a given date."""
    return date - pd.Timedelta(days=date.weekday())


def aggregate_weekly_zone_data(activities_zone_data: list) -> pd.DataFrame:
    """
    Aggregate zone time data by week.

    Args:
        activities_zone_data: List of dicts with 'date' and 'zone_times' keys

    Returns:
        DataFrame with weekly aggregated zone times
    """
    if not activities_zone_data:
        return pd.DataFrame()

    # Group by week
    weekly_data = {}
    for activity in activities_zone_data:
        week_start = get_week_start(activity["date"]).strftime("%Y-%m-%d")
        if week_start not in weekly_data:
            weekly_data[week_start] = {f"Zone {i+1}": 0 for i in range(5)}

        for zone_idx, seconds in activity["zone_times"].items():
            zone_name = f"Zone {zone_idx + 1}"
            if zone_name in weekly_data[week_start]:
                weekly_data[week_start][zone_name] += seconds

    # Convert to DataFrame
    df = pd.DataFrame.from_dict(weekly_data, orient="index")
    df.index.name = "Week Starting"
    df = df.sort_index(ascending=False)

    return df


def format_duration(seconds: int) -> str:
    """Format seconds into HH:MM:SS."""
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def calculate_max_speed_over_window(velocity_data: list, time_data: list, window_seconds: int = 20) -> float | None:
    """
    Calculate the maximum average speed over a rolling window.

    Args:
        velocity_data: List of velocity values (m/s)
        time_data: List of time values (seconds from start)
        window_seconds: Window size in seconds (default 20)

    Returns:
        Maximum average speed in m/s over the window, or None if insufficient data
    """
    if not velocity_data or not time_data or len(velocity_data) != len(time_data):
        return None

    if len(velocity_data) < 2:
        return None

    max_avg_speed = 0.0

    # Sliding window approach
    for i in range(len(time_data)):
        window_start_time = time_data[i]
        window_end_time = window_start_time + window_seconds

        # Find all points within the window
        window_velocities = []
        window_times = []
        for j in range(i, len(time_data)):
            if time_data[j] <= window_end_time:
                window_velocities.append(velocity_data[j])
                window_times.append(time_data[j])
            else:
                break

        # Need at least 2 points and window should cover close to the target duration
        if len(window_velocities) >= 2:
            actual_duration = window_times[-1] - window_times[0]
            if actual_duration >= window_seconds * 0.8:  # Allow 80% of window
                # Calculate time-weighted average speed
                total_distance = 0
                for k in range(1, len(window_velocities)):
                    dt = window_times[k] - window_times[k-1]
                    avg_vel = (window_velocities[k] + window_velocities[k-1]) / 2
                    total_distance += avg_vel * dt

                if actual_duration > 0:
                    avg_speed = total_distance / actual_duration
                    max_avg_speed = max(max_avg_speed, avg_speed)

    return max_avg_speed if max_avg_speed > 0 else None


def mps_to_pace_min_km(mps: float) -> float | None:
    """Convert meters per second to pace (minutes per kilometer)."""
    if mps <= 0:
        return None
    return (1000 / mps) / 60


def mps_to_pace_seconds_km(mps: float) -> float | None:
    """Convert meters per second to pace (seconds per kilometer)."""
    if mps <= 0:
        return None
    return 1000 / mps


def get_pace_bin(pace_seconds_km: float, min_pace: float) -> int:
    """
    Get the pace bin for a given pace in seconds/km.
    Bins are 10 seconds wide, starting from min_pace rounded down to nearest 10.

    Args:
        pace_seconds_km: Pace in seconds per km
        min_pace: Minimum pace seen in the dataset (will be rounded down to nearest 10)

    Returns:
        The lower bound of the bin in seconds/km
    """
    bin_start = int(min_pace // 10) * 10
    bin_index = int((pace_seconds_km - bin_start) // 10)
    return bin_start + (bin_index * 10)


def get_hr_zone_number(hr: int, zones: list) -> int:
    """
    Get the zone number (1-5) for a given heart rate.

    Args:
        hr: Heart rate value
        zones: List of zone dicts with 'min' and 'max' keys

    Returns:
        Zone number (1-5)
    """
    for zone_idx, zone in enumerate(zones):
        zone_min = zone.get("min", 0)
        zone_max = zone.get("max", 999)
        if zone_min <= hr < zone_max:
            return zone_idx + 1
    return 5  # Default to zone 5 if above all ranges


def get_4_week_period_start(date: datetime) -> datetime:
    """Get the start of a 4-week period for a given date."""
    week_start = get_week_start(date)
    # Group weeks into 4-week periods based on ISO week number
    week_num = date.isocalendar()[1]
    period_start_week = ((week_num - 1) // 4) * 4 + 1
    year = date.year
    # Find the Monday of the period start week
    jan_1 = datetime(year, 1, 1)
    days_to_first_monday = (7 - jan_1.weekday()) % 7
    first_monday = jan_1 + pd.Timedelta(days=days_to_first_monday if jan_1.weekday() != 0 else 0)
    period_start = first_monday + pd.Timedelta(weeks=period_start_week - 1)
    return period_start


def calculate_metres_in_window(distance_data: list, time_data: list, current_idx: int, window_seconds: int = 20) -> float:
    """
    Calculate metres travelled in the last N seconds.

    Args:
        distance_data: List of cumulative distance values (metres)
        time_data: List of time values (seconds from start)
        current_idx: Current index in the data
        window_seconds: Window size in seconds (default 20)

    Returns:
        Metres travelled in the window
    """
    if current_idx < 1 or not distance_data or not time_data:
        return 0.0

    current_time = time_data[current_idx]
    current_distance = distance_data[current_idx]
    window_start_time = current_time - window_seconds

    # Find the index closest to window_start_time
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
    """
    Calculate metres travelled between two time offsets ago.

    Args:
        distance_data: List of cumulative distance values (metres)
        time_data: List of time values (seconds from start)
        current_idx: Current index in the data
        start_seconds_ago: Start of window (e.g., 60 for "60 seconds ago")
        end_seconds_ago: End of window (e.g., 30 for "30 seconds ago")

    Returns:
        Metres travelled in the window (between start_seconds_ago and end_seconds_ago)
    """
    if current_idx < 1 or not distance_data or not time_data:
        return 0.0

    current_time = time_data[current_idx]
    range_start_time = current_time - start_seconds_ago
    range_end_time = current_time - end_seconds_ago

    # Find index closest to range_start_time
    start_idx = 0
    for i in range(current_idx - 1, -1, -1):
        if time_data[i] <= range_start_time:
            start_idx = i
            break

    # Find index closest to range_end_time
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
    """
    Calculate vertical metres (elevation change) in the last N seconds.
    Positive = climbing, negative = descending.

    Args:
        altitude_data: List of altitude values (metres)
        time_data: List of time values (seconds from start)
        current_idx: Current index in the data
        window_seconds: Window size in seconds (default 20)

    Returns:
        Vertical metres in the window (can be negative)
    """
    if current_idx < 1 or not altitude_data or not time_data:
        return 0.0

    current_time = time_data[current_idx]
    current_altitude = altitude_data[current_idx]
    window_start_time = current_time - window_seconds

    # Find the index closest to window_start_time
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
    """
    Calculate how far the runner has been at the current pace (within tolerance).
    Looks backwards from current position until pace differs by more than tolerance.

    Args:
        velocity_data: List of velocity values (m/s)
        distance_data: List of cumulative distance values (metres)
        time_data: List of time values (seconds from start)
        current_idx: Current index in the data
        pace_tolerance_sec_km: How much pace can vary and still be "same pace" (default 5 sec/km)

    Returns:
        Distance in metres that runner has been at current pace
    """
    if current_idx < 1 or not velocity_data or not distance_data:
        return 0.0

    current_velocity = velocity_data[current_idx]
    if current_velocity <= 0:
        return 0.0

    # Convert current velocity to pace (sec/km)
    current_pace = 1000 / current_velocity

    # Look backwards to find where pace changed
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
    """
    Calculate cumulative elevation gain from start to current position.
    Only counts positive elevation changes (climbing).

    Args:
        altitude_data: List of altitude values (metres)
        current_idx: Current index in the data

    Returns:
        Total elevation gain in metres
    """
    if current_idx < 1 or not altitude_data:
        return 0.0

    total_gain = 0.0
    for i in range(1, current_idx + 1):
        diff = altitude_data[i] - altitude_data[i - 1]
        if diff > 0:
            total_gain += diff

    return total_gain


def format_pace_min_km(pace: float) -> str:
    """Format pace as M:SS/km."""
    if pace is None:
        return "N/A"
    minutes = int(pace)
    seconds = int((pace - minutes) * 60)
    return f"{minutes}:{seconds:02d}"


def meters_to_miles(meters: float) -> float:
    """Convert meters to miles."""
    return meters * 0.000621371


def meters_to_feet(meters: float) -> float:
    """Convert meters to feet."""
    return meters * 3.28084


# Check for authorization code in URL
query_params = st.query_params
code = query_params.get("code")

# Handle OAuth callback
if code and client_id and client_secret and not st.session_state.access_token:
    with st.spinner("Exchanging authorization code for token..."):
        token_response = exchange_code_for_token(client_id, client_secret, code)
        if "access_token" in token_response:
            st.session_state.access_token = token_response["access_token"]
            st.session_state.athlete = token_response.get("athlete")
            # Clear the code from URL
            st.query_params.clear()
            st.rerun()
        else:
            st.error(f"Error getting token: {token_response.get('message', 'Unknown error')}")

# Main app logic
if not client_id or not client_secret:
    st.info("Please enter your Strava API credentials in the sidebar to get started.")
    st.markdown("""
    ### How to get your credentials:
    1. Go to [Strava API Settings](https://www.strava.com/settings/api)
    2. Create an application (or use existing one)
    3. Set the **Authorization Callback Domain** to `localhost`
    4. Copy your **Client ID** and **Client Secret**
    """)

elif not st.session_state.access_token:
    st.markdown("### Step 1: Authorize with Strava")
    st.markdown("Click the button below to authorize this app to access your Strava data.")

    auth_url = get_authorization_url(client_id)
    st.link_button("Connect with Strava", auth_url)

else:
    # We have a valid token - show data
    st.success("Connected to Strava!")

    # Fetch athlete info if not cached
    if not st.session_state.athlete:
        st.session_state.athlete = get_athlete(st.session_state.access_token)

    athlete = st.session_state.athlete

    # Display athlete info
    col1, col2 = st.columns([1, 3])
    with col1:
        if athlete.get("profile"):
            st.image(athlete["profile"], width=150)
    with col2:
        st.subheader(f"{athlete.get('firstname', '')} {athlete.get('lastname', '')}")
        st.write(f"📍 {athlete.get('city', 'Unknown')}, {athlete.get('state', '')}")

    st.divider()

    # Fetch and display activities
    st.subheader("Activities")

    load_all = st.checkbox("Load all activities", value=False, help="Fetch entire activity history (may take a while)")

    if not load_all:
        num_activities = st.slider("Number of activities to load", 10, 100, 30)
    else:
        num_activities = None

    load_clicked = st.button("Load Activities")
    if load_clicked:
        # Reset prefetch flag when reloading activities
        st.session_state.streams_prefetched = False
        if "peak_speeds_data" in st.session_state:
            del st.session_state.peak_speeds_data
        if "activities" in st.session_state:
            del st.session_state.activities

    if load_clicked or "activities" in st.session_state:
        if load_all:
            status_text = st.empty()
            def update_progress(count):
                status_text.text(f"Loaded {count} activities...")

            with st.spinner("Loading all activities..."):
                activities = get_all_activities(st.session_state.access_token, use_cache, update_progress)
                status_text.empty()
                st.session_state.activities = activities
        else:
            with st.spinner("Loading activities..."):
                activities = get_activities(st.session_state.access_token, num_activities, use_cache)
                st.session_state.activities = activities

        if activities and isinstance(activities, list):
            # Parse dates for all activities
            for act in activities:
                act["_parsed_date"] = datetime.fromisoformat(act["start_date_local"].replace("Z", ""))

            # Prefetch speed data for all activities (for peak speed analysis)
            if "streams_prefetched" not in st.session_state or not st.session_state.streams_prefetched:
                with st.spinner("Prefetching activity stream data..."):
                    progress_bar = st.progress(0)
                    for idx, act in enumerate(activities):
                        progress_bar.progress((idx + 1) / len(activities))
                        get_activity_streams(
                            st.session_state.access_token,
                            act["id"],
                            "velocity_smooth,time,heartrate",
                            use_cache
                        )
                    progress_bar.empty()
                    st.session_state.streams_prefetched = True

            # Get date range from activities
            all_dates = [act["_parsed_date"].date() for act in activities]
            min_date = min(all_dates)
            max_date = max(all_dates)

            # Get all activity types
            all_types = sorted(set(act.get("sport_type", act.get("type", "Unknown")) for act in activities))

            # Filters in columns
            col_date_start, col_date_end, col_type, col_unit, col_reset = st.columns([1, 1, 1, 0.5, 0.5])

            with col_date_start:
                start_date = st.date_input(
                    "From",
                    value=min_date,
                    key="date_start"
                )

            with col_date_end:
                end_date = st.date_input(
                    "To",
                    value=max_date,
                    key="date_end"
                )

            with col_type:
                type_key = f"types_{len(activities)}"
                selected_types = st.multiselect(
                    "Activity type",
                    options=all_types,
                    default=all_types,
                    key=type_key
                )

            with col_unit:
                use_miles = st.toggle("Miles", value=True, key="unit_toggle")

            with col_reset:
                st.markdown("<br>", unsafe_allow_html=True)
                if st.button("Reset filters"):
                    st.rerun()

            # Filter activities by date range and type
            filtered_activities = [
                act for act in activities
                if start_date <= act["_parsed_date"].date() <= end_date
                and act.get("sport_type", act.get("type", "Unknown")) in selected_types
            ]

            # Store filtered activities for HR zone analysis
            st.session_state.filtered_activities = filtered_activities

            # Create a dataframe for display
            activity_data = []
            dist_label = "Distance (mi)" if use_miles else "Distance (km)"
            elev_label = "Elevation (ft)" if use_miles else "Elevation (m)"

            for act in filtered_activities:
                dist = meters_to_miles(act.get("distance", 0)) if use_miles else act.get("distance", 0) / 1000
                elev = meters_to_feet(act.get("total_elevation_gain", 0)) if use_miles else act.get("total_elevation_gain", 0)
                activity_data.append({
                    "Date": act["_parsed_date"].strftime("%Y-%m-%d %H:%M"),
                    "Name": act.get("name", ""),
                    "Type": act.get("sport_type", act.get("type", "")),
                    dist_label: round(dist, 2),
                    "Duration": format_duration(act.get("moving_time", 0)),
                    elev_label: round(elev, 0),
                    "Avg HR": act.get("average_heartrate", "N/A"),
                })

            df = pd.DataFrame(activity_data)
            st.dataframe(df, use_container_width=True, hide_index=True)

            # Summary stats
            st.divider()
            st.subheader("Summary")
            col1, col2, col3, col4 = st.columns(4)

            if use_miles:
                total_distance = sum(meters_to_miles(a.get("distance", 0)) for a in filtered_activities)
                total_elevation = sum(meters_to_feet(a.get("total_elevation_gain", 0)) for a in filtered_activities)
                dist_unit = "mi"
                elev_unit = "ft"
            else:
                total_distance = sum(a.get("distance", 0) / 1000 for a in filtered_activities)
                total_elevation = sum(a.get("total_elevation_gain", 0) for a in filtered_activities)
                dist_unit = "km"
                elev_unit = "m"

            total_time = sum(a.get("moving_time", 0) for a in filtered_activities)

            col1.metric("Total Activities", len(filtered_activities))
            col2.metric("Total Distance", f"{total_distance:.1f} {dist_unit}")
            col3.metric("Total Time", format_duration(total_time))
            col4.metric("Total Elevation", f"{total_elevation:,.0f} {elev_unit}")

            # Weekly Volume Chart
            st.divider()
            st.subheader("Weekly Volume")

            # Aggregate by week
            weekly_volume = {}
            for act in filtered_activities:
                week_start = get_week_start(act["_parsed_date"]).strftime("%Y-%m-%d")
                if week_start not in weekly_volume:
                    weekly_volume[week_start] = {"distance_m": 0, "time_hours": 0, "activities": 0}
                weekly_volume[week_start]["distance_m"] += act.get("distance", 0)
                weekly_volume[week_start]["time_hours"] += act.get("moving_time", 0) / 3600
                weekly_volume[week_start]["activities"] += 1

            if weekly_volume:
                volume_df = pd.DataFrame.from_dict(weekly_volume, orient="index")
                volume_df.index.name = "Week"
                volume_df = volume_df.sort_index(ascending=True)

                volume_metric = st.radio(
                    "Show",
                    ["Distance", "Time (hours)", "Activities"],
                    horizontal=True,
                    key="volume_metric"
                )

                # Prepare chart data based on selection
                if volume_metric == "Distance":
                    if use_miles:
                        chart_data = (volume_df[["distance_m"]] * 0.000621371).copy()
                        chart_label = "Distance (mi)"
                    else:
                        chart_data = (volume_df[["distance_m"]] / 1000).copy()
                        chart_label = "Distance (km)"
                    chart_data.columns = [chart_label]
                elif volume_metric == "Time (hours)":
                    chart_data = volume_df[["time_hours"]].copy()
                    chart_label = "Time (hours)"
                    chart_data.columns = [chart_label]
                else:
                    chart_data = volume_df[["activities"]].copy()
                    chart_label = "Activities"
                    chart_data.columns = [chart_label]

                fig = go.Figure()
                fig.add_trace(go.Scatter(
                    x=chart_data.index.tolist(),
                    y=chart_data[chart_label].tolist(),
                    mode='lines+markers',
                    name=chart_label,
                    line=dict(color='#1f77b4', width=2),
                    marker=dict(size=8),
                    fill='tozeroy',
                    fillcolor='rgba(31, 119, 180, 0.2)'
                ))

                fig.update_layout(
                    xaxis_title="Week",
                    yaxis_title=chart_label,
                    hovermode="x unified"
                )

                st.plotly_chart(fig, use_container_width=True)
        else:
            st.error("Failed to load activities. The response may contain an error.")
            st.json(activities)

    # HR Zone Analysis Section
    st.divider()
    st.subheader("Weekly HR Zone Analysis")

    # Custom HR Zone Editor
    with st.expander("Configure HR Zones", expanded=False):
        st.markdown("Customize your heart rate zones below. Adjust the upper limit of each zone - the next zone's lower limit will auto-adjust.")

        # Initialize custom zones in session state if not present
        if "custom_hr_zones" not in st.session_state:
            saved_zones = load_hr_zones()
            st.session_state.custom_hr_zones = saved_zones if saved_zones else get_default_hr_zones()

        col_load, col_reset = st.columns(2)
        with col_load:
            if st.button("Load Zones from Strava"):
                zones_data = get_athlete_zones(st.session_state.access_token)
                if "heart_rate" in zones_data:
                    strava_zones = zones_data["heart_rate"].get("zones", [])
                    # Ensure zones are contiguous (min of next = max of prev + 1)
                    for i in range(1, len(strava_zones)):
                        strava_zones[i]["min"] = strava_zones[i-1]["max"] + 1
                    st.session_state.custom_hr_zones = strava_zones
                    save_hr_zones(strava_zones)
                    st.success("Loaded zones from Strava!")
                    st.rerun()
                else:
                    st.error("Could not load zones from Strava.")

        with col_reset:
            if st.button("Reset to Defaults"):
                default_zones = get_default_hr_zones()
                st.session_state.custom_hr_zones = default_zones
                save_hr_zones(default_zones)
                st.rerun()

        st.markdown("---")

        # Zone editors - only edit the upper boundary, lower auto-adjusts
        zones = st.session_state.custom_hr_zones
        new_zones = []

        for i in range(5):
            # Min is fixed: Zone 1 starts at 0, others start at previous max + 1
            if i == 0:
                min_val = 0
            else:
                min_val = new_zones[i-1]["max"] + 1

            cols = st.columns([1, 1, 1, 2])
            with cols[0]:
                st.markdown(f"**Zone {i+1}**")
            with cols[1]:
                st.markdown(f"`{min_val}` bpm")
            with cols[2]:
                st.markdown("to")
            with cols[3]:
                if i == 4:
                    # Zone 5 max is always 999 (no upper limit)
                    max_val = 999
                    st.markdown("`∞`")
                else:
                    # Editable max for zones 1-4
                    current_max = zones[i].get("max", 120 + i * 20) if i < len(zones) else 120 + i * 20
                    max_val = st.number_input(
                        f"Max {i+1}",
                        min_value=min_val + 1,
                        max_value=250,
                        value=current_max,
                        key=f"zone_{i}_max",
                        label_visibility="collapsed"
                    )

            new_zones.append({"min": min_val, "max": max_val})

        # Update zones if changed
        if new_zones != st.session_state.custom_hr_zones:
            st.session_state.custom_hr_zones = new_zones
            save_hr_zones(new_zones)
            # Clear cached zone data since zones changed
            if "activities_zone_data" in st.session_state:
                del st.session_state.activities_zone_data

    if "filtered_activities" not in st.session_state or not st.session_state.filtered_activities:
        st.info("Load activities above first to analyze HR zones.")
    else:
        if st.button("Analyze HR Zones"):
            with st.spinner("Fetching activity HR data... This may take a moment."):
                # Use custom HR zones
                hr_zones = st.session_state.custom_hr_zones

                # Fetch HR streams for each activity (using filtered activities)
                activities_zone_data = []
                progress_bar = st.progress(0)
                activities = st.session_state.filtered_activities

                for idx, activity in enumerate(activities):
                    progress_bar.progress((idx + 1) / len(activities))

                    # Skip activities without HR data
                    if not activity.get("has_heartrate", False):
                        continue

                    activity_id = activity["id"]
                    streams = get_activity_streams(
                        st.session_state.access_token,
                        activity_id,
                        "heartrate,time",
                        use_cache
                    )

                    if streams and "heartrate" in streams and "time" in streams:
                        hr_data = streams["heartrate"].get("data", [])
                        time_data = streams["time"].get("data", [])

                        zone_times = calculate_time_in_zones(hr_data, time_data, hr_zones)

                        activity_date = datetime.fromisoformat(
                            activity["start_date_local"].replace("Z", "")
                        )

                        activities_zone_data.append({
                            "date": activity_date,
                            "zone_times": zone_times,
                            "name": activity.get("name", "")
                        })

                progress_bar.empty()

                if activities_zone_data:
                    st.session_state.activities_zone_data = activities_zone_data
                    st.success(f"Analyzed {len(activities_zone_data)} activities with HR data!")
                else:
                    st.warning("No activities found with HR data.")

        # Display weekly zone data if available
        if "activities_zone_data" in st.session_state and st.session_state.activities_zone_data:
            weekly_df = aggregate_weekly_zone_data(st.session_state.activities_zone_data)

            if not weekly_df.empty:
                # Convert seconds to minutes for display
                weekly_df_minutes = weekly_df / 60

                # Calculate percentage breakdown per week
                weekly_totals = weekly_df.sum(axis=1)
                weekly_df_pct = weekly_df.div(weekly_totals, axis=0) * 100

                # View toggle
                view_mode = st.radio(
                    "View mode",
                    ["Minutes", "Percentage"],
                    horizontal=True
                )

                if view_mode == "Minutes":
                    # Stacked bar chart (minutes)
                    st.markdown("### Time in Each Zone by Week (minutes)")
                    st.bar_chart(weekly_df_minutes)

                    # Table view with formatted times
                    st.markdown("### Weekly Breakdown (minutes)")
                    display_df = weekly_df_minutes.round(1)
                    display_df["Total"] = display_df.sum(axis=1).round(1)
                    st.dataframe(display_df, use_container_width=True)
                else:
                    # Stacked bar chart (percentage)
                    st.markdown("### Time in Each Zone by Week (%)")
                    st.bar_chart(weekly_df_pct)

                    # Table view with percentages
                    st.markdown("### Weekly Breakdown (%)")
                    display_df_pct = weekly_df_pct.round(1)
                    display_df_pct["Total mins"] = weekly_df_minutes.sum(axis=1).round(1)
                    st.dataframe(display_df_pct, use_container_width=True)

                # Zone distribution summary
                st.markdown("### Overall Zone Distribution")
                total_by_zone = weekly_df.sum()
                total_time = total_by_zone.sum()

                if total_time > 0:
                    cols = st.columns(5)
                    zone_colors = ["🟢", "🔵", "🟡", "🟠", "🔴"]
                    for i, (zone, seconds) in enumerate(total_by_zone.items()):
                        percentage = (seconds / total_time) * 100
                        hours = seconds / 3600
                        cols[i].metric(
                            f"{zone_colors[i]} {zone}",
                            f"{hours:.1f}h",
                            f"{percentage:.1f}%"
                        )

    # Peak Speed Analysis Section
    st.divider()
    st.subheader("Peak Speed Analysis")

    if "filtered_activities" not in st.session_state or not st.session_state.filtered_activities:
        st.info("Load activities above first to analyze peak speeds.")
    else:
        window_seconds = st.number_input("Speed window (seconds)", min_value=5, max_value=120, value=20, step=5)

        if st.button("Analyze Peak Speeds"):
            with st.spinner("Fetching activity speed data... This may take a moment."):
                peak_speeds_data = []
                progress_bar = st.progress(0)
                activities = st.session_state.filtered_activities

                for idx, activity in enumerate(activities):
                    progress_bar.progress((idx + 1) / len(activities))

                    activity_id = activity["id"]
                    streams = get_activity_streams(
                        st.session_state.access_token,
                        activity_id,
                        "velocity_smooth,time",
                        use_cache
                    )

                    if streams and "velocity_smooth" in streams and "time" in streams:
                        velocity_data = streams["velocity_smooth"].get("data", [])
                        time_data = streams["time"].get("data", [])

                        max_speed = calculate_max_speed_over_window(velocity_data, time_data, window_seconds)

                        if max_speed and max_speed > 0:
                            activity_date = activity.get("_parsed_date") or datetime.fromisoformat(
                                activity["start_date_local"].replace("Z", "")
                            )

                            peak_speeds_data.append({
                                "date": activity_date,
                                "max_speed_mps": max_speed,
                                "name": activity.get("name", ""),
                                "activity_id": activity_id
                            })

                progress_bar.empty()

                if peak_speeds_data:
                    st.session_state.peak_speeds_data = peak_speeds_data
                    st.session_state.peak_speed_window = window_seconds
                    st.success(f"Analyzed {len(peak_speeds_data)} activities with speed data!")
                else:
                    st.warning("No activities found with speed data.")

        # Display peak speeds by week if available
        if "peak_speeds_data" in st.session_state and st.session_state.peak_speeds_data:
            peak_data = st.session_state.peak_speeds_data
            window_used = st.session_state.get("peak_speed_window", 20)

            # Group by week, find fastest pace (lowest min/km) per week
            weekly_peaks = {}
            for entry in peak_data:
                week_start = get_week_start(entry["date"]).strftime("%Y-%m-%d")
                pace = mps_to_pace_min_km(entry["max_speed_mps"])

                if pace is None:
                    continue

                # Fastest = lowest pace value
                if week_start not in weekly_peaks or pace < weekly_peaks[week_start]["pace"]:
                    weekly_peaks[week_start] = {
                        "pace": pace,
                        "activity_name": entry["name"],
                        "date": entry["date"].strftime("%Y-%m-%d")
                    }

            # Convert to DataFrame
            weekly_peak_df = pd.DataFrame.from_dict(weekly_peaks, orient="index")
            weekly_peak_df.index.name = "Week Starting"
            weekly_peak_df = weekly_peak_df.sort_index(ascending=False)

            st.markdown(f"### Fastest {window_used}s Pace by Week")

            # Chart with Plotly for proper formatting
            chart_df = weekly_peak_df[["pace"]].sort_index(ascending=True)

            # Create formatted labels for hover and y-axis
            weeks = chart_df.index.tolist()
            paces = chart_df["pace"].tolist()
            pace_labels = [format_pace_min_km(p) for p in paces]

            fig = go.Figure()
            fig.add_trace(go.Scatter(
                x=weeks,
                y=paces,
                mode='lines+markers',
                name='Pace',
                line=dict(color='#1f77b4', width=2),
                marker=dict(size=8),
                customdata=pace_labels,
                hovertemplate='Week: %{x}<br>Pace: %{customdata}/km<extra></extra>'
            ))

            # Generate y-axis tick values and labels
            if paces:
                min_pace = min(paces)
                max_pace = max(paces)
                # Round to nearest 0.5 min for tick range
                tick_min = int(min_pace * 2) / 2
                tick_max = (int(max_pace * 2) + 1) / 2
                tick_vals = []
                tick_text = []
                p = tick_min
                while p <= tick_max + 0.25:
                    tick_vals.append(p)
                    tick_text.append(format_pace_min_km(p))
                    p += 0.5

            fig.update_layout(
                xaxis_title="Week",
                yaxis_title="Pace (min/km)",
                yaxis=dict(
                    tickvals=tick_vals,
                    ticktext=tick_text
                ),
                hovermode="x unified"
            )

            st.plotly_chart(fig, use_container_width=True)
            st.caption("Lower values = faster pace")

            # Table with formatted pace
            display_df = weekly_peak_df.copy()
            display_df["pace"] = display_df["pace"].apply(lambda p: format_pace_min_km(p) + "/km")
            display_df.columns = ["Pace", "Activity", "Date"]
            st.dataframe(display_df, use_container_width=True)

    # Logout button
    st.sidebar.divider()
    if st.sidebar.button("Disconnect from Strava"):
        st.session_state.access_token = None
        st.session_state.athlete = None
        if "activities" in st.session_state:
            del st.session_state.activities
        st.rerun()
