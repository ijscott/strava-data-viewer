import streamlit as st
import pandas as pd
import requests
import json
from datetime import datetime
from pathlib import Path
import plotly.graph_objects as go
from plotly.subplots import make_subplots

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


def get_activity_streams(access_token: str, activity_id: int, keys: str = "heartrate,time", use_cache: bool = True) -> dict:
    """Get detailed streams for an activity with optional caching."""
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


def get_activity_laps(access_token: str, activity_id: int, use_cache: bool = True) -> list:
    """Get laps for an activity."""
    if use_cache:
        cached = load_from_cache("laps", str(activity_id))
        if cached:
            return cached

    response = requests.get(
        f"https://www.strava.com/api/v3/activities/{activity_id}/laps",
        headers={"Authorization": f"Bearer {access_token}"}
    )
    if response.status_code == 200:
        data = response.json()
        save_to_cache(data, "laps", str(activity_id))
        return data
    return []


def format_duration(seconds: int) -> str:
    """Format seconds into HH:MM:SS or MM:SS."""
    if seconds is None:
        return "N/A"
    seconds = int(seconds)
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def mps_to_pace_min_km(mps: float) -> float | None:
    """Convert meters per second to pace (minutes per kilometer)."""
    if mps is None or mps <= 0:
        return None
    return (1000 / mps) / 60


def format_pace(pace_min_km: float) -> str:
    """Format pace as M:SS/km."""
    if pace_min_km is None:
        return "N/A"
    minutes = int(pace_min_km)
    seconds = int((pace_min_km - minutes) * 60)
    return f"{minutes}:{seconds:02d}"


def meters_to_km(meters: float) -> float:
    """Convert meters to kilometers."""
    return meters / 1000


def meters_to_miles(meters: float) -> float:
    """Convert meters to miles."""
    return meters * 0.000621371


def meters_to_feet(meters: float) -> float:
    """Convert meters to feet."""
    return meters * 3.28084


def smooth_data(data: list, window: int = 10) -> list:
    """Apply simple moving average smoothing."""
    if not data or len(data) < window:
        return data

    smoothed = []
    for i in range(len(data)):
        start = max(0, i - window // 2)
        end = min(len(data), i + window // 2 + 1)
        smoothed.append(sum(data[start:end]) / (end - start))
    return smoothed


def calculate_auto_laps(distance_data: list, time_data: list, hr_data: list | None,
                        velocity_data: list | None, altitude_data: list | None,
                        lap_distance: float = 1000) -> list:
    """Calculate automatic laps at fixed distance intervals."""
    if not distance_data or not time_data:
        return []

    laps = []
    lap_start_idx = 0
    lap_start_distance = 0
    lap_start_time = 0
    lap_number = 1

    for i in range(len(distance_data)):
        current_distance = distance_data[i]
        distance_in_lap = current_distance - lap_start_distance

        if distance_in_lap >= lap_distance:
            # Complete this lap
            lap_end_time = time_data[i]
            lap_elapsed = lap_end_time - lap_start_time

            # Calculate averages for this lap
            avg_hr = None
            if hr_data and len(hr_data) > i:
                lap_hr = hr_data[lap_start_idx:i+1]
                if lap_hr:
                    avg_hr = sum(lap_hr) / len(lap_hr)

            avg_speed = None
            if velocity_data and len(velocity_data) > i:
                lap_vel = velocity_data[lap_start_idx:i+1]
                if lap_vel:
                    avg_speed = sum(lap_vel) / len(lap_vel)

            elev_gain = 0
            if altitude_data and len(altitude_data) > i:
                for j in range(lap_start_idx + 1, i + 1):
                    diff = altitude_data[j] - altitude_data[j-1]
                    if diff > 0:
                        elev_gain += diff

            laps.append({
                "lap_number": lap_number,
                "distance": distance_in_lap,
                "elapsed_time": lap_elapsed,
                "avg_hr": avg_hr,
                "avg_speed": avg_speed,
                "elevation_gain": elev_gain,
                "start_distance": lap_start_distance,
                "end_distance": current_distance
            })

            # Start next lap
            lap_number += 1
            lap_start_idx = i
            lap_start_distance = current_distance
            lap_start_time = lap_end_time

    # Add final partial lap if significant (> 100m)
    if distance_data[-1] - lap_start_distance > 100:
        lap_elapsed = time_data[-1] - lap_start_time

        avg_hr = None
        if hr_data:
            lap_hr = hr_data[lap_start_idx:]
            if lap_hr:
                avg_hr = sum(lap_hr) / len(lap_hr)

        avg_speed = None
        if velocity_data:
            lap_vel = velocity_data[lap_start_idx:]
            if lap_vel:
                avg_speed = sum(lap_vel) / len(lap_vel)

        elev_gain = 0
        if altitude_data:
            for j in range(lap_start_idx + 1, len(altitude_data)):
                diff = altitude_data[j] - altitude_data[j-1]
                if diff > 0:
                    elev_gain += diff

        laps.append({
            "lap_number": lap_number,
            "distance": distance_data[-1] - lap_start_distance,
            "elapsed_time": lap_elapsed,
            "avg_hr": avg_hr,
            "avg_speed": avg_speed,
            "elevation_gain": elev_gain,
            "start_distance": lap_start_distance,
            "end_distance": distance_data[-1]
        })

    return laps


# Page config
st.set_page_config(page_title="Activity", page_icon="📈", layout="wide")

st.title("Activity")

# Check if user is authenticated
if "access_token" not in st.session_state or not st.session_state.access_token:
    st.warning("Please connect to Strava on the main page first.")
    st.stop()

# Check for activities
if "filtered_activities" not in st.session_state or not st.session_state.filtered_activities:
    st.warning("Please load activities on the main page first.")
    st.stop()

use_cache = st.sidebar.checkbox("Use cached data", value=True)

activities = st.session_state.filtered_activities

# Activity selector
activity_options = {
    f"{act['_parsed_date'].strftime('%Y-%m-%d')} - {act.get('name', 'Unnamed')} ({meters_to_km(act.get('distance', 0)):.1f} km)": act
    for act in activities
}

selected_activity_name = st.selectbox(
    "Select Activity",
    options=list(activity_options.keys()),
    index=0
)

selected_activity = activity_options[selected_activity_name]
activity_id = selected_activity["id"]

# Display basic activity info
st.subheader(selected_activity.get("name", "Unnamed Activity"))

col1, col2, col3, col4 = st.columns(4)
with col1:
    st.metric("Distance", f"{meters_to_km(selected_activity.get('distance', 0)):.2f} km")
with col2:
    st.metric("Duration", format_duration(selected_activity.get("moving_time", 0)))
with col3:
    st.metric("Elevation", f"{selected_activity.get('total_elevation_gain', 0):.0f} m")
with col4:
    avg_pace = mps_to_pace_min_km(selected_activity.get("average_speed", 0))
    st.metric("Avg Pace", f"{format_pace(avg_pace)}/km" if avg_pace else "N/A")

col5, col6, col7, col8 = st.columns(4)
with col5:
    st.metric("Avg HR", f"{selected_activity.get('average_heartrate', 'N/A')}")
with col6:
    st.metric("Max HR", f"{selected_activity.get('max_heartrate', 'N/A')}")
with col7:
    st.metric("Type", selected_activity.get("sport_type", selected_activity.get("type", "Unknown")))
with col8:
    st.metric("Date", selected_activity["_parsed_date"].strftime("%Y-%m-%d %H:%M"))

st.divider()

# Fetch stream data (including GPS coordinates for map)
with st.spinner("Loading activity streams..."):
    streams = get_activity_streams(
        st.session_state.access_token,
        activity_id,
        "heartrate,time,velocity_smooth,distance,altitude,cadence,latlng",
        use_cache
    )

if not streams:
    st.error("Could not load stream data for this activity.")
    st.stop()

# Extract stream data
time_data = streams.get("time", {}).get("data", [])
hr_data = streams.get("heartrate", {}).get("data", [])
velocity_data = streams.get("velocity_smooth", {}).get("data", [])
distance_data = streams.get("distance", {}).get("data", [])
altitude_data = streams.get("altitude", {}).get("data", [])
cadence_data = streams.get("cadence", {}).get("data", [])
latlng_data = streams.get("latlng", {}).get("data", [])

if not time_data:
    st.error("No time data available for this activity.")
    st.stop()

# Convert time to minutes for x-axis
time_minutes = [t / 60 for t in time_data]

# Route Map Section
if latlng_data:
    st.subheader("Route Map")

    # Extract lat/lng
    lats = [point[0] for point in latlng_data]
    lngs = [point[1] for point in latlng_data]

    # Calculate center point
    center_lat = sum(lats) / len(lats)
    center_lng = sum(lngs) / len(lngs)

    # Create color gradient based on metric
    map_color_option = st.radio(
        "Color route by",
        ["None", "Heart Rate", "Pace", "Elevation"],
        horizontal=True,
        key="map_color"
    )

    # Prepare color data
    if map_color_option == "Heart Rate" and hr_data and len(hr_data) >= len(latlng_data):
        color_data = hr_data[:len(latlng_data)]
        colorscale = "YlOrRd"
        colorbar_title = "HR (bpm)"
    elif map_color_option == "Pace" and velocity_data and len(velocity_data) >= len(latlng_data):
        # Convert to pace (min/km), cap at 15 min/km
        color_data = [min(mps_to_pace_min_km(v) or 15, 15) if v > 0 else 15 for v in velocity_data[:len(latlng_data)]]
        colorscale = "RdYlGn"  # Red=slow, Green=fast
        colorbar_title = "Pace (min/km)"
    elif map_color_option == "Elevation" and altitude_data and len(altitude_data) >= len(latlng_data):
        color_data = altitude_data[:len(latlng_data)]
        colorscale = "Viridis"
        colorbar_title = "Elevation (m)"
    else:
        color_data = None
        colorscale = None
        colorbar_title = None

    # Create map figure
    fig_map = go.Figure()

    if color_data:
        # Colored route using markers connected by lines
        fig_map.add_trace(go.Scattermapbox(
            lat=lats,
            lon=lngs,
            mode='markers+lines',
            marker=dict(
                size=6,
                color=color_data,
                colorscale=colorscale,
                showscale=True,
                colorbar=dict(title=colorbar_title)
            ),
            line=dict(width=2, color='rgba(100,100,100,0.5)'),
            hovertemplate=(
                'Lat: %{lat:.5f}<br>'
                'Lon: %{lon:.5f}<br>'
                f'{colorbar_title}: ' + '%{marker.color:.1f}<extra></extra>'
            ) if colorbar_title else 'Lat: %{lat:.5f}<br>Lon: %{lon:.5f}<extra></extra>'
        ))
    else:
        # Simple route line
        fig_map.add_trace(go.Scattermapbox(
            lat=lats,
            lon=lngs,
            mode='lines',
            line=dict(width=3, color='#1f77b4'),
            hovertemplate='Lat: %{lat:.5f}<br>Lon: %{lon:.5f}<extra></extra>'
        ))

    # Add start marker
    fig_map.add_trace(go.Scattermapbox(
        lat=[lats[0]],
        lon=[lngs[0]],
        mode='markers',
        marker=dict(size=12, color='green', symbol='circle'),
        name='Start',
        hovertemplate='Start<extra></extra>'
    ))

    # Add end marker
    fig_map.add_trace(go.Scattermapbox(
        lat=[lats[-1]],
        lon=[lngs[-1]],
        mode='markers',
        marker=dict(size=12, color='red', symbol='circle'),
        name='End',
        hovertemplate='End<extra></extra>'
    ))

    # Calculate zoom level based on route bounds
    lat_range = max(lats) - min(lats)
    lng_range = max(lngs) - min(lngs)
    max_range = max(lat_range, lng_range)

    if max_range < 0.01:
        zoom = 15
    elif max_range < 0.05:
        zoom = 13
    elif max_range < 0.1:
        zoom = 12
    elif max_range < 0.2:
        zoom = 11
    else:
        zoom = 10

    fig_map.update_layout(
        mapbox=dict(
            style="open-street-map",
            center=dict(lat=center_lat, lon=center_lng),
            zoom=zoom
        ),
        margin=dict(l=0, r=0, t=0, b=0),
        height=500,
        showlegend=False
    )

    st.plotly_chart(fig_map, use_container_width=True)

    st.divider()

# Charts section
st.subheader("Activity Charts")

# Smoothing control
smoothing_window = st.slider("Smoothing window (seconds)", 1, 60, 15,
                              help="Apply moving average smoothing to pace and HR data")

# Create tabs for different chart views
tab_combined, tab_individual = st.tabs(["Combined View", "Individual Charts"])

with tab_combined:
    # Create combined figure with subplots
    num_plots = sum([
        bool(hr_data),
        bool(velocity_data),
        bool(altitude_data)
    ])

    if num_plots > 0:
        fig = make_subplots(
            rows=num_plots, cols=1,
            shared_xaxes=True,
            vertical_spacing=0.05,
            subplot_titles=[
                title for title, data in [
                    ("Heart Rate (bpm)", hr_data),
                    ("Pace (min/km)", velocity_data),
                    ("Elevation (m)", altitude_data)
                ] if data
            ]
        )

        row = 1

        # Heart Rate
        if hr_data:
            smoothed_hr = smooth_data(hr_data, smoothing_window)
            fig.add_trace(
                go.Scatter(
                    x=time_minutes[:len(smoothed_hr)],
                    y=smoothed_hr,
                    mode='lines',
                    name='Heart Rate',
                    line=dict(color='red', width=1.5),
                    hovertemplate='Time: %{x:.1f} min<br>HR: %{y:.0f} bpm<extra></extra>'
                ),
                row=row, col=1
            )
            row += 1

        # Pace (converted from velocity)
        if velocity_data:
            # Convert velocity to pace, smooth, then limit extreme values
            pace_data = []
            for v in velocity_data:
                p = mps_to_pace_min_km(v)
                if p and p < 15:  # Cap at 15 min/km to avoid extreme values
                    pace_data.append(p)
                else:
                    pace_data.append(None)

            # Fill None values with interpolation
            for i in range(len(pace_data)):
                if pace_data[i] is None:
                    # Find nearest valid values
                    prev_val = next((pace_data[j] for j in range(i-1, -1, -1) if pace_data[j] is not None), 8)
                    pace_data[i] = prev_val

            smoothed_pace = smooth_data(pace_data, smoothing_window)

            # Create hover text with formatted pace
            hover_text = [f"Time: {t:.1f} min<br>Pace: {format_pace(p)}/km" for t, p in zip(time_minutes, smoothed_pace)]

            fig.add_trace(
                go.Scatter(
                    x=time_minutes[:len(smoothed_pace)],
                    y=smoothed_pace,
                    mode='lines',
                    name='Pace',
                    line=dict(color='blue', width=1.5),
                    hovertemplate='%{text}<extra></extra>',
                    text=hover_text
                ),
                row=row, col=1
            )
            # Invert y-axis for pace (lower is faster)
            fig.update_yaxes(autorange="reversed", row=row, col=1)
            row += 1

        # Elevation
        if altitude_data:
            fig.add_trace(
                go.Scatter(
                    x=time_minutes[:len(altitude_data)],
                    y=altitude_data,
                    mode='lines',
                    name='Elevation',
                    line=dict(color='green', width=1.5),
                    fill='tozeroy',
                    fillcolor='rgba(0, 128, 0, 0.2)',
                    hovertemplate='Time: %{x:.1f} min<br>Elevation: %{y:.0f} m<extra></extra>'
                ),
                row=row, col=1
            )

        fig.update_layout(
            height=200 * num_plots + 100,
            showlegend=False,
            hovermode='x unified'
        )
        fig.update_xaxes(title_text="Time (minutes)", row=num_plots, col=1)

        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No stream data available for charts.")

with tab_individual:
    # Individual charts with more detail

    # Heart Rate Chart
    if hr_data:
        st.markdown("### Heart Rate")
        smoothed_hr = smooth_data(hr_data, smoothing_window)

        fig_hr = go.Figure()
        fig_hr.add_trace(go.Scatter(
            x=time_minutes[:len(smoothed_hr)],
            y=smoothed_hr,
            mode='lines',
            name='HR',
            line=dict(color='red', width=2),
            fill='tozeroy',
            fillcolor='rgba(255, 0, 0, 0.1)'
        ))

        # Add average line
        avg_hr = sum(hr_data) / len(hr_data)
        fig_hr.add_hline(y=avg_hr, line_dash="dash", line_color="darkred",
                        annotation_text=f"Avg: {avg_hr:.0f}")

        fig_hr.update_layout(
            xaxis_title="Time (minutes)",
            yaxis_title="Heart Rate (bpm)",
            height=300,
            hovermode='x unified'
        )
        st.plotly_chart(fig_hr, use_container_width=True)

    # Pace Chart
    if velocity_data:
        st.markdown("### Pace")

        pace_data = []
        for v in velocity_data:
            p = mps_to_pace_min_km(v)
            if p and p < 15:
                pace_data.append(p)
            else:
                pace_data.append(None)

        for i in range(len(pace_data)):
            if pace_data[i] is None:
                prev_val = next((pace_data[j] for j in range(i-1, -1, -1) if pace_data[j] is not None), 8)
                pace_data[i] = prev_val

        smoothed_pace = smooth_data(pace_data, smoothing_window)

        fig_pace = go.Figure()
        fig_pace.add_trace(go.Scatter(
            x=time_minutes[:len(smoothed_pace)],
            y=smoothed_pace,
            mode='lines',
            name='Pace',
            line=dict(color='blue', width=2),
            fill='tozeroy',
            fillcolor='rgba(0, 0, 255, 0.1)'
        ))

        # Add average line
        valid_paces = [p for p in pace_data if p is not None]
        if valid_paces:
            avg_pace = sum(valid_paces) / len(valid_paces)
            fig_pace.add_hline(y=avg_pace, line_dash="dash", line_color="darkblue",
                              annotation_text=f"Avg: {format_pace(avg_pace)}/km")

        fig_pace.update_layout(
            xaxis_title="Time (minutes)",
            yaxis_title="Pace (min/km)",
            yaxis=dict(autorange="reversed"),
            height=300,
            hovermode='x unified'
        )
        st.plotly_chart(fig_pace, use_container_width=True)

    # Elevation Chart
    if altitude_data:
        st.markdown("### Elevation")

        fig_elev = go.Figure()
        fig_elev.add_trace(go.Scatter(
            x=time_minutes[:len(altitude_data)],
            y=altitude_data,
            mode='lines',
            name='Elevation',
            line=dict(color='green', width=2),
            fill='tozeroy',
            fillcolor='rgba(0, 128, 0, 0.2)'
        ))

        fig_elev.update_layout(
            xaxis_title="Time (minutes)",
            yaxis_title="Elevation (m)",
            height=300,
            hovermode='x unified'
        )
        st.plotly_chart(fig_elev, use_container_width=True)

    # Cadence Chart
    if cadence_data:
        st.markdown("### Cadence")
        smoothed_cadence = smooth_data(cadence_data, smoothing_window)

        fig_cad = go.Figure()
        fig_cad.add_trace(go.Scatter(
            x=time_minutes[:len(smoothed_cadence)],
            y=[c * 2 for c in smoothed_cadence],  # Strava reports half cadence for running
            mode='lines',
            name='Cadence',
            line=dict(color='purple', width=2)
        ))

        fig_cad.update_layout(
            xaxis_title="Time (minutes)",
            yaxis_title="Cadence (spm)",
            height=300,
            hovermode='x unified'
        )
        st.plotly_chart(fig_cad, use_container_width=True)

st.divider()

# Laps Section
st.subheader("Laps")

tab_manual, tab_auto = st.tabs(["Manual Laps (from Strava)", "Auto Laps (1km splits)"])

with tab_manual:
    # Fetch laps from Strava API
    with st.spinner("Loading laps..."):
        laps = get_activity_laps(st.session_state.access_token, activity_id, use_cache)

    if laps:
        lap_data = []
        for lap in laps:
            pace = mps_to_pace_min_km(lap.get("average_speed", 0))
            lap_data.append({
                "Lap": lap.get("lap_index", lap.get("id", "")),
                "Distance": f"{meters_to_km(lap.get('distance', 0)):.2f} km",
                "Time": format_duration(lap.get("elapsed_time", 0)),
                "Moving Time": format_duration(lap.get("moving_time", 0)),
                "Pace": f"{format_pace(pace)}/km" if pace else "N/A",
                "Avg HR": lap.get("average_heartrate", "N/A"),
                "Max HR": lap.get("max_heartrate", "N/A"),
                "Elevation": f"{lap.get('total_elevation_gain', 0):.0f} m"
            })

        lap_df = pd.DataFrame(lap_data)
        st.dataframe(lap_df, use_container_width=True, hide_index=True)

        # Lap pace chart
        if len(laps) > 1:
            st.markdown("#### Lap Pace Comparison")
            lap_paces = [mps_to_pace_min_km(lap.get("average_speed", 0)) for lap in laps]
            lap_labels = [f"Lap {i+1}" for i in range(len(laps))]

            fig_laps = go.Figure()
            fig_laps.add_trace(go.Bar(
                x=lap_labels,
                y=lap_paces,
                text=[format_pace(p) for p in lap_paces],
                textposition='outside',
                marker_color='steelblue'
            ))

            fig_laps.update_layout(
                xaxis_title="Lap",
                yaxis_title="Pace (min/km)",
                yaxis=dict(autorange="reversed"),
                height=300
            )
            st.plotly_chart(fig_laps, use_container_width=True)
    else:
        st.info("No lap data available from Strava for this activity.")

with tab_auto:
    # Calculate automatic 1km laps
    lap_distance = st.selectbox("Lap Distance", [500, 1000, 1609], index=1,
                                 format_func=lambda x: f"{x}m" if x < 1000 else f"{x/1000:.2f}km" if x == 1000 else "1 mile")

    if distance_data:
        auto_laps = calculate_auto_laps(
            distance_data, time_data, hr_data, velocity_data, altitude_data,
            lap_distance=lap_distance
        )

        if auto_laps:
            auto_lap_data = []
            for lap in auto_laps:
                pace = mps_to_pace_min_km(lap.get("avg_speed", 0))
                auto_lap_data.append({
                    "Lap": lap["lap_number"],
                    "Distance": f"{lap['distance']:.0f} m",
                    "Time": format_duration(lap["elapsed_time"]),
                    "Pace": f"{format_pace(pace)}/km" if pace else "N/A",
                    "Avg HR": f"{lap['avg_hr']:.0f}" if lap.get("avg_hr") else "N/A",
                    "Elevation Gain": f"{lap['elevation_gain']:.0f} m"
                })

            auto_lap_df = pd.DataFrame(auto_lap_data)
            st.dataframe(auto_lap_df, use_container_width=True, hide_index=True)

            # Auto lap pace chart
            if len(auto_laps) > 1:
                st.markdown("#### Split Pace Comparison")
                lap_paces = [mps_to_pace_min_km(lap.get("avg_speed", 0)) for lap in auto_laps]
                lap_labels = [f"Split {lap['lap_number']}" for lap in auto_laps]

                # Color bars based on pace (faster = greener, slower = redder)
                valid_paces = [p for p in lap_paces if p]
                if valid_paces:
                    min_pace = min(valid_paces)
                    max_pace = max(valid_paces)
                    pace_range = max_pace - min_pace if max_pace > min_pace else 1

                    colors = []
                    for p in lap_paces:
                        if p:
                            # Normalize: 0 = fastest (green), 1 = slowest (red)
                            normalized = (p - min_pace) / pace_range
                            # Green to red gradient
                            r = int(255 * normalized)
                            g = int(255 * (1 - normalized))
                            colors.append(f'rgb({r},{g},0)')
                        else:
                            colors.append('gray')
                else:
                    colors = ['steelblue'] * len(lap_paces)

                fig_auto_laps = go.Figure()
                fig_auto_laps.add_trace(go.Bar(
                    x=lap_labels,
                    y=lap_paces,
                    text=[format_pace(p) if p else "N/A" for p in lap_paces],
                    textposition='outside',
                    marker_color=colors
                ))

                fig_auto_laps.update_layout(
                    xaxis_title="Split",
                    yaxis_title="Pace (min/km)",
                    yaxis=dict(autorange="reversed"),
                    height=300
                )
                st.plotly_chart(fig_auto_laps, use_container_width=True)

                # Cumulative time chart
                st.markdown("#### Cumulative Time")
                cumulative_times = []
                total = 0
                for lap in auto_laps:
                    total += lap["elapsed_time"]
                    cumulative_times.append(total / 60)  # Convert to minutes

                fig_cumulative = go.Figure()
                fig_cumulative.add_trace(go.Scatter(
                    x=[lap["lap_number"] for lap in auto_laps],
                    y=cumulative_times,
                    mode='lines+markers',
                    name='Cumulative Time',
                    line=dict(color='teal', width=2),
                    marker=dict(size=8)
                ))

                fig_cumulative.update_layout(
                    xaxis_title="Split Number",
                    yaxis_title="Cumulative Time (minutes)",
                    height=300
                )
                st.plotly_chart(fig_cumulative, use_container_width=True)
        else:
            st.info("Could not calculate automatic laps - insufficient distance data.")
    else:
        st.info("No distance data available for automatic lap calculation.")

# Additional stats
st.divider()
st.subheader("Detailed Statistics")

col1, col2 = st.columns(2)

with col1:
    st.markdown("#### Heart Rate Zones")
    if hr_data:
        # Simple zone distribution based on common zones
        zones = {
            "Zone 1 (< 120)": 0,
            "Zone 2 (120-140)": 0,
            "Zone 3 (140-160)": 0,
            "Zone 4 (160-180)": 0,
            "Zone 5 (> 180)": 0
        }

        for hr in hr_data:
            if hr < 120:
                zones["Zone 1 (< 120)"] += 1
            elif hr < 140:
                zones["Zone 2 (120-140)"] += 1
            elif hr < 160:
                zones["Zone 3 (140-160)"] += 1
            elif hr < 180:
                zones["Zone 4 (160-180)"] += 1
            else:
                zones["Zone 5 (> 180)"] += 1

        total = len(hr_data)
        zone_colors = ['green', 'blue', 'yellow', 'orange', 'red']

        fig_zones = go.Figure()
        fig_zones.add_trace(go.Bar(
            x=list(zones.keys()),
            y=[v/total*100 for v in zones.values()],
            marker_color=zone_colors,
            text=[f"{v/total*100:.1f}%" for v in zones.values()],
            textposition='outside'
        ))

        fig_zones.update_layout(
            yaxis_title="% of Time",
            height=300
        )
        st.plotly_chart(fig_zones, use_container_width=True)
    else:
        st.info("No heart rate data available.")

with col2:
    st.markdown("#### Pace Distribution")
    if velocity_data:
        pace_data = [mps_to_pace_min_km(v) for v in velocity_data if v > 0]
        pace_data = [p for p in pace_data if p and p < 15]  # Filter valid paces

        if pace_data:
            fig_pace_dist = go.Figure()
            fig_pace_dist.add_trace(go.Histogram(
                x=pace_data,
                nbinsx=20,
                marker_color='steelblue'
            ))

            fig_pace_dist.update_layout(
                xaxis_title="Pace (min/km)",
                yaxis_title="Frequency",
                height=300
            )
            st.plotly_chart(fig_pace_dist, use_container_width=True)
    else:
        st.info("No pace data available.")
