"""Construcción de variables por QB-partido, usando SOLO información previa al partido.

Bloques de variables:
  1. Rendimiento del QB      -> promedio exponencial de yardas (encogido a la media de liga)
  2. Tendencia del equipo    -> % de jugadas de pase (¿le da la bola al corredor?)
  3. Defensa rival           -> yardas por pase permitidas
  4. Contexto / guion        -> margen esperado (spread) y total O/U del partido:
                                si va a ir perdiendo, necesita lanzar (over);
                                si va ganando, corre para gastar reloj (under)
  5. Clima                   -> viento, frío, techo (domo/cerrado), lluvia/nieve
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import config as C

INDOOR = {"dome", "closed"}


def _t(season, week):
    return season * 100 + week


def team_games(games: pd.DataFrame) -> pd.DataFrame:
    """Una fila por equipo y partido con contexto de apuestas, estadio y QB titular."""
    g = games[games.game_type.isin(["REG", "WC", "DIV", "CON", "SB"])].copy()
    base = ["game_id", "season", "week", "gameday", "gametime", "total_line", "roof",
            "temp", "wind", "stadium", "home_team", "div_game"]
    home = g[base + ["home_team", "away_team", "home_qb_id", "home_qb_name", "spread_line"]].copy()
    home.columns = base + ["team", "opp", "qb_id", "qb_name", "spread_line"]
    home["is_home"] = 1
    home["exp_margin"] = home["spread_line"]           # nflverse: + = local favorito
    away = g[base + ["away_team", "home_team", "away_qb_id", "away_qb_name", "spread_line"]].copy()
    away.columns = base + ["team", "opp", "qb_id", "qb_name", "spread_line"]
    away["is_home"] = 0
    away["exp_margin"] = -away["spread_line"]
    tg = pd.concat([home, away], ignore_index=True).drop(columns="spread_line")
    tg = tg.loc[:, ~tg.columns.duplicated()]
    tg["implied_team_pts"] = (tg.total_line + tg.exp_margin) / 2
    tg["t"] = _t(tg.season, tg.week)
    return tg


def _ewm_asof(hist: pd.DataFrame, key: str, cols: list[str], halflife: float,
              targets: pd.DataFrame, target_key: str, prefix: str) -> pd.DataFrame:
    """Promedio exponencial de `cols` por `key` con datos estrictamente anteriores a cada objetivo."""
    hist = hist.sort_values("t").copy()
    for c in cols:
        hist[prefix + c] = hist.groupby(key)[c].transform(
            lambda s: s.ewm(halflife=halflife, min_periods=1).mean())
    hist[prefix + "n"] = hist.groupby(key).cumcount() + 1
    keep = hist[[key, "t"] + [prefix + c for c in cols] + [prefix + "n"]]
    keep = keep.rename(columns={key: target_key}).sort_values("t")
    out = pd.merge_asof(targets.sort_values("t"), keep, on="t", by=target_key,
                        allow_exact_matches=False, direction="backward")
    return out


def build_dataset(stats: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    stats = stats[stats.season_type.isin(["REG", "POST"])].copy()
    stats["t"] = _t(stats.season, stats.week)
    tg = team_games(games)

    # --- historial QB (partidos con >= 10 intentos)
    qb = stats[(stats.position == "QB") & (stats.attempts >= 10)].copy()
    qb["ypa"] = qb.passing_yards / qb.attempts
    league_qb_yds = qb[qb.attempts >= C.MIN_ATT_STARTER].passing_yards.mean()

    # --- totales de equipo por partido
    stats["nonqb_carries"] = np.where(stats.position != "QB", stats.carries.fillna(0), 0)
    team = stats.groupby(["game_id", "team", "opponent_team", "t"], as_index=False).agg(
        attempts=("attempts", "sum"), sacks=("sacks_suffered", "sum"),
        nonqb_carries=("nonqb_carries", "sum"), pass_yds=("passing_yards", "sum"))
    team["dropbacks"] = team.attempts + team.sacks
    team["pass_rate"] = team.dropbacks / (team.dropbacks + team.nonqb_carries)
    team["def_pya"] = team.pass_yds / team.attempts.clip(lower=1)
    team["sack_rate"] = team.sacks / team.dropbacks.clip(lower=1)   # sacks recibidos por la ofensiva
    league_sack_rate = team.sacks.sum() / team.dropbacks.sum()
    league_pass_rate = team.pass_rate.mean()
    league_def_yds = team.pass_yds.mean()
    league_def_pya = team.pass_yds.sum() / team.attempts.sum()

    df = tg.dropna(subset=["qb_id"]).copy()
    df = _ewm_asof(qb.rename(columns={"player_id": "qb_id"}), "qb_id",
                   ["passing_yards", "attempts", "ypa"], C.HALFLIFE_QB, df, "qb_id", "qb_")
    df = _ewm_asof(team, "team", ["pass_rate", "sack_rate"], C.HALFLIFE_TEAM, df, "team", "tm_")
    defense = team.rename(columns={"opponent_team": "defteam"})
    df = _ewm_asof(defense, "defteam", ["pass_yds", "def_pya", "sack_rate"], C.HALFLIFE_TEAM,
                   df.rename(columns={"opp": "defteam"}), "defteam", "def_")
    df = df.rename(columns={"defteam": "opp"})

    # --- encogimiento a la media de liga (QBs con pocos partidos / novatos)
    k = C.SHRINK_GAMES
    n = df.qb_n.fillna(0)
    rookie_prior = league_qb_yds * 0.93
    df["qb_base"] = (df.qb_passing_yards.fillna(rookie_prior) * n + rookie_prior * k) / (n + k)
    df["qb_att_base"] = (df.qb_attempts.fillna(32) * n + 32 * k) / (n + k)
    nt = df.tm_n.fillna(0).clip(upper=20)
    df["team_pass_rate"] = (df.tm_pass_rate.fillna(league_pass_rate) * nt + league_pass_rate * k) / (nt + k)
    nd = df.def_n.fillna(0).clip(upper=20)
    df["def_yds_allowed"] = (df.def_pass_yds.fillna(league_def_yds) * nd + league_def_yds * k) / (nd + k)
    df["def_pya_allowed"] = (df.def_def_pya.fillna(league_def_pya) * nd + league_def_pya * k) / (nd + k)
    # presión: % de dropbacks que la defensa rival convierte en sack / que la línea propia permite
    df["def_sack_rate"] = (df.def_sack_rate.fillna(league_sack_rate) * nd + league_sack_rate * k) / (nd + k)
    df["off_sack_rate"] = (df.tm_sack_rate.fillna(league_sack_rate) * nt + league_sack_rate * k) / (nt + k)

    # --- contexto y clima
    df["indoor"] = (df.roof.isin(INDOOR) |
                    (df.roof.isna() & df.home_team.isin(C.INDOOR_HOME_TEAMS))).astype(int)
    df["roof"] = df.roof.fillna(pd.Series(np.where(df.indoor == 1, "retráctil", "outdoors"), index=df.index))
    df["exp_margin"] = df.exp_margin.fillna(0)
    df["total_line"] = df.total_line.fillna(44.0)
    df["implied_team_pts"] = (df.total_line + df.exp_margin) / 2
    df["precip"] = 0.0
    df["snow"] = 0.0
    df["gust"] = np.nan
    add_weather_features(df)

    # --- objetivo: yardas del titular (si se lesiona la apuesta sigue viva => incluir)
    tgt = stats[stats.position == "QB"][["game_id", "player_id", "passing_yards", "attempts"]]
    tgt = tgt.rename(columns={"player_id": "qb_id", "passing_yards": "y", "attempts": "y_att"})
    df = df.merge(tgt, on=["game_id", "qb_id"], how="left")

    # --- defensa ajustada por rival: yardas permitidas POR ENCIMA de lo esperado para cada
    #     QB que enfrentó (y - qb_base). Así una defensa que solo vio suplentes no parece élite.
    hist = df[df.y.notna()][["opp", "t", "y", "qb_base"]].copy()
    hist["def_resid"] = hist.y - hist.qb_base
    hist = hist.rename(columns={"opp": "defteam"})[["defteam", "t", "def_resid"]]
    df = _ewm_asof(hist, "defteam", ["def_resid"], C.HALFLIFE_TEAM,
                   df.rename(columns={"opp": "defteam"}), "defteam", "adj_")
    df = df.rename(columns={"defteam": "opp"})
    na = df.adj_n.fillna(0).clip(upper=20)
    df["def_adj"] = df.adj_def_resid.fillna(0) * na / (na + k)      # encogido hacia 0
    df.attrs.update(league_qb_yds=league_qb_yds, league_pass_rate=league_pass_rate,
                    league_def_yds=league_def_yds)
    return df


def add_weather_features(df: pd.DataFrame) -> None:
    """Variables climáticas; en domo/techo cerrado el clima no cuenta."""
    outdoor = 1 - df["indoor"]
    wind = df["wind"].fillna(df["wind"].median() if df["wind"].notna().any() else 6)
    temp = df["temp"].fillna(60)
    df["wind_x"] = outdoor * np.clip(wind - 10, 0, None)       # viento > 10 mph
    df["cold_x"] = outdoor * np.clip(40 - temp, 0, None)        # frío < 40 °F
    df["margin_x_runrate"] = df["exp_margin"] * (df["team_pass_rate"] - 0.60)


FEATURES_V1 = ["qb_base", "qb_att_base", "team_pass_rate", "def_yds_allowed", "def_pya_allowed",
               "exp_margin", "implied_team_pts", "margin_x_runrate", "wind_x", "cold_x", "indoor",
               "is_home"]
FEATURE_SETS = {
    "v1 (actual)": FEATURES_V1,
    "v1 + defensa ajustada": FEATURES_V1 + ["def_adj"],
    "v1 + sacks rival": FEATURES_V1 + ["def_sack_rate"],
    "v1 + sacks rival + línea propia": FEATURES_V1 + ["def_sack_rate", "off_sack_rate"],
    "v1 + defensa ajustada + sacks": FEATURES_V1 + ["def_adj", "def_sack_rate", "off_sack_rate"],
    "ajustada en lugar de cruda + sacks": [f for f in FEATURES_V1 if f not in ("def_yds_allowed", "def_pya_allowed")]
                                          + ["def_adj", "def_sack_rate", "off_sack_rate"],
}
FEATURES = FEATURES_V1
