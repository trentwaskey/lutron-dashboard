"""Weather and sun times from Open-Meteo (no account needed)."""
import httpx

SUMMARY = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog", 51: "Drizzle",
           53: "Drizzle", 55: "Drizzle", 61: "Light rain", 63: "Rain", 65: "Heavy rain", 80: "Showers", 81: "Showers",
           82: "Heavy showers", 95: "Thunderstorm", 96: "Thunderstorm", 99: "Thunderstorm"}


async def fetch(house: dict) -> dict:
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": house["lat"], "longitude": house["lon"], "timezone": house["timezone"], "forecast_days": 2,
            "temperature_unit": "fahrenheit", "current": "temperature_2m,weather_code",
            "daily": "sunrise,sunset,precipitation_probability_max"})
        r.raise_for_status()
    d = r.json()
    return {"temp": round(d["current"]["temperature_2m"]), "summary": SUMMARY.get(d["current"]["weather_code"], ""),
            "rain": d["daily"]["precipitation_probability_max"][0],
            "sunrise": d["daily"]["sunrise"], "sunset": d["daily"]["sunset"]}
