"""Sistema Over/Under de yardas por pase — proyecciones y picks para una semana.

Uso:
    python run.py                       # detecta la próxima semana
    python run.py --season 2026 --week 12
    python run.py --week 12 --solo-pendientes   # omite partidos ya jugados

Líneas de casino: The Odds API (env ODDS_API_KEY) y/o lineas_manual.csv.
Clima: Open-Meteo (sin key) y/o clima_manual.csv.
"""
from __future__ import annotations

import argparse
from pathlib import Path
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

import config as C
import data
import features as F
from model import PassYdsModel, training_rows, weather_multiplier

LABELS = {
    "qb_base": "Forma del QB", "qb_att_base": "Volumen de pases del QB",
    "team_pass_rate": "Tendencia pase/carrera del equipo", "def_yds_allowed": "Defensa rival (yds)",
    "def_pya_allowed": "Defensa rival (yds/intento)", "exp_margin": "Guion: margen esperado",
    "implied_team_pts": "Puntos implícitos del equipo", "margin_x_runrate": "Guion x tendencia de carrera",
    "wind_x": "Viento", "cold_x": "Frío", "indoor": "Techo/domo", "is_home": "Localía",
}


def detect_week(games: pd.DataFrame, season: int) -> int:
    g = games[(games.season == season)]
    pending = g[g.home_score.isna()]
    return int(pending.week.min()) if len(pending) else int(g.week.max())


def game_script_text(r) -> str:
    m = r.exp_margin
    if m <= -6.5:
        s = f"Underdog de {abs(m):.1f}: se espera que vaya perdiendo -> NECESIDAD DE LANZAR (favorece OVER)"
    elif m <= -2.5:
        s = f"Underdog de {abs(m):.1f}: guion ligeramente pasador"
    elif m < 2.5:
        s = "Partido parejo: guion neutral"
    elif m < 6.5:
        s = f"Favorito de {m:.1f}: puede apoyarse en la carrera en el 4.º cuarto"
    else:
        s = f"Favorito de {m:.1f}: si gana con ventaja correrá para gastar reloj (favorece UNDER)"
    lg = 0.60
    if r.team_pass_rate < lg - 0.03:
        s += f" | Equipo de carrera ({r.team_pass_rate:.0%} pases)"
    elif r.team_pass_rate > lg + 0.03:
        s += f" | Equipo pasador ({r.team_pass_rate:.0%} pases)"
    return s


def weather_text(r) -> str:
    if r.indoor:
        return f"Interior ({r.roof}) — clima no influye"
    parts = []
    if not pd.isna(r.get("temp")):
        parts.append(f"{r.temp:.0f}°F")
    if not pd.isna(r.get("wind_raw")):
        w = f"viento {r.wind_raw:.0f} mph"
        if not pd.isna(r.get("gust")):
            w += f" (ráfagas {r.gust:.0f})"
        parts.append(w)
    if r.get("snow") and r.snow >= 0.1:
        parts.append("NIEVE")
    elif r.get("precip") and r.precip >= 0.5:
        parts.append(f"lluvia {r.precip:.1f} mm/h")
    elif r.get("precip") and r.precip > 0:
        parts.append("lluvia ligera posible")
    if not parts:
        return "Exterior — sin pronóstico (agregar en clima_manual.csv o conexión a Open-Meteo)"
    t = ", ".join(parts)
    if not pd.isna(r.get("wind_raw")) and r.wind_raw >= 15:
        t += " -> viento fuerte castiga el pase profundo"
    if isinstance(r.get("nota_clima"), str) and r.nota_clima:
        t += f" [{r.nota_clima}]"
    return t


def defense_text(r) -> str:
    """Contexto de la defensa rival (informativo: el backtest mostró que, con spread/total del
    casino en el modelo, estas dos medidas no mejoran la proyección; ver backtest.py --comparar)."""
    adj = r.get("def_adj")
    sr = r.get("def_sack_rate")
    t = []
    if adj is not None and not pd.isna(adj):
        t.append(f"permite {adj:+.0f} yds vs lo esperado para cada QB")
    if sr is not None and not pd.isna(sr):
        nivel = "alta" if sr >= 0.078 else "baja" if sr <= 0.060 else "media"
        t.append(f"presión {nivel} ({sr:.1%} de dropbacks en sack)")
    return f"{r.opp}: " + ", ".join(t) if t else ""


def pick_primary_lines(rows: list[dict]) -> list[dict]:
    """Una tarjeta por QB. Si hay varias líneas (distintas casas o momentos), la principal es
    la más cercana a la mediana (consenso); en empate, la más reciente. Las demás van en
    `otras_lineas` para comparar casas."""
    by_qb: dict[tuple, list[dict]] = {}
    for r in rows:
        by_qb.setdefault((r["qb"], r["equipo"]), []).append(r)
    out = []
    for group in by_qb.values():
        with_line = [g for g in group if g.get("linea") is not None and not pd.isna(g.get("linea"))]
        if len(with_line) <= 1:
            main = (with_line or group)[0]
            main["otras_lineas"] = []
        else:
            med = float(np.median([g["linea"] for g in with_line]))
            main = min(with_line, key=lambda g: (abs(g["linea"] - med), -(g["_orden"] or 0)))
            main["otras_lineas"] = [
                {k: g.get(k) for k in ("linea", "over_odds", "under_odds", "casa", "fuente_linea",
                                        "p_over", "ventaja", "pick", "cuota")}
                for g in sorted(with_line, key=lambda g: g["linea"]) if g is not main]
        main["n_lineas"] = len(with_line)
        main.pop("_orden", None)
        out.append(main)
    return out


def load_all(season: int):
    """Descarga/lee nflverse y construye el dataset (lo más lento; el servidor lo cachea)."""
    games = data.load_games()
    games = games[games.season >= min(C.TRAIN_SEASONS)]
    stats = data.load_stats(sorted(set(C.TRAIN_SEASONS + [season])), season)
    games = data.apply_starter_overrides(games, stats, C.BASE_DIR / "titulares_manual.csv")
    df = F.build_dataset(stats, games)
    heads = (stats[stats.position == "QB"].dropna(subset=["headshot_url"])
             .drop_duplicates("player_id", keep="last").set_index("player_id").headshot_url.to_dict())
    return games, df, heads


def compute(season: int, week: int | None = None, solo_pendientes: bool = False,
            lineas: Path = C.BASE_DIR / "lineas_manual.csv",
            clima: Path = C.BASE_DIR / "clima_manual.csv", loaded=None):
    """Proyecciones + picks de una semana. Devuelve (DataFrame, meta)."""
    games, df, heads = loaded or load_all(season)
    week = week or detect_week(games, season)

    # Entrenar con todo lo anterior a la semana objetivo (sin fuga de información)
    t_target = season * 100 + week
    train = training_rows(df[df.t < t_target])
    m_yds = PassYdsModel().fit(train, "y")
    m_att = PassYdsModel().fit(train[train.y_att.notna()], "y_att")
    C.OUTPUT_DIR.mkdir(exist_ok=True)
    m_yds.save(C.OUTPUT_DIR / "modelo_yardas.json")

    wk = df[(df.season == season) & (df.week == week)].copy()
    if solo_pendientes:
        wk = wk[wk.y.isna()]

    # --- clima: Open-Meteo para exteriores, luego override manual
    manual_w = data.load_manual_weather(Path(clima), week)
    for c in ["wind_raw", "fuente_clima", "nota_clima"]:
        wk[c] = np.nan
    wk["fuente_clima"] = wk["fuente_clima"].astype(object)
    wk["nota_clima"] = wk["nota_clima"].astype(object)
    cache = {}
    for i, r in wk.iterrows():
        if r.indoor:
            continue
        key = r.home_team
        w = manual_w.get(key)
        if w is None and pd.isna(r.y):
            if key not in cache:
                cache[key] = data.fetch_weather(r.home_team, r.stadium, r.gameday, r.gametime)
            w = cache[key]
        if w is None and not pd.isna(r.wind):        # partido jugado: dato real de nflverse
            w = {"temp": r.temp, "wind": r.wind, "fuente_clima": "nflverse"}
        if w:
            for k in ["temp", "wind", "gust", "precip", "snow", "fuente_clima", "nota_clima"]:
                if k in w and not pd.isna(w[k]):
                    wk.at[i, k] = w[k]
            wk.at[i, "wind_raw"] = w.get("wind")
    F.add_weather_features(wk)

    wk["proj_att"] = m_att.predict(wk)
    wk["proj_raw"] = m_yds.predict(wk)
    wk["weather_mult"] = [weather_multiplier(p, s) for p, s in zip(wk.precip, wk.snow)]
    wk["proj"] = wk.proj_raw * wk.weather_mult
    wk["sigma"] = [m_yds.sigma(p) for p in wk.proj]
    wk["qb_key"] = wk.qb_name.map(data.norm_name)

    # --- líneas de casino
    start = datetime.strptime(wk.gameday.min(), "%Y-%m-%d") - timedelta(days=1)
    end = datetime.strptime(wk.gameday.max(), "%Y-%m-%d") + timedelta(days=2)
    try:
        api = data.fetch_odds_api_lines(start, end)
    except Exception as e:
        print(f"  The Odds API no disponible: {e}")
        api = pd.DataFrame()
    n_api = len(api)
    manual = data.load_manual_lines(Path(lineas), week)
    frames = [x for x in (api, manual) if len(x)]
    lines = (pd.concat(frames, ignore_index=True) if frames else
             pd.DataFrame(columns=["qb_key", "line", "over_odds", "under_odds", "books", "fuente"]))
    lines = lines.reset_index(drop=True)
    lines["orden"] = lines.index                     # orden de llegada: mayor = más reciente
    out = wk.merge(lines.drop(columns=["qb_name"], errors="ignore"), on="qb_key", how="left")

    rows = []
    for _, r in out.iterrows():
        rec = {"semana": week, "partido": f"{r.team} vs {r.opp}" if r.is_home else f"{r.team} @ {r.opp}",
               "qb": r.qb_name, "equipo": r.team, "proyeccion": round(r.proj, 1),
               "rango_80": f"{r.proj - 1.2816 * r.sigma:.0f}-{r.proj + 1.2816 * r.sigma:.0f}",
               "intentos_proy": round(r.proj_att, 1), "spread_equipo": -r.exp_margin,
               "total": r.total_line, "guion": game_script_text(r), "clima": weather_text(r),
               "linea": r.get("line"), "casa": r.get("books"), "fuente_linea": r.get("fuente"),
               "resultado_real": r.y, "sigma": round(r.sigma, 1), "dia": r.gameday,
               "hora_et": r.gametime, "estadio": r.stadium, "techo": r.roof,
               "foto": heads.get(r.qb_id), "over_odds": r.get("over_odds"),
               "under_odds": r.get("under_odds"), "defensa": defense_text(r)}
        contrib = m_yds.contributions(r)
        top = sorted(contrib.items(), key=lambda kv: -abs(kv[1]))[:4]
        rec["factores"] = "; ".join(f"{LABELS[k]} {v:+.0f}" for k, v in top)
        rec["factores_lista"] = [[LABELS[k], round(v, 1)] for k, v in top]
        if r.weather_mult < 1:
            rec["factores"] += f"; Lluvia/nieve {r.proj - r.proj_raw:+.0f}"
        if not pd.isna(r.get("line")):
            p_over = m_yds.p_over(r.proj, r.line)
            po_imp, pu_imp = data.american_to_prob(r.over_odds), data.american_to_prob(r.under_odds)
            po_fair = po_imp / (po_imp + pu_imp)
            edge_o, edge_u = p_over - po_fair, (1 - p_over) - (1 - po_fair)
            side, edge, odds, p = (("OVER", edge_o, r.over_odds, p_over) if edge_o > edge_u
                                   else ("UNDER", edge_u, r.under_odds, 1 - p_over))
            dec = data.american_to_decimal(odds)
            ev = p * (dec - 1) - (1 - p)
            kelly = max(0.0, (p * dec - 1) / (dec - 1)) * C.KELLY_FRACTION
            ok = edge >= C.EDGE_MIN and abs(r.proj - r.line) >= C.YARDS_MIN and ev > 0
            rec.update({"p_over": round(p_over, 3), "p_over_casino_sin_vig": round(po_fair, 3),
                        "pick": side if ok else "PASAR", "lado_mejor": side, "ventaja": round(edge, 3),
                        "ev_por_unidad": round(ev, 3), "stake_kelly_%": round(100 * kelly, 2) if ok else 0,
                        "cuota": int(odds)})
            if not pd.isna(r.y):
                rec["acierto"] = ("OVER" if r.y > r.line else "UNDER") == side
        rec["_orden"] = r.get("orden")
        rows.append(rec)
    rows = pick_primary_lines(rows)

    res = pd.DataFrame(rows)
    for c in ["p_over", "p_over_casino_sin_vig", "pick", "lado_mejor", "ventaja",
              "ev_por_unidad", "stake_kelly_%", "cuota", "acierto"]:
        if c not in res:
            res[c] = None                      # semana sin líneas de casino
    res = res.sort_values(["ventaja", "proyeccion"], ascending=False, na_position="last")
    meta = {"season": season, "week": week, "n_train": len(train),
            "sigma_240": round(m_yds.sigma(240), 1), "lineas_api": n_api,
            "edge_min": C.EDGE_MIN, "yards_min": C.YARDS_MIN, "kelly": C.KELLY_FRACTION,
            "semanas": sorted(int(w) for w in games[games.season == season].week.unique())}
    return res, meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--week", type=int)
    ap.add_argument("--solo-pendientes", action="store_true")
    ap.add_argument("--lineas", default=str(C.BASE_DIR / "lineas_manual.csv"))
    ap.add_argument("--clima", default=str(C.BASE_DIR / "clima_manual.csv"))
    args = ap.parse_args()

    print("Descargando/cargando datos nflverse ...")
    res, meta = compute(args.season, args.week, args.solo_pendientes, args.lineas, args.clima)
    week = meta["week"]
    path = C.OUTPUT_DIR / f"proyecciones_{args.season}_sem{week:02d}.csv"
    csv_df = res.drop(columns=["factores_lista", "foto"]).copy()
    csv_df["otras_lineas"] = [", ".join(f"{o['linea']} ({o.get('casa') or '?'})" for o in ol) for ol in res.otras_lineas]
    csv_df.to_csv(path, index=False)

    print(f"\n=== Semana {week} / {args.season} — modelo entrenado con {meta['n_train']} partidos de titulares ===")
    print(f"Error típico (sigma) ≈ {meta['sigma_240']:.0f} yds para una proyección de 240\n")
    show = res[["partido", "qb", "proyeccion", "rango_80", "intentos_proy", "linea", "cuota",
                "p_over", "ventaja", "pick", "stake_kelly_%"]] if "pick" in res else res
    with pd.option_context("display.width", 220, "display.max_columns", 30):
        print(show.to_string(index=False))
    print("\nDetalle de contexto (guion + clima + factores):")
    for _, r in res.iterrows():
        print(f"\n· {r.qb} ({r.partido}) — proyección {r.proyeccion} yds"
              + (f" vs línea {r.linea} -> {r.pick}" if not pd.isna(r.get('linea')) else ""))
        print(f"   Guion : {r.guion}")
        print(f"   Clima : {r.clima}")
        print(f"   Peso  : {r.factores}")
    print(f"\nCSV guardado en {path}")


if __name__ == "__main__":
    main()
