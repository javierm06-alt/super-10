"""Carga de datos: nflverse (estadísticas + calendario/líneas de juego),
The Odds API (líneas de casino de yardas por pase), Open-Meteo (clima)
y archivos manuales de respaldo."""
from __future__ import annotations

import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

import config as C


# ----------------------------------------------------------------- utilidades
def norm_name(name: str) -> str:
    """'C.J. Stroud' -> 'cj stroud'; quita acentos, puntos y sufijos Jr./III."""
    if not isinstance(name, str):
        return ""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = s.replace(".", "").replace("'", "").replace("-", " ")
    parts = [p for p in s.split() if p not in {"jr", "sr", "ii", "iii", "iv", "v"}]
    return " ".join(parts)


def _download(url: str, dest: Path, max_age_h: float) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and (time.time() - dest.stat().st_mtime) < max_age_h * 3600:
        return dest
    r = requests.get(url, timeout=120)
    r.raise_for_status()
    dest.write_bytes(r.content)
    return dest


# ------------------------------------------------------------------- nflverse
def load_stats(seasons, current_season: int | None = None) -> pd.DataFrame:
    frames = []
    for s in seasons:
        age = 6 if s == current_season else 24 * 365
        path = _download(C.NFLVERSE_STATS_URL.format(season=s),
                         C.CACHE_DIR / f"stats_player_week_{s}.csv", age)
        frames.append(pd.read_csv(path, low_memory=False))
    return pd.concat(frames, ignore_index=True)


def load_games() -> pd.DataFrame:
    path = _download(C.NFLVERSE_GAMES_URL, C.CACHE_DIR / "games.csv", 6)
    return pd.read_csv(path, low_memory=False)


# ------------------------------------------------------- líneas de casino
def american_to_prob(odds: float) -> float:
    odds = float(odds)
    return 100 / (odds + 100) if odds > 0 else -odds / (-odds + 100)


def american_to_decimal(odds: float) -> float:
    odds = float(odds)
    return 1 + (odds / 100 if odds > 0 else 100 / -odds)


def fetch_odds_api_lines(week_start: datetime, week_end: datetime) -> pd.DataFrame:
    """Líneas player_pass_yds de The Odds API (requiere ODDS_API_KEY).
    Devuelve una fila por QB con la línea de consenso (mediana entre casas)
    y el mejor precio disponible a cada lado."""
    cols = ["qb_key", "qb_name", "line", "over_odds", "under_odds", "books", "fuente"]
    if not C.ODDS_API_KEY:
        return pd.DataFrame(columns=cols)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    ev = requests.get(
        f"{C.ODDS_API_BASE}/sports/americanfootball_nfl/events",
        params={"apiKey": C.ODDS_API_KEY, "commenceTimeFrom": week_start.strftime(fmt),
                "commenceTimeTo": week_end.strftime(fmt)}, timeout=30)
    ev.raise_for_status()
    rows = []
    for event in ev.json():
        r = requests.get(
            f"{C.ODDS_API_BASE}/sports/americanfootball_nfl/events/{event['id']}/odds",
            params={"apiKey": C.ODDS_API_KEY, "regions": "us", "markets": "player_pass_yds",
                    "oddsFormat": "american", "bookmakers": C.ODDS_BOOKMAKERS}, timeout=30)
        if r.status_code != 200:
            continue
        for bk in r.json().get("bookmakers", []):
            for mk in bk.get("markets", []):
                for o in mk.get("outcomes", []):
                    rows.append({"qb_name": o.get("description"), "side": o.get("name"),
                                 "point": o.get("point"), "price": o.get("price"),
                                 "book": bk.get("key")})
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows).dropna(subset=["point"])
    out = []
    for name, g in df.groupby("qb_name"):
        line = g["point"].mode().iloc[0]  # línea de consenso: la más repetida entre casas
        at_line = g[g["point"] == line]
        ov = at_line[at_line.side == "Over"]["price"]
        un = at_line[at_line.side == "Under"]["price"]
        out.append({"qb_key": norm_name(name), "qb_name": name,
                    "line": float(at_line["point"].iloc[0]),
                    "over_odds": ov.max() if len(ov) else -110,
                    "under_odds": un.max() if len(un) else -110,
                    "books": ",".join(sorted(g.book.unique())), "fuente": "The Odds API"})
    return pd.DataFrame(out, columns=cols)


def load_manual_lines(path: Path, week: int | None = None) -> pd.DataFrame:
    cols = ["qb_key", "qb_name", "line", "over_odds", "under_odds", "books", "fuente"]
    if not path.exists():
        return pd.DataFrame(columns=cols)
    df = pd.read_csv(path, comment="#")
    if week is not None and "semana" in df:
        df = df[df.semana == week]
    df["qb_key"] = df["qb_name"].map(norm_name)
    df["over_odds"] = df.get("over_odds", -110)
    df["under_odds"] = df.get("under_odds", -110)
    df["books"] = df.get("casa", "")
    df["fuente"] = "manual: " + df.get("fuente", "").fillna("").astype(str)
    return df[cols]


# ------------------------------------------------------------------- clima
def stadium_coords(home_team: str, stadium: str) -> tuple[float, float] | None:
    for key, coords in C.INTL_STADIUMS.items():
        if isinstance(stadium, str) and key.lower() in stadium.lower():
            return coords
    return C.STADIUM_COORDS.get(home_team)


def fetch_weather(home_team: str, stadium: str, gameday: str, gametime: str) -> dict | None:
    """Pronóstico Open-Meteo (gratis, sin API key) promediado en las ~3 h de juego.
    gameday/gametime vienen de nflverse en hora del Este (ET)."""
    coords = stadium_coords(home_team, stadium)
    if coords is None:
        return None
    lat, lon = coords
    try:
        r = requests.get(C.OPEN_METEO_URL, params={
            "latitude": lat, "longitude": lon,
            "hourly": "temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation,snowfall",
            "wind_speed_unit": "mph", "temperature_unit": "fahrenheit",
            "precipitation_unit": "mm", "timezone": "America/New_York",
            "start_date": gameday, "end_date": gameday}, timeout=20)
        r.raise_for_status()
        h = pd.DataFrame(r.json()["hourly"])
    except Exception:
        return None
    h["time"] = pd.to_datetime(h["time"])
    kick = datetime.strptime(f"{gameday} {gametime}", "%Y-%m-%d %H:%M")
    w = h[(h.time >= kick - timedelta(minutes=30)) & (h.time <= kick + timedelta(hours=3))]
    if w.empty:
        return None
    return {"temp": round(w.temperature_2m.mean(), 1), "wind": round(w.wind_speed_10m.mean(), 1),
            "gust": round(w.wind_gusts_10m.max(), 1), "precip": round(w.precipitation.mean(), 2),
            "snow": round(w.snowfall.mean(), 2), "fuente_clima": "Open-Meteo"}


def apply_starter_overrides(games: pd.DataFrame, stats: pd.DataFrame, path: Path) -> pd.DataFrame:
    """titulares_manual.csv (season,semana,equipo,qb_name): corrige el QB titular cuando
    nflverse aún no refleja una lesión/cambio. El nombre se busca en las estadísticas."""
    if not path.exists():
        return games
    ov = pd.read_csv(path, comment="#")
    if ov.empty:
        return games
    names = (stats[stats.position == "QB"].drop_duplicates("player_id", keep="last")
             .assign(key=lambda d: d.player_display_name.map(norm_name)))
    games = games.copy()
    for _, r in ov.iterrows():
        hit = names[names.key == norm_name(r.qb_name)]
        qb_id = hit.player_id.iloc[-1] if len(hit) else f"manual-{norm_name(r.qb_name)}"
        for side in ("home", "away"):
            m = (games.season == r.season) & (games.week == r.semana) & (games[f"{side}_team"] == r.equipo)
            games.loc[m, f"{side}_qb_id"] = qb_id
            games.loc[m, f"{side}_qb_name"] = r.qb_name
    return games


def load_manual_weather(path: Path, week: int | None = None) -> dict:
    """clima_manual.csv: semana,home_team,temp,wind,gust,precip,snow,nota (respaldo si no hay red)."""
    if not path.exists():
        return {}
    df = pd.read_csv(path, comment="#")
    if week is not None and "semana" in df:
        df = df[df.semana == week]
    out = {}
    for _, r in df.iterrows():
        d = r.drop(["home_team", "semana"], errors="ignore").to_dict()
        d["nota_clima"] = d.pop("nota", None)
        d["fuente_clima"] = "manual"
        out[r["home_team"]] = d
    return out
