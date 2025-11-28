# TV Display Application

A separate Flask application for displaying active alarms on TV screens. This application provides a large-screen display interface for emergency response organizations to monitor active alarms and attendance in real-time.

![TV Display](Img/Tv_display.png)

![TV Display - No Alarms](Img/Tv_display_utan_larm.png)

## Features

- **Large-screen optimized** - Designed for TV/monitor displays
- **Real-time updates** - Auto-refreshes every 5 seconds via AJAX
- **Department-specific views** - Display alarms for specific departments
- **Attendance tracking** - Shows who's coming and who's on site
- **Comment display** - Displays user comments and responses
- **Statistics view** - Shows recent alarms and monthly statistics when no active alarms
- **Multi-department support** - Shows counters for other departments involved in the same alarm
- **Session-based authentication** - Uses same user credentials as main app
- **Separate port** - Runs independently (default: 8001, configurable)

## Quick Start

### 1. Setup Environment

```bash
# Copy environment file (if not already done)
cp env.example .env

# Edit .env with your database credentials
# DATABASE_URL=postgresql://user:pass@localhost:5432/your_database_name
# LOCAL_TZ=Europe/Helsinki  # Your local timezone
# TV_DISPLAY_PORT=8001  # Optional, defaults to 8001
```

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Run the Application

```bash
python run_tv.py
```

Or use Flask directly:
```bash
python app.py
```

The application will be available at `http://localhost:8001` (or your configured port)

## Usage

### Accessing TV Displays

Access the TV display for a department using:
```
http://localhost:8001/<department_code>
```

For example:
- `http://localhost:8001/DEPT01` - Station A TV display
- `http://localhost:8001/DEPT02` - Station B TV display

### Login

1. Enter your 4-digit user ID
2. Enter your password
3. Select a department from the list (only departments you're assigned to will be shown)

### Display Features

- **Active Alarms**: When alarms are active, the display shows:
  - Alarm description
  - Attendance list (who's coming and who's on site)
  - Comments section
  - Counters for other departments involved in the same alarm
  
- **No Active Alarms**: When no alarms are active, the display shows:
  - Department name
  - Recent 5 alarms (excluding certain types)
  - Statistics for the current year
  - Monthly breakdown chart

## Configuration

### Environment Variables

- `DATABASE_URL` - PostgreSQL connection string (required)
- `LOCAL_TZ` - Local timezone (default: `Europe/Helsinki`)
- `TV_DISPLAY_PORT` - Port to run the TV display app (default: `8001`)
- `SECRET_KEY` - Flask session secret key (required for production)

### Port Configuration

The TV display application runs on a separate port from the main application:
- Main app: Default port 6000
- TV display: Default port 8001

This allows both applications to run simultaneously on the same server.

## Differences from Main App

- **Simplified authentication** - Login required, but no admin/user role checks
- **Simplified routes** - Only TV display functionality
- **Separate port** - Runs independently on port 8001 (configurable)
- **Session management** - Uses Flask sessions (30 day lifetime)
- **Auto-refresh** - Page updates every 5 seconds via AJAX
- **Large-screen UI** - Optimized for TV/monitor displays with larger fonts and spacing

## Database

Uses the same database as the main application. Make sure both apps point to the same `DATABASE_URL` in your `.env` file.

## File Structure

```
├── app.py              # Flask application and routes
├── db.py               # Database connection and helpers
├── run_tv.py           # Application entry point
├── requirements.txt    # Python dependencies
├── templates/          # Jinja2 templates
│   ├── base.html       # Base template
│   ├── index.html      # Department selection page
│   ├── login.html      # Login page
│   └── tv_display.html # Main TV display page
└── static/             # Static files
    ├── base.css        # Base styles
    ├── index.css       # Index page styles
    ├── login.css       # Login page styles
    └── alarm_display.css # TV display styles
```

## License

This project is licensed under the MIT License.

