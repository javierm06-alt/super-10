"""Validación walk-forward: para cada temporada se entrena SOLO con temporadas anteriores
y se mide el error de proyección frente al resultado real.

    python backtest.py            # temporadas 2022-2026
"""
import numpy as np
import pandas as pd

import config as C
import data
import features as F
from model import PassYdsModel, training_rows


def main(test_seasons=(2022, 2023, 2024, 2025, 2026)):
    games = data.load_games()
    games = games[games.season >= min(C.TRAIN_SEASONS)]
    stats = data.load_stats(sorted(set(C.TRAIN_SEASONS + [2026])), 2026)
    df = F.build_dataset(stats, games)
    rows, preds = [], []
    for s in test_seasons:
        tr = training_rows(df[df.season < s])
        te = training_rows(df[df.season == s]).copy()
        if te.empty:
            continue
        m = PassYdsModel().fit(tr)
        te["proj"] = m.predict(te)
        te["sigma"] = [m.sigma(p) for p in te.proj]
        e, b = te.y - te.proj, te.y - te.qb_base
        z = (te.y - te.proj) / te.sigma
        rows.append({"temporada": s, "n": len(te), "MAE_modelo": e.abs().mean(),
                     "MAE_promedio_QB": b.abs().mean(), "RMSE_modelo": np.sqrt((e ** 2).mean()),
                     "sesgo": e.mean(), "cobertura_80%": (z.abs() <= 1.2816).mean()})
        preds.append(te)
    res = pd.DataFrame(rows).round(3)
    print(res.to_string(index=False))

    allp = pd.concat(preds)
    m = PassYdsModel().fit(training_rows(df[df.season < 2026]))
    print("\nCoeficientes (yardas por unidad, modelo entrenado 2019-2025):")
    for k, v in m.raw_coefs().items():
        print(f"  {k:20s} {v:+8.3f}")
    print("\nEfecto del contexto en yardas (mismo QB, mismos puntos implícitos):")
    c = m.raw_coefs()
    print(f"  Favorito por 7 vs pick'em          : {7 * c['exp_margin'] + 7 * (0.6 - 0.6) * c['margin_x_runrate']:+.1f} yds")
    print(f"  Favorito por 7 y equipo de carrera : {7 * c['exp_margin'] + 7 * (0.54 - 0.60) * c['margin_x_runrate']:+.1f} yds")
    print(f"  +3 puntos implícitos del equipo    : {3 * c['implied_team_pts']:+.1f} yds")
    print(f"  Viento 20 mph (vs <=10)            : {10 * c['wind_x']:+.1f} yds")
    print(f"  Temperatura 20°F (vs >=40)         : {20 * c['cold_x']:+.1f} yds")
    print(f"  Domo/techo cerrado                 : {c['indoor']:+.1f} yds")
    allp.to_csv(C.OUTPUT_DIR / "backtest_predicciones.csv", index=False)


def comparar(test_seasons=(2022, 2023, 2024, 2025, 2026)):
    """Compara conjuntos de variables (features.FEATURE_SETS) con el mismo walk-forward e
    incluye un IC 95 % bootstrap de la diferencia de MAE contra el modelo actual."""
    games = data.load_games()
    games = games[games.season >= min(C.TRAIN_SEASONS)]
    stats = data.load_stats(sorted(set(C.TRAIN_SEASONS + [2026])), 2026)
    df = F.build_dataset(stats, games)
    errs, rows = {}, []
    for name, feats in F.FEATURE_SETS.items():
        e_all, row = [], {"modelo": name}
        for s in test_seasons:
            te = training_rows(df[df.season == s])
            m = PassYdsModel(features=feats).fit(training_rows(df[df.season < s]))
            e = (te.y - m.predict(te)).abs()
            row[str(s)] = e.mean()
            e_all.append(e)
        errs[name] = pd.concat(e_all).to_numpy()
        row["MAE total"] = errs[name].mean()
        rows.append(row)
    base = errs["v1 (actual)"]
    rng = np.random.default_rng(0)
    for row in rows:
        d = errs[row["modelo"]] - base
        bs = [rng.choice(d, len(d)).mean() for _ in range(1000)]
        row["dif vs v1"] = d.mean()
        row["IC95 dif"] = f"[{np.percentile(bs, 2.5):+.2f}, {np.percentile(bs, 97.5):+.2f}]"
    print(pd.DataFrame(rows).round(2).to_string(index=False))
    print("\nUna variable nueva solo se adopta si el IC95 de la diferencia queda por debajo de 0.")


if __name__ == "__main__":
    import sys
    C.OUTPUT_DIR.mkdir(exist_ok=True)
    comparar() if "--comparar" in sys.argv else main()
