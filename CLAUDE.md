# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Strava Data Viewer - A Streamlit web application for visualizing and analyzing Strava fitness activity data with specialized focus on heart rate zone analysis.

## Commands

### Install dependencies
```bash
pip install -r requirements.txt
```

### Run the application
```bash
streamlit run app.py
```
Opens at http://localhost:8501

## Architecture

This is a single-file Streamlit application (`app.py`) with the following structure:

**Authentication**: OAuth 2.0 flow with Strava API. Credentials entered via sidebar, tokens managed in Streamlit session state.

**Data Layer**:
- `get_athlete()`, `get_activities()`, `get_athlete_zones()`, `get_activity_streams()` - Strava API calls
- Local JSON file caching in `cache/` directory to minimize API rate limiting
- Cache files: `activities_{per_page}.json` for activity lists, `stream_{activity_id}.json` for HR data

**Analytics**:
- `calculate_time_in_zones()` - Analyzes heart rate data against zone boundaries
- `aggregate_weekly_zone_data()` - Groups zone times by week for trend analysis
- `calculate_pace_in_zones()` - Extracts pace data (min/km) for each HR zone from velocity streams
- `aggregate_weekly_pace_data()` - Aggregates pace statistics (mean, std, min, max) per zone per week

**UI Sections**:
1. Sidebar: API credentials, cache controls, logout
2. Main: OAuth flow, athlete profile, activities table, summary stats, HR zone configuration, weekly zone charts, pace-by-zone analysis chart

## Key Dependencies

- **streamlit** - Web UI framework
- **stravalib** - Strava API client (though direct requests are used for most calls)
- **pandas** - Data manipulation for weekly aggregations
- **requests** - HTTP calls to Strava API
- **plotly** - Interactive charts for pace-by-zone visualization

## Strava API Setup

1. Create app at https://www.strava.com/settings/api
2. Set Authorization Callback Domain to `localhost`
3. Use Client ID and Client Secret in the application sidebar

Redirect URI is hardcoded to `http://localhost:8501`.
