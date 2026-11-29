"""Constantes y configuración del sistema Over/Under de yardas por pase (QB NFL)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = BASE_DIR / "cache"
OUTPUT_DIR = BASE_DIR / "salidas"

# --- Fuentes de datos -------------------------------------------------------
NFLVERSE_STATS_URL = (
    "https://github.com/nflverse/nflverse-data/releases/download/"
    "stats_player/stats_player_week_{season}.csv"
)
NFLVERSE_GAMES_URL = (
    "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv"
)
ODDS_API_BASE = "https://api.the-odds-api.com/v4"
ODDS_API_KEY = os.environ.get("ODDS_API_KEY", "")  # https://the-odds-api.com (plan gratis 500 req/mes)
ODDS_BOOKMAKERS = os.environ.get(
    "ODDS_BOOKMAKERS", "draftkings,fanduel,betmgm,caesars,espnbet,betrivers"
)
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

# Temporadas usadas para entrenar el modelo
TRAIN_SEASONS = list(range(2019, 2026))

# --- Parámetros del modelo --------------------------------------------------
HALFLIFE_QB = 6          # partidos: vida media del promedio exponencial del QB
HALFLIFE_TEAM = 8        # partidos: tendencia de equipo / defensa rival
SHRINK_GAMES = 3         # partidos "ficticios" de la media de liga (encogimiento)
MIN_ATT_STARTER = 15     # intentos mínimos para considerar que fue titular
EDGE_MIN = 0.04          # ventaja mínima (prob. modelo - prob. sin vig) para apostar
YARDS_MIN = 8.0          # diferencia mínima proyección-línea en yardas
KELLY_FRACTION = 0.25    # Kelly fraccional

# Ajustes de precipitación (no hay histórico de lluvia en nflverse: prior de la literatura)
PRECIP_RAIN_FACTOR = 0.95   # lluvia moderada (>= 0.5 mm/h) ≈ -5 %
PRECIP_HEAVY_FACTOR = 0.91  # lluvia fuerte (>= 2.5 mm/h) ≈ -9 %
SNOW_FACTOR = 0.93          # nieve (>= 0.1 cm/h) ≈ -7 %

# Estadios con techo retráctil o domo: si nflverse no informa el techo se asume cerrado
INDOOR_HOME_TEAMS = {"ARI", "ATL", "DAL", "HOU", "IND", "LV", "LA", "LAC", "MIN", "NO", "DET"}

# Estadios: (lat, lon) por equipo local. Las sedes internacionales se mapean por nombre.
STADIUM_COORDS = {
    "ARI": (33.5276, -112.2626), "ATL": (33.7554, -84.4008), "BAL": (39.2780, -76.6227),
    "BUF": (42.7738, -78.7870), "CAR": (35.2258, -80.8528), "CHI": (41.8623, -87.6167),
    "CIN": (39.0955, -84.5160), "CLE": (41.5061, -81.6995), "DAL": (32.7473, -97.0945),
    "DEN": (39.7439, -105.0201), "DET": (42.3400, -83.0456), "GB": (44.5013, -88.0622),
    "HOU": (29.6847, -95.4107), "IND": (39.7601, -86.1639), "JAX": (30.3239, -81.6373),
    "KC": (39.0489, -94.4839), "LV": (36.0909, -115.1833), "LAC": (33.9535, -118.3392),
    "LA": (33.9535, -118.3392), "MIA": (25.9580, -80.2389), "MIN": (44.9736, -93.2575),
    "NE": (42.0909, -71.2643), "NO": (29.9511, -90.0812), "NYG": (40.8135, -74.0745),
    "NYJ": (40.8135, -74.0745), "PHI": (39.9008, -75.1675), "PIT": (40.4468, -80.0158),
    "SF": (37.4030, -121.9700), "SEA": (47.5952, -122.3316), "TB": (27.9759, -82.5033),
    "TEN": (36.1665, -86.7713), "WAS": (38.9078, -76.8645),
}
INTL_STADIUMS = {
    "Tottenham": (51.6043, -0.0664), "Wembley": (51.5560, -0.2795),
    "Allianz": (48.2188, 11.6247), "Deutsche Bank": (50.0686, 8.6455),
    "Azteca": (19.3029, -99.1505), "Banorte": (19.3029, -99.1505),
    "Bernab": (40.4531, -3.6883), "Arena Corinthians": (-23.5453, -46.4742),
    "Croke": (53.3607, -6.2512), "Olympiastadion": (52.5147, 13.2395),
    "Maracan": (-22.9122, -43.2302), "Melbourne": (-37.8200, 144.9834),
}
