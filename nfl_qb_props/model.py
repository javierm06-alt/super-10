"""Modelo de regresión (ridge) para yardas por pase + distribución para P(over)."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

import config as C
from features import FEATURES


def norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


@dataclass
class PassYdsModel:
    features: list[str] = field(default_factory=lambda: list(FEATURES))
    alpha: float = 5.0
    coef: np.ndarray | None = None
    mu: np.ndarray | None = None
    sd: np.ndarray | None = None
    resid_sd_a: float = 50.0     # sd(proyección) = a + b * proyección
    resid_sd_b: float = 0.1

    def _X(self, df):
        return df[self.features].astype(float).to_numpy()

    def fit(self, df: pd.DataFrame, target: str = "y") -> "PassYdsModel":
        X = self._X(df)
        y = df[target].to_numpy(float)
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-9
        Z = np.column_stack([np.ones(len(X)), (X - self.mu) / self.sd])
        reg = self.alpha * np.eye(Z.shape[1]); reg[0, 0] = 0
        self.coef = np.linalg.solve(Z.T @ Z + reg, Z.T @ y)
        # heterocedasticidad: el error crece con la proyección
        pred = Z @ self.coef
        abs_res = np.abs(y - pred) * math.sqrt(math.pi / 2)   # E|e| -> sd normal
        A = np.column_stack([np.ones(len(pred)), pred])
        self.resid_sd_a, self.resid_sd_b = np.linalg.lstsq(A, abs_res, rcond=None)[0]
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        Z = np.column_stack([np.ones(len(df)), (self._X(df) - self.mu) / self.sd])
        return Z @ self.coef

    def contributions(self, row: pd.Series) -> dict[str, float]:
        """Yardas que aporta cada variable vs. un partido promedio."""
        x = row[self.features].astype(float).to_numpy()
        return {f: float(c * (v - m) / s) for f, c, v, m, s in
                zip(self.features, self.coef[1:], x, self.mu, self.sd)}

    def sigma(self, proj: float) -> float:
        return max(45.0, self.resid_sd_a + self.resid_sd_b * proj)

    def p_over(self, proj: float, line: float) -> float:
        return 1 - norm_cdf((line - proj) / self.sigma(proj))

    def raw_coefs(self) -> dict[str, float]:
        """Coeficientes en unidades originales (yardas por unidad de variable)."""
        return {f: float(c / s) for f, c, s in zip(self.features, self.coef[1:], self.sd)}

    def save(self, path):
        json.dump({"features": self.features, "alpha": self.alpha, "coef": self.coef.tolist(),
                   "mu": self.mu.tolist(), "sd": self.sd.tolist(),
                   "resid_sd_a": self.resid_sd_a, "resid_sd_b": self.resid_sd_b},
                  open(path, "w"), indent=2)

    @classmethod
    def load(cls, path):
        d = json.load(open(path))
        m = cls(features=d["features"], alpha=d["alpha"])
        m.coef, m.mu, m.sd = (np.array(d[k]) for k in ("coef", "mu", "sd"))
        m.resid_sd_a, m.resid_sd_b = d["resid_sd_a"], d["resid_sd_b"]
        return m


def weather_multiplier(precip: float, snow: float) -> float:
    """Lluvia/nieve: no existe histórico en nflverse, se aplica un prior multiplicativo."""
    f = 1.0
    if snow and snow >= 0.1:
        f *= C.SNOW_FACTOR
    elif precip and precip >= 2.5:
        f *= C.PRECIP_HEAVY_FACTOR
    elif precip and precip >= 0.5:
        f *= C.PRECIP_RAIN_FACTOR
    return f


def training_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Titulares con historial y resultado conocido (excluye novatos sin partidos previos
    para no sesgar coeficientes; a ellos se les aplica el prior de novato)."""
    return df[df.y.notna() & (df.qb_n.fillna(0) >= 1) & df.total_line.notna()]
