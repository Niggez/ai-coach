import os
import requests
import json
from dotenv import load_dotenv
from openai import OpenAI
from apscheduler.schedulers.background import BackgroundScheduler
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
load_dotenv()
from dotenv import set_key

HISTORY_FILE = "activities_history.json"

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

STRAVA_CLIENT_ID = os.getenv("STRAVA_CLIENT_ID")
STRAVA_CLIENT_SECRET = os.getenv("STRAVA_CLIENT_SECRET")
STRAVA_ACCESS_TOKEN = os.getenv("STRAVA_ACCESS_TOKEN")
STRAVA_REFRESH_TOKEN = os.getenv("STRAVA_REFRESH_TOKEN")

client = OpenAI(api_key=OPENAI_API_KEY)


def refresh_strava_token():
    url = "https://www.strava.com/oauth/token"
    payload = {
        "client_id": STRAVA_CLIENT_ID,
        "client_secret": STRAVA_CLIENT_SECRET,
        "grant_type": "refresh_token",
        "refresh_token": STRAVA_REFRESH_TOKEN,
    }

    response = requests.post(url, data=payload)
    response.raise_for_status()

    data = response.json()

    new_access_token = data["access_token"]
    new_refresh_token = data["refresh_token"]

    set_key(".env", "STRAVA_REFRESH_TOKEN", new_refresh_token)
    return new_access_token


STATE_FILE = "state.json"

def run_pipeline():
    try:
        print("Checking Strava...")

        access_token = refresh_strava_token()
        activity = get_latest_activity(access_token)

        if activity is None:
            print("No activity found.")
            return

        state = load_state()
        current_activity_id = activity["id"]

        if state["last_activity_id"] == current_activity_id:
            print("No new activity.")
            return

        activity_data = format_activity(activity)

        history = load_history()

        history.append(activity_data)

        history = history[-20:]

        save_history(history)

        report = analyze_with_ai(activity_data)
        send_telegram_message(report)

        state["last_activity_id"] = current_activity_id
        save_state(state)

        print("New activity analyzed.")

    except Exception as e:
        print(f"Error: {e}")


def save_history(history):
    with open(HISTORY_FILE, "w") as file:
        json.dump(history, file, indent=4)

def load_profile_context():
    try:
        with open("profile_context.txt", "r", encoding="utf-8") as file:
            return file.read()
    except:
        return ""


def load_state():
    try:
        with open(STATE_FILE, "r") as file:
            return json.load(file)
    except:
        return {"last_activity_id": None}


def save_state(state):
    with open(STATE_FILE, "w") as file:
        json.dump(state, file)

def get_latest_activity(access_token):
    url = "https://www.strava.com/api/v3/athlete/activities"

    headers = {
        "Authorization": f"Bearer {access_token}"
    }

    params = {
        "per_page": 1,
        "page": 1
    }

    response = requests.get(url, headers=headers, params=params)
    response.raise_for_status()

    activities = response.json()

    if not activities:
        return None

    return activities[0]


def format_activity(activity):
    distance_km = activity.get("distance", 0) / 1000
    moving_time_min = activity.get("moving_time", 0) / 60
    avg_speed = activity.get("average_speed", 0)

    if avg_speed > 0:
        pace_min_per_km = 1000 / avg_speed / 60
    else:
        pace_min_per_km = None

    return {
        "name": activity.get("name"),
        "type": activity.get("sport_type") or activity.get("type"),
        "distance_km": round(distance_km, 2),
        "duration_min": round(moving_time_min, 1),
        "pace_min_per_km": round(pace_min_per_km, 2) if pace_min_per_km else None,
        "average_heartrate": activity.get("average_heartrate"),
        "max_heartrate": activity.get("max_heartrate"),
        "elevation_gain": activity.get("total_elevation_gain"),
        "date": activity.get("start_date_local"),
    }


def load_history():
    try:
        with open(HISTORY_FILE, "r") as file:
            return json.load(file)
    except:
        return []

def analyze_with_ai(activity_data):
    history = load_history()
    profile_context = load_profile_context()
    prompt = f"""
Tu es un coach hybride :
- endurance
- musculation
- prévention blessure
- préparation Ironman 70.3

Tu analyses :
- la charge d'entraînement
- la récupération
- le risque blessure
- la cohérence progression/récupération

Tu dois donner des conseils réalistes, nuancés et personnalisés.

Contexte personnel :
{profile_context}

Historique récent :
{history[-5:]}

Analyse cette activité Strava :

{activity_data}

Réponds en français avec ce format :

🏃 Analyse de séance

Résumé :
...

Performance :
...

Fatigue estimée :
Note sur 10 + justification

Risque blessure :
...

Conseil pour demain :
...

Conseil technique :
...
"""

    response = client.responses.create(
        model="gpt-4.1-mini",
        input=prompt
    )

    return response.output_text


def send_telegram_message(message):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"

    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message
    }

    response = requests.post(url, data=payload)
    response.raise_for_status()

async def check_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Je vérifie ta dernière activité Strava...")

    try:
        run_pipeline()
        await update.message.reply_text("Vérification terminée.")
    except Exception as e:
        await update.message.reply_text(f"Erreur : {e}")


def start_scheduler():
    scheduler = BackgroundScheduler()

    scheduler.add_job(run_pipeline, "cron", hour=8, minute=0)
    scheduler.add_job(run_pipeline, "cron", hour=14, minute=0)
    scheduler.add_job(run_pipeline, "cron", hour=21, minute=30)

    scheduler.start()
    print("Scheduler started.")

if __name__ == "__main__":
    start_scheduler()

    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()

    app.add_handler(CommandHandler("check", check_command))

    print("Telegram bot started.")
    app.run_polling()