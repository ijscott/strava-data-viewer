# Strava Data Viewer

A Streamlit web application for visualizing and analyzing Strava fitness activity data with specialized focus on heart rate zone analysis and performance tracking.

## Features

- **OAuth Authentication** - Secure connection to your Strava account
- **Activity Dashboard** - View and filter activities by date range and type
- **Summary Statistics** - Total distance, time, elevation, and activity counts
- **Weekly Volume Charts** - Track training load over time (distance, time, or activity count)
- **HR Zone Analysis** - Analyze time spent in each heart rate zone with customizable zone boundaries
- **Peak Speed Tracking** - Find your fastest pace over configurable time windows (e.g., best 20-second pace)
- **Data Export** - Export activity data for external analysis
- **Local Caching** - Minimize API rate limiting with intelligent caching

## Installation

1. Clone the repository:
   ```bash
   git clone https://github.com/yourusername/strava-data-viewer.git
   cd strava-data-viewer
   ```

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Strava API Setup

1. Go to [Strava API Settings](https://www.strava.com/settings/api)
2. Create a new application (or use an existing one)
3. Set the **Authorization Callback Domain** to `localhost`
4. Note your **Client ID** and **Client Secret**

## Configuration

Set your Strava credentials using environment variables (recommended):

```bash
export STRAVA_CLIENT_ID="your_client_id"
export STRAVA_CLIENT_SECRET="your_client_secret"
```

Alternatively, you can enter credentials directly in the app sidebar.

## Usage

Run the application:

```bash
streamlit run app.py
```

The app opens at http://localhost:8501

1. Connect your Strava account via OAuth
2. Load your activities (recent or all)
3. Filter by date range and activity type
4. Analyze HR zones and peak speeds

## Project Structure

```
├── app.py              # Main Streamlit application
├── pages/
│   └── 2_Export.py     # Data export page
├── cache/              # Cached API responses (gitignored)
├── requirements.txt    # Python dependencies
└── CLAUDE.md           # Development guidelines
```

## Dependencies

- **streamlit** - Web UI framework
- **requests** - HTTP client for Strava API
- **pandas** - Data manipulation
- **plotly** - Interactive charts
- **stravalib** - Strava API client utilities

## License

MIT
