import streamlit as st
import requests
import pandas as pd
import numpy as np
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
        try:
            file.unlink()
        except IOError:
            pass

# Page config
st.set_page_config(page_title="Strava Data Viewer", page_icon="🏃", layout="wide")

st.title("Strava Data Viewer")

# Initialize session state
if "access_token" not in st.session_state:
    st.session_state.access_token = None
if "athlete" not in st.session_state:
    st.session_state.athlete = None

# Sidebar for credentials
st.sidebar.header("Strava API Credentials")
client_id = st.sidebar.text_input("Client ID", type="default")
client_secret = st.sidebar.text_input("Client Secret", type="password")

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
    cache_key = f"activities_{per_page}"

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


def get_athlete_zones(access_token: str) -> dict:
    """Get athlete's HR and power zones."""
    response = requests.get(
        "https://www.strava.com/api/v3/athlete/zones",
        headers={"Authorization": f"Bearer {access_token}"}
    )
    return response.json()


def get_activity_streams(access_token: str, activity_id: int, keys: str = "heartrate,time,velocity_smooth", use_cache: bool = True) -> dict:
    """Get detailed streams for an activity with optional caching."""
    if use_cache:
        cached = load_from_cache("stream", str(activity_id))
        if cached:
            # Check if cached data has all requested keys (for backwards compatibility)
            requested_keys = set(keys.split(","))
            cached_keys = set(cached.keys())
            if not requested_keys.issubset(cached_keys):
                # Need to re-fetch with new keys
                pass
            else:
                return cached

    response = requests.get(
        f"https://www.strava.com/api/v3/activities/{activity_id}/streams",
        headers={"Authorization": f"Bearer {access_token}"},
        params={"keys": keys, "key_by_type": "true"}
    )
    if response.status_code == 200:
        data = response.json()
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


def calculate_pace_in_zones(hr_data: list, time_data: list, velocity_data: list, zones: list) -> dict:
    """
    Calculate pace statistics for each HR zone.

    Args:
        hr_data: List of heart rate values
        time_data: List of time values (seconds from start)
        velocity_data: List of velocity values (m/s)
        zones: List of zone dicts with 'min' and 'max' keys

    Returns:
        Dict with zone index as key and list of pace values (min/km) as value
    """
    zone_paces = {i: [] for i in range(len(zones))}

    if not hr_data or not time_data or not velocity_data:
        return zone_paces
    if len(hr_data) != len(time_data) or len(hr_data) != len(velocity_data):
        return zone_paces

    for i in range(len(hr_data)):
        hr = hr_data[i]
        velocity = velocity_data[i]

        # Skip zero or very low velocity (standing still)
        if velocity < 0.5:
            continue

        # Convert velocity (m/s) to pace (min/km)
        pace_min_per_km = (1000 / velocity) / 60

        # Skip unrealistic paces (faster than 2:00/km or slower than 15:00/km)
        if pace_min_per_km < 2.0 or pace_min_per_km > 15.0:
            continue

        # Find which zone this HR falls into
        for zone_idx, zone in enumerate(zones):
            zone_min = zone.get("min", 0)
            zone_max = zone.get("max", 999)
            if zone_min <= hr < zone_max:
                zone_paces[zone_idx].append(pace_min_per_km)
                break

    return zone_paces


def aggregate_weekly_pace_data(activities_pace_data: list) -> pd.DataFrame:
    """
    Aggregate pace data by week, calculating mean and std for each zone.

    Args:
        activities_pace_data: List of dicts with 'date' and 'zone_paces' keys

    Returns:
        DataFrame with weekly aggregated pace statistics per zone
    """
    if not activities_pace_data:
        return pd.DataFrame()

    # Group by week
    weekly_data = {}
    for activity in activities_pace_data:
        week_start = get_week_start(activity["date"]).strftime("%Y-%m-%d")
        if week_start not in weekly_data:
            weekly_data[week_start] = {i: [] for i in range(5)}

        for zone_idx, paces in activity["zone_paces"].items():
            if isinstance(zone_idx, str):
                zone_idx = int(zone_idx)
            weekly_data[week_start][zone_idx].extend(paces)

    # Calculate statistics per week per zone
    result_data = []
    for week, zone_paces in weekly_data.items():
        row = {"Week": week}
        for zone_idx in range(5):
            paces = zone_paces.get(zone_idx, [])
            if paces:
                row[f"Zone {zone_idx + 1} Mean"] = np.mean(paces)
                row[f"Zone {zone_idx + 1} Std"] = np.std(paces)
                row[f"Zone {zone_idx + 1} Min"] = np.min(paces)
                row[f"Zone {zone_idx + 1} Max"] = np.max(paces)
                row[f"Zone {zone_idx + 1} Count"] = len(paces)
            else:
                row[f"Zone {zone_idx + 1} Mean"] = None
                row[f"Zone {zone_idx + 1} Std"] = None
                row[f"Zone {zone_idx + 1} Min"] = None
                row[f"Zone {zone_idx + 1} Max"] = None
                row[f"Zone {zone_idx + 1} Count"] = 0
        result_data.append(row)

    df = pd.DataFrame(result_data)
    df = df.sort_values("Week", ascending=True)
    return df


def format_pace(pace_min_per_km: float) -> str:
    """Format pace as M:SS/km."""
    if pace_min_per_km is None or pd.isna(pace_min_per_km):
        return "N/A"
    minutes = int(pace_min_per_km)
    seconds = int((pace_min_per_km - minutes) * 60)
    return f"{minutes}:{seconds:02d}"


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

    st.warning("Make sure your Strava app's **Authorization Callback Domain** is set to `localhost`")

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
    st.subheader("Recent Activities")

    num_activities = st.slider("Number of activities to load", 10, 100, 30)

    if st.button("Load Activities") or "activities" in st.session_state:
        with st.spinner("Loading activities..."):
            activities = get_activities(st.session_state.access_token, num_activities, use_cache)
            st.session_state.activities = activities

        if activities and isinstance(activities, list):
            # Create a dataframe for display
            activity_data = []
            for act in activities:
                activity_data.append({
                    "Date": datetime.fromisoformat(act["start_date_local"].replace("Z", "")).strftime("%Y-%m-%d %H:%M"),
                    "Name": act.get("name", ""),
                    "Type": act.get("sport_type", act.get("type", "")),
                    "Distance (mi)": round(meters_to_miles(act.get("distance", 0)), 2),
                    "Duration": format_duration(act.get("moving_time", 0)),
                    "Elevation (ft)": round(meters_to_feet(act.get("total_elevation_gain", 0)), 0),
                    "Avg HR": act.get("average_heartrate", "N/A"),
                })

            df = pd.DataFrame(activity_data)
            st.dataframe(df, use_container_width=True, hide_index=True)

            # Summary stats
            st.divider()
            st.subheader("Summary")
            col1, col2, col3, col4 = st.columns(4)

            total_distance = sum(meters_to_miles(a.get("distance", 0)) for a in activities)
            total_time = sum(a.get("moving_time", 0) for a in activities)
            total_elevation = sum(meters_to_feet(a.get("total_elevation_gain", 0)) for a in activities)

            col1.metric("Total Activities", len(activities))
            col2.metric("Total Distance", f"{total_distance:.1f} mi")
            col3.metric("Total Time", format_duration(total_time))
            col4.metric("Total Elevation", f"{total_elevation:,.0f} ft")
        else:
            st.error("Failed to load activities. The response may contain an error.")
            st.json(activities)

    # HR Zone Analysis Section
    st.divider()
    st.subheader("Weekly HR Zone Analysis")

    # Custom HR Zone Editor
    with st.expander("Configure HR Zones", expanded=False):
        st.markdown("Customize your heart rate zones below, or load from Strava.")

        # Initialize custom zones in session state if not present
        if "custom_hr_zones" not in st.session_state:
            st.session_state.custom_hr_zones = [
                {"min": 0, "max": 120},
                {"min": 120, "max": 140},
                {"min": 140, "max": 160},
                {"min": 160, "max": 180},
                {"min": 180, "max": 999},
            ]

        col_load, col_reset = st.columns(2)
        with col_load:
            if st.button("Load Zones from Strava"):
                zones_data = get_athlete_zones(st.session_state.access_token)
                if "heart_rate" in zones_data:
                    st.session_state.custom_hr_zones = zones_data["heart_rate"].get("zones", [])
                    st.success("Loaded zones from Strava!")
                    st.rerun()
                else:
                    st.error("Could not load zones from Strava.")

        with col_reset:
            if st.button("Reset to Defaults"):
                st.session_state.custom_hr_zones = [
                    {"min": 0, "max": 120},
                    {"min": 120, "max": 140},
                    {"min": 140, "max": 160},
                    {"min": 160, "max": 180},
                    {"min": 180, "max": 999},
                ]
                st.rerun()

        st.markdown("---")
        st.markdown("**Zone Boundaries (bpm)**")

        # Zone editors
        zones = st.session_state.custom_hr_zones
        new_zones = []

        for i in range(5):
            cols = st.columns([1, 2, 2])
            with cols[0]:
                st.markdown(f"**Zone {i+1}**")
            with cols[1]:
                min_val = st.number_input(
                    f"Min {i+1}",
                    min_value=0,
                    max_value=250,
                    value=zones[i].get("min", 0) if i < len(zones) else 0,
                    key=f"zone_{i}_min",
                    label_visibility="collapsed"
                )
            with cols[2]:
                max_val = st.number_input(
                    f"Max {i+1}",
                    min_value=0,
                    max_value=999,
                    value=zones[i].get("max", 999) if i < len(zones) else 999,
                    key=f"zone_{i}_max",
                    label_visibility="collapsed"
                )
            new_zones.append({"min": min_val, "max": max_val})

        # Update zones if changed
        if new_zones != st.session_state.custom_hr_zones:
            st.session_state.custom_hr_zones = new_zones
            # Clear cached zone data since zones changed
            if "activities_zone_data" in st.session_state:
                del st.session_state.activities_zone_data

    if "activities" not in st.session_state or not st.session_state.activities:
        st.info("Load activities above first to analyze HR zones.")
    else:
        if st.button("Analyze HR Zones"):
            with st.spinner("Fetching activity HR data... This may take a moment."):
                # Use custom HR zones
                hr_zones = st.session_state.custom_hr_zones

                # Fetch HR streams for each activity
                activities_zone_data = []
                activities_pace_data = []
                progress_bar = st.progress(0)
                activities = st.session_state.activities

                for idx, activity in enumerate(activities):
                    progress_bar.progress((idx + 1) / len(activities))

                    # Skip activities without HR data
                    if not activity.get("has_heartrate", False):
                        continue

                    activity_id = activity["id"]
                    streams = get_activity_streams(
                        st.session_state.access_token,
                        activity_id,
                        "heartrate,time,velocity_smooth",
                        use_cache
                    )

                    if streams and "heartrate" in streams and "time" in streams:
                        hr_data = streams["heartrate"].get("data", [])
                        time_data = streams["time"].get("data", [])
                        velocity_data = streams.get("velocity_smooth", {}).get("data", [])

                        zone_times = calculate_time_in_zones(hr_data, time_data, hr_zones)

                        activity_date = datetime.fromisoformat(
                            activity["start_date_local"].replace("Z", "")
                        )

                        activities_zone_data.append({
                            "date": activity_date,
                            "zone_times": zone_times,
                            "name": activity.get("name", "")
                        })

                        # Calculate pace data if velocity is available
                        if velocity_data:
                            zone_paces = calculate_pace_in_zones(hr_data, time_data, velocity_data, hr_zones)
                            activities_pace_data.append({
                                "date": activity_date,
                                "zone_paces": zone_paces,
                                "name": activity.get("name", "")
                            })

                progress_bar.empty()

                if activities_zone_data:
                    st.session_state.activities_zone_data = activities_zone_data
                    st.session_state.activities_pace_data = activities_pace_data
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

        # Pace by HR Zone Analysis
        if "activities_pace_data" in st.session_state and st.session_state.activities_pace_data:
            st.divider()
            st.subheader("Pace by HR Zone (Weekly)")

            weekly_pace_df = aggregate_weekly_pace_data(st.session_state.activities_pace_data)

            if not weekly_pace_df.empty:
                # Create plotly figure with mean ± std for each zone
                fig = go.Figure()

                zone_colors_hex = ["#2ecc71", "#3498db", "#f1c40f", "#e67e22", "#e74c3c"]
                zone_colors_rgba = [
                    "rgba(46, 204, 113, 0.2)",
                    "rgba(52, 152, 219, 0.2)",
                    "rgba(241, 196, 15, 0.2)",
                    "rgba(230, 126, 34, 0.2)",
                    "rgba(231, 76, 60, 0.2)"
                ]
                zone_names = ["Zone 1", "Zone 2", "Zone 3", "Zone 4", "Zone 5"]

                for zone_idx in range(5):
                    zone_name = zone_names[zone_idx]
                    mean_col = f"Zone {zone_idx + 1} Mean"
                    std_col = f"Zone {zone_idx + 1} Std"

                    if mean_col not in weekly_pace_df.columns:
                        continue

                    # Filter out weeks with no data for this zone
                    zone_data = weekly_pace_df[weekly_pace_df[mean_col].notna()].copy()

                    if zone_data.empty:
                        continue

                    weeks = zone_data["Week"].tolist()
                    means = zone_data[mean_col].tolist()
                    stds = zone_data[std_col].fillna(0).tolist()

                    # Calculate upper and lower bounds (mean ± std)
                    upper = [m + s for m, s in zip(means, stds)]
                    lower = [m - s for m, s in zip(means, stds)]

                    # Add shaded region for std
                    fig.add_trace(go.Scatter(
                        x=weeks + weeks[::-1],
                        y=upper + lower[::-1],
                        fill='toself',
                        fillcolor=zone_colors_rgba[zone_idx],
                        line=dict(color='rgba(255,255,255,0)'),
                        showlegend=False,
                        name=f'{zone_name} range',
                        hoverinfo='skip'
                    ))

                    # Add mean line
                    fig.add_trace(go.Scatter(
                        x=weeks,
                        y=means,
                        mode='lines+markers',
                        name=zone_name,
                        line=dict(color=zone_colors_hex[zone_idx], width=2),
                        marker=dict(size=8),
                        hovertemplate=f'{zone_name}<br>Week: %{{x}}<br>Pace: %{{y:.2f}} min/km<extra></extra>'
                    ))

                # Invert y-axis (lower pace = faster)
                fig.update_layout(
                    title="Average Pace per HR Zone (with ±1 std range)",
                    xaxis_title="Week",
                    yaxis_title="Pace (min/km)",
                    yaxis=dict(autorange="reversed"),
                    hovermode="x unified",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                )

                st.plotly_chart(fig, use_container_width=True)

                # Summary table with formatted paces
                st.markdown("### Weekly Pace Summary by Zone")
                summary_data = []
                for _, row in weekly_pace_df.iterrows():
                    summary_row = {"Week": row["Week"]}
                    for zone_idx in range(5):
                        mean_val = row.get(f"Zone {zone_idx + 1} Mean")
                        std_val = row.get(f"Zone {zone_idx + 1} Std")
                        if pd.notna(mean_val):
                            pace_str = format_pace(mean_val)
                            if pd.notna(std_val) and std_val > 0:
                                std_seconds = int(std_val * 60)
                                pace_str += f" ±{std_seconds}s"
                            summary_row[f"Zone {zone_idx + 1}"] = pace_str
                        else:
                            summary_row[f"Zone {zone_idx + 1}"] = "—"
                    summary_data.append(summary_row)

                summary_df = pd.DataFrame(summary_data)
                summary_df = summary_df.sort_values("Week", ascending=False)
                st.dataframe(summary_df, use_container_width=True, hide_index=True)
            else:
                st.info("No pace data available. Make sure activities have GPS data.")

    # Logout button
    st.sidebar.divider()
    if st.sidebar.button("Disconnect from Strava"):
        st.session_state.access_token = None
        st.session_state.athlete = None
        if "activities" in st.session_state:
            del st.session_state.activities
        st.rerun()
