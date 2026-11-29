"""Django settings for the fuel route API.

Everything environment-specific comes from environment variables so the
same settings work locally, in CI and in production.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = [h for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",") if h]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "rest_framework",
    "fuel",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"

# Send the page origin (not the full URL) to other sites. Django's default, "same-origin",
# sends no Referer at all, and map tile servers reject tile requests without one.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("SQLITE_PATH", BASE_DIR / "db.sqlite3"),
    }
}

# Route results are cached so a repeated request skips the routing API.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "fuel-route",
        "TIMEOUT": int(os.environ.get("ROUTE_CACHE_SECONDS", 60 * 60 * 24)),
        "OPTIONS": {"MAX_ENTRIES": 2000},
    }
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
}
if DEBUG:
    REST_FRAMEWORK["DEFAULT_RENDERER_CLASSES"].append("rest_framework.renderers.BrowsableAPIRenderer")

# --- Fuel route settings -------------------------------------------------
FUEL = {
    "VEHICLE_RANGE_MILES": float(os.environ.get("VEHICLE_RANGE_MILES", 500)),
    "VEHICLE_MPG": float(os.environ.get("VEHICLE_MPG", 10)),
    # How far from the route line a station may be and still count as "on route".
    # Stations are placed at their town's centre, so this allows for that error.
    "CORRIDOR_MILES": float(os.environ.get("CORRIDOR_MILES", 5)),
    # Cost charged per fuel stop when choosing stops (driver time). It stops the planner
    # from adding tiny top-ups to save a few cents. 0 = pure minimum fuel cost.
    "STOP_COST_USD": float(os.environ.get("STOP_COST_USD", 15)),
    # "osrm" (default, no key) or "ors" (OpenRouteService, needs ORS_API_KEY).
    "ROUTING_PROVIDER": os.environ.get("ROUTING_PROVIDER", "osrm"),
    "OSRM_URL": os.environ.get("OSRM_URL", "https://router.project-osrm.org"),
    "ORS_API_KEY": os.environ.get("ORS_API_KEY", ""),
    "ORS_URL": os.environ.get("ORS_URL", "https://api.openrouteservice.org"),
    # Free-text addresses that are not "City, ST", a ZIP or coordinates fall back to Nominatim.
    "NOMINATIM_URL": os.environ.get("NOMINATIM_URL", "https://nominatim.openstreetmap.org"),
    "HTTP_TIMEOUT_SECONDS": float(os.environ.get("HTTP_TIMEOUT_SECONDS", 15)),
    # Max points of route geometry returned in the response (full geometry is used internally).
    "MAX_RESPONSE_POINTS": int(os.environ.get("MAX_RESPONSE_POINTS", 1500)),
    # Map tiles for the /api/route/map/ page. CARTO's free basemaps (OpenStreetMap data) are
    # meant for embedding in apps; the OSM Foundation's own tile servers are not for app use.
    "MAP_TILE_URL": os.environ.get(
        "MAP_TILE_URL", "https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png"
    ),
    "MAP_TILE_ATTRIBUTION": os.environ.get(
        "MAP_TILE_ATTRIBUTION",
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors '
        '&copy; <a href="https://carto.com/attributions">CARTO</a>',
    ),
    "STATIONS_CSV": BASE_DIR / "data" / "fuel-prices.csv",
    # Exact exit coordinates from `manage.py geocode_exits`; used by load_stations when present.
    "STATION_EXITS_CSV": BASE_DIR / "data" / "station-exits.csv",
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
}
