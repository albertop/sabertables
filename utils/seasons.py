"""
Las tres fechas que acotan TODA la extraccion. Un solo sitio.

    MIN_SEASON            1910  suelo general
    MIN_PER_PITCH_SEASON  1989  suelo de lo que necesita datos lanzamiento a lanzamiento
    MAX_SEASON            2025  techo, comun a todo

POR QUE EXISTE ESTE FICHERO. Antes cada consulta decidia su propio rango, y de
tres maneras distintas: unas derivaban el suelo de la base con
`>= (SELECT MIN(season) FROM dbo.retroGamesReg)`, otras llevaban un `>= 1989`
escrito a mano, y las de swing/take sacaban la temporada de `YEAR(game_date)`
**sin ninguna cota**. De ahi salieron dos problemas reales:

- `breakeven_points.parquet` traia 302 filas de 2026, la temporada EN CURSO, solo
  en `swing_take_zone`. Statcast publica en vivo; Retrosheet publica al cerrar el
  anio. Asi que la temporada a medias entraba por una sola puerta y se presentaba
  en la tabla igual que un anio entero, sin ninguna marca.
- El pitagorico llegaba a 1901 mientras el resto empezaba en 1910, sin que
  ningun sitio dijera que eso era a proposito.

Derivar el suelo de la base parecia elegante y era fragil: el rango publicado
cambiaba solo si alguien cargaba temporadas nuevas, sin tocar una linea de
codigo y sin que nadie se enterara.

COMO SE CAMBIA. Por variable de entorno (`.env`) o por argumento de linea de
comandos en los scripts que lo aceptan. Subir el techo cada invierno deberia ser
UN cambio, no una busqueda por el repositorio.

    MAX_SEASON=2026

POR QUE HAY DOS SUELOS. Retrosheet publica los eventos jugada a jugada desde
1910, pero el detalle de cada lanzamiento --el conteo, la zona-- no existe hasta
1989. Todo lo que necesita conteo (RE288, robo por conteo, swing/take) arranca
ahi. Mezclar los dos suelos daria tablas con dos decadas de celdas vacias que
parecen ausencia de juego y son ausencia de dato.
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

# El .env se carga AQUI, antes de leer las variables. Antes solo lo cargaba
# utils/db.py, pero run_all.py importa este modulo antes que db, asi que
# os.getenv no veia el .env y MAX_SEASON caia al valor por defecto del codigo.
# Con MAX_SEASON=2026 en el .env el pipeline imprimia "1910-2025" y lo habria
# procesado todo con el techo viejo. load_dotenv no pisa variables que ya
# existan en el entorno, asi que cargarlo dos veces (aqui y en db) es inocuo.
try:  # python-dotenv es opcional: sin el se usan las variables del entorno.
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:  # pragma: no cover
    pass

# Valores por defecto del codigo, con nombre para que los tests puedan fijarlos
# sin depender de lo que diga el .env de la maquina.
# 1910: primera temporada con eventos jugada a jugada en Retrosheet.
DEFECTO_MIN_SEASON = 1910
# 1989: primera temporada con detalle de lanzamiento (conteo y zona).
DEFECTO_MIN_PER_PITCH_SEASON = 1989
# 2025: ultima temporada CERRADA. No subir hasta que la fuente publique el anio
# completo, o volveran a colarse temporadas a medias. Lo que manda es el .env.
DEFECTO_MAX_SEASON = 2025

MIN_SEASON = int(os.getenv("MIN_SEASON", str(DEFECTO_MIN_SEASON)))
MIN_PER_PITCH_SEASON = int(os.getenv("MIN_PER_PITCH_SEASON", str(DEFECTO_MIN_PER_PITCH_SEASON)))
MAX_SEASON = int(os.getenv("MAX_SEASON", str(DEFECTO_MAX_SEASON)))


class RangoDeTemporadasInvalido(ValueError):
    """Los tres valores no forman un rango con sentido."""


def validar(minimo: int | None = None, per_pitch: int | None = None,
            maximo: int | None = None) -> None:
    """
    Se llama al arrancar cada script. Un rango invertido no da error por si
    solo: da parquets vacios, y un parquet vacio deja la tabla en blanco en la
    web sin que nada falle.
    """
    lo = MIN_SEASON if minimo is None else minimo
    pp = MIN_PER_PITCH_SEASON if per_pitch is None else per_pitch
    hi = MAX_SEASON if maximo is None else maximo

    if not lo <= pp:
        raise RangoDeTemporadasInvalido(
            f"MIN_SEASON ({lo}) no puede ser posterior a MIN_PER_PITCH_SEASON ({pp})"
        )
    if not pp <= hi:
        raise RangoDeTemporadasInvalido(
            f"MIN_PER_PITCH_SEASON ({pp}) no puede ser posterior a MAX_SEASON ({hi}): "
            "no quedaria ni una temporada con datos de lanzamiento"
        )


def rango(por_lanzamiento: bool = False) -> tuple[int, int]:
    """(suelo, techo) para este tipo de dato."""
    return (MIN_PER_PITCH_SEASON if por_lanzamiento else MIN_SEASON), MAX_SEASON


# Aqui vivia predicado_sql(), que devolvia el trozo de SQL con el rango puesto.
# Nunca llego a usarla nadie: las consultas llevan marcadores {SEASON_MIN} que
# resuelve _resolver_temporadas() en extract_re_data. Se borra en vez de
# probarla; el historial la tiene si algun dia hace falta.


def recortar(
    df: pd.DataFrame,
    columna: str = "season",
    por_lanzamiento: bool = False,
) -> tuple[pd.DataFrame, int]:
    """
    Aplica el rango a un DataFrame ya cargado y devuelve (df, filas_descartadas).

    Se aplica ADEMAS del filtro en SQL, no en su lugar. El de SQL esta por no
    traerse un siglo de filas para tirarlas; este es la garantia. Una vista que
    se rehaga sin la cota, o una consulta nueva que se olvide de ponerla, se
    topan igual con esto.
    """
    if columna not in df.columns:
        return df, 0

    lo, hi = rango(por_lanzamiento)
    dentro = df[columna].between(lo, hi)
    descartadas = int((~dentro).sum())
    return (df if descartadas == 0 else df.loc[dentro].copy()), descartadas
