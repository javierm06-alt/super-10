# Sistema Over/Under — Yardas por pase de QB (NFL)

Proyecta las yardas por pase de cada QB titular, las compara con la línea del casino y
recomienda **OVER / UNDER / PASAR** con probabilidad, ventaja, valor esperado (EV) y stake Kelly.

```bash
pip install -r requirements.txt
export ODDS_API_KEY=xxxx          # opcional: líneas en vivo (the-odds-api.com, plan gratis)
python run.py                     # próxima semana pendiente
python run.py --week 12           # semana concreta
python backtest.py                # validación walk-forward 2022-2026
```
### Interfaz web (localhost)

```bash
python app.py                     # abre http://localhost:8000 en el navegador
```
Tarjetas por QB con proyección, rango del 80 %, línea del casino, pick OVER/UNDER/PASAR,
ventaja, stake, guion del partido, clima y los factores que más pesan. Filtros Picks / Con línea /
Todos, buscador, selector de semana, botón **+ Línea** (guarda en `lineas_manual.csv`) y una casilla
**Probar línea** en cada tarjeta que recalcula la probabilidad al instante con otra línea o cuota.

En Windows (PowerShell): `$env:ODDS_API_KEY="xxxx"`.

## Fuentes de datos

| Dato | Fuente | Notas |
|------|--------|-------|
| Estadísticas por partido (2019-hoy) | [nflverse](https://github.com/nflverse/nflverse-data) `stats_player_week_{año}.csv` | Gratis, se actualiza a diario |
| Calendario, spread, total O/U, techo, titulares, viento/temp. históricos | nflverse `games.csv` | Spread y total = contexto del partido |
| Líneas de yardas por pase de casino | [The Odds API](https://the-odds-api.com) mercado `player_pass_yds` (DraftKings, FanDuel, BetMGM, Caesars, ESPN Bet, BetRivers) | Línea de consenso (la más repetida) y mejor cuota |
| Líneas de respaldo | `lineas_manual.csv` | Copiadas de Covers, CBS, SI, SportsBettingDime, Predictem, etc. Varias filas por QB = comparar casas |
| Clima en la hora del partido | [Open-Meteo](https://open-meteo.com) (sin API key) | Temp., viento, ráfagas, lluvia, nieve promediadas en las 3 h de juego |
| Clima de respaldo | `clima_manual.csv` | |

## Cómo piensa el modelo

Regresión ridge entrenada con ~4 000 partidos de titulares (2019-2025) y solo información
**previa** a cada partido. Variables:

1. **Forma del QB**: promedio exponencial de yardas e intentos (vida media 6 partidos),
   encogido hacia la media de la liga si tiene pocos partidos (novatos/suplentes).
2. **Tendencia pase/carrera del equipo**: % de dropbacks vs acarreos de RB. Mide si el
   equipo *prefiere darle la bola a su corredor*.
3. **Defensa rival**: yardas por partido y por intento permitidas.
4. **Guion del partido** (spread y total del casino):
   - *Puntos implícitos del equipo* = (total + margen)/2 → más puntos esperados, más yardas (+5.5 yds/punto).
   - *Margen esperado* (manteniendo los puntos fijos) → el **favorito corre para gastar
     reloj** (−7 yds si es favorito por 7) y el **underdog necesita lanzar** para remontar (+7).
   - Interacción margen × tendencia de carrera: un favorito *y* equipo de carrera cae aún más.
5. **Clima**: viento > 10 mph (−2.2 yds por mph: 20 mph ≈ −22 yds), frío < 40 °F
   (−0.35 yds por °F), domo/techo cerrado (+6.6 yds). Lluvia/nieve no existen en el histórico,
   así que se aplica un factor prior: lluvia −5 %, lluvia fuerte −9 %, nieve −7 %.

La salida se convierte en probabilidad con una distribución normal (σ ≈ 73 yds) y se
compara con la probabilidad **sin vig** del casino. Se recomienda apostar solo si:
ventaja ≥ 4 pts, |proyección − línea| ≥ 8 yds y EV > 0 (umbrales en `config.py`).
Stake = ¼ de Kelly.

## Validación (walk-forward, cada año entrenado solo con años anteriores)

| Temporada | Partidos | MAE modelo | MAE promedio del QB | Cobertura rango 80 % |
|-----------|---------:|-----------:|--------------------:|---------------------:|
| 2022 | 556 | 55.4 | 56.9 | 83 % |
| 2023 | 561 | 58.8 | 60.0 | 79 % |
| 2024 | 529 | 57.8 | 59.9 | 81 % |
| 2025 | 557 | 57.0 | 59.8 | 83 % |
| 2026 (sem. 1-12) | 322 | 58.1 | 59.6 | 80 % |

El modelo mejora al promedio simple y está bien calibrado, pero las yardas por pase tienen mucho
ruido (σ ≈ 73 yds) y los casinos ya usan spread/total. **La ventaja real vendrá de
llegar antes que la línea se mueva** (clima, lesiones, titular confirmado) y de comparar casas.
nflverse no publica líneas históricas de props, así que el ROI contra el casino aún no está
medido: guarda cada semana el CSV de `salidas/` con el resultado para medirlo.

## Mejoras probadas y descartadas (`python backtest.py --comparar`)

Mismo walk-forward 2022-2026 (2 525 partidos), IC 95 % bootstrap de la diferencia de MAE:

| Variante | MAE | Dif. vs actual | IC 95 % |
|---|---:|---:|---|
| Modelo actual | 57.37 | — | — |
| + defensa ajustada por rival (yds permitidas sobre lo esperado de cada QB) | 57.41 | +0.05 | [−0.06, +0.15] |
| + % de sacks de la defensa rival | 57.39 | +0.02 | [−0.00, +0.04] |
| + sacks rival + sacks permitidos por la línea propia | 57.45 | +0.09 | [+0.03, +0.15] |
| + todas | 57.49 | +0.12 | [−0.00, +0.23] |

Ninguna mejora la proyección. Sin el spread/total del casino en el modelo sí ayudan
(58.05 → 57.89 yds de MAE, y más sacks = menos yardas), lo que indica que el mercado ya
incorpora esa información. Por eso no se usan para proyectar, pero se muestran en cada
tarjeta como contexto ("🛡️ Defensa ...").

## Archivos

- `app.py` + `web/index.html` — interfaz web local
- `run.py` — proyecciones y picks de la semana → `salidas/proyecciones_{año}_sem{NN}.csv`
- `backtest.py` — validación histórica y efecto de cada factor
- `features.py` / `model.py` / `data.py` / `config.py` — variables, modelo, fuentes, parámetros
- `lineas_manual.csv`, `clima_manual.csv` — respaldos manuales

> Herramienta estadística, no garantía. Apuesta con responsabilidad y solo donde sea legal.
