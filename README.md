# CityIQ Smart City Monitoring System

CityIQ is a Flask-based smart city monitoring web app that helps citizens, volunteers, and administrators report and manage urban issues. The project includes AI-powered helpers for issue categorization, priority scoring, air quality prediction, and an AI assistant chatbot.

## Key Features

- User authentication and role-based dashboards for users, volunteers, and admins
- Issue reporting for traffic, garbage, streets, water, pollution, and more
- AI-driven issue category suggestion while reporting
- AI-priority scoring for issue urgency
- Air quality predictor with live location-based data and pollutant display
- Chatbot UI for user assistance and guidance
- Blockchain proof tracking for reported issues
- Geo-enabled issue reporting and volunteer task assignment
- Multi-language translation fallback support

## Built With

- Python 3.x
- Flask
- Flask SQLAlchemy
- SQLite
- Bootstrap 5
- JavaScript
- Requests
- Optional `googletrans` for translation support

## Getting Started

### Prerequisites

- Python 3.8 or newer
- `pip`

### Install Dependencies

From the project root:

```bash
pip install flask flask_sqlalchemy requests werkzeug
```

Optional translation support:

```bash
pip install googletrans==4.0.0-rc1
```

### Run the App

```bash
python app.py
```

Then open:

```text
http://localhost:5000
```

### Demo Credentials

The app seeds demo accounts on first run:

- Admin: `admin` / `admin123`
- User: `user` / `user123`
- Volunteer: `volunteer` / `vol123`

## Important Routes

- `/` — Landing page
- `/register` — New user registration
- `/login` — Login page
- `/user-dashboard` — User dashboard
- `/volunteer-dashboard` — Volunteer dashboard
- `/admin-dashboard` — Admin dashboard
- `/report-issue` — Report a new city issue
- `/report-traffic` — Report traffic-related issue
- `/report-garbage` — Report garbage issue
- `/my-issues` — View user-submitted issues
- `/air-quality` — Air quality prediction page
- `/chat` — AI Assistant chatbot
- `/blockchain` — Blockchain viewer
- `/weather` — Weather page
- `/analytics` — Analytics dashboard

## AI Features

- `ai_priority_score()` calculates a priority level from title, description, category, and location
- `ai_suggest_category()` suggests issue categories from title/description
- `ai_chat_response()` handles chatbot conversations and suggestions
- Air quality prediction uses live pollution data and a simple weighted AQI formula

## Project Structure

- `app.py` — Main Flask application and route definitions
- `templates/` — HTML templates
- `static/` — CSS, JS, uploaded images
- `blockchain.py` — Blockchain helper class
- `city_day.csv` — Sample data file (if used for analytics or modeling)

## Notes

- The app currently uses SQLite for local persistence.
- The AI chatbot is rule-based and offline-friendly by default.
- To enable richer chat responses, set `OPENAI_API_KEY` in your environment or add it to a `.env` file in the project root.
- The air quality feature uses Open-Meteo’s public API for real-time pollutant data.
- Add secure production settings before deploying, especially `SECRET_KEY` and database configuration.

## Using .env

Create a `.env` file in the project root with:

```env
OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
```

If you install `python-dotenv`, the app will load `.env` automatically. Otherwise, it uses a built-in loader.

