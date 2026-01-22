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
- Cache files: `activities_{per_page}.json` for activity lists, `stream_{activity_id}.json` for HR data, `hr_zones.json` for custom HR zone settings

**Analytics**:
- `calculate_time_in_zones()` - Analyzes heart rate data against zone boundaries
- `aggregate_weekly_zone_data()` - Groups zone times by week for trend analysis

**UI Sections**:
1. Sidebar: API credentials, cache controls, logout
2. Main: OAuth flow, athlete profile, activities table, summary stats, HR zone configuration, weekly zone charts

## Key Dependencies

- **streamlit** - Web UI framework
- **stravalib** - Strava API client (though direct requests are used for most calls)
- **pandas** - Data manipulation for weekly aggregations
- **requests** - HTTP calls to Strava API
- **plotly** - Interactive charts with custom formatting

## Strava API Setup

1. Create app at https://www.strava.com/settings/api
2. Set Authorization Callback Domain to `localhost` (or your hosting domain)
3. Provide credentials via environment variables or sidebar input

**Environment variables** (recommended for deployment):
```bash
export STRAVA_CLIENT_ID="your_client_id"
export STRAVA_CLIENT_SECRET="your_client_secret"
```

If env vars are not set, the app falls back to sidebar input.

Redirect URI is hardcoded to `http://localhost:8501`.

## Git

The `cache/` directory and `__pycache__/` are gitignored. Cache contains user-specific Strava API responses.
