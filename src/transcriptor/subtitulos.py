"""Escritura y lectura de subtítulos en formato .sub (SubViewer 2.0).

SubViewer 2.0 es un formato .sub de texto con tiempos, que reproductores como
VLC o MPV cargan como subtítulos. Cada entrada tiene esta forma:

    00:01:02.50,00:01:05.80
    Texto del subtítulo

Los tiempos usan centésimas de segundo. Un salto de línea dentro del texto se
escribe como [br].
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

DURACION_MINIMA = 0.01  # segundos

ENCABEZADO = """\
[INFORMATION]
[TITLE]{titulo}
[AUTHOR]transcribir (faster-whisper {modelo})
[SOURCE]{origen}
[PRG]
[FILEPATH]
[DELAY]0
[CD TRACK]0
[COMMENT]Idioma: {idioma}
[END INFORMATION]
[SUBTITLE]
[COLF]&HFFFFFF,[STYLE]bd,[SIZE]18,[FONT]Arial
"""

_PATRON_TIEMPOS = re.compile(
    r"^(\d{2}):(\d{2}):(\d{2})\.(\d{2}),(\d{2}):(\d{2}):(\d{2})\.(\d{2})$"
)


@dataclass
class Entrada:
    inicio: float
    fin: float
    texto: str


def formato_tiempo(segundos: float) -> str:
    """3661.257 -> '01:01:01.26' (horas:minutos:segundos.centésimas)."""
    centesimas = int(round(max(0.0, segundos) * 100))
    horas, resto = divmod(centesimas, 360_000)
    minutos, resto = divmod(resto, 6_000)
    segs, cent = divmod(resto, 100)
    return f"{horas:02d}:{minutos:02d}:{segs:02d}.{cent:02d}"


def _segundos(h: str, m: str, s: str, c: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(c) / 100


class EscritorSub:
    """Escribe el .sub de forma incremental y segura.

    - Cada entrada se escribe y se envía a disco de inmediato: no se
      acumulan segmentos en memoria.
    - Se escribe en un archivo temporal en el mismo directorio y solo al
      terminar bien se renombra al nombre final. Si la transcripción falla,
      un .sub anterior no queda dañado.
    - Los tiempos se corrigen para que siempre sean válidos y crecientes.
    """

    def __init__(self, destino: Path, *, titulo: str, origen: str, modelo: str, idioma: str):
        self.destino = destino
        self.temporal = destino.with_name(f".{destino.name}.parcial")
        self._archivo = self.temporal.open("w", encoding="utf-8", newline="\n")
        self._archivo.write(
            ENCABEZADO.format(titulo=titulo, origen=origen, modelo=modelo, idioma=idioma)
        )
        self._ultimo_fin = 0.0
        self.entradas = 0

    def escribir(self, inicio: float, fin: float, texto: str) -> None:
        texto = " ".join(texto.split())
        if not texto:
            return
        inicio = max(inicio, self._ultimo_fin)
        # Al redondear a centésimas el fin debe seguir siendo mayor que el inicio
        fin = max(fin, inicio + DURACION_MINIMA)
        self._archivo.write(f"\n{formato_tiempo(inicio)},{formato_tiempo(fin)}\n{texto}\n")
        self._archivo.flush()
        self._ultimo_fin = fin
        self.entradas += 1

    def confirmar(self, propietario_de: Path | None = None) -> None:
        """Cierra el temporal y lo renombra al nombre definitivo."""
        self._archivo.close()
        os.replace(self.temporal, self.destino)
        if propietario_de is not None:
            _copiar_propietario(propietario_de, self.destino)

    def descartar(self) -> None:
        self._archivo.close()
        self.temporal.unlink(missing_ok=True)


def _copiar_propietario(origen: Path, destino: Path) -> None:
    """Deja el .sub con el mismo dueño que el archivo original.

    El contenedor corre como root; sin esto, en Linux el .sub quedaría en el
    host como propiedad de root y el usuario no podría borrarlo ni editarlo.
    """
    try:
        info = origen.stat()
        os.chown(destino, info.st_uid, info.st_gid)
    except (PermissionError, OSError):
        pass


def leer_sub(ruta: Path) -> list[Entrada]:
    """Lee un .sub SubViewer 2.0 y retorna sus entradas."""
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    entradas: list[Entrada] = []
    i = 0
    while i < len(lineas):
        coincidencia = _PATRON_TIEMPOS.match(lineas[i].strip())
        if coincidencia:
            g = coincidencia.groups()
            texto = lineas[i + 1].strip() if i + 1 < len(lineas) else ""
            entradas.append(Entrada(_segundos(*g[:4]), _segundos(*g[4:]), texto))
            i += 2
        else:
            i += 1
    return entradas


def problemas_de_tiempos(entradas: list[Entrada]) -> list[str]:
    """Lista los problemas de tiempos encontrados (vacía si todo está bien)."""
    problemas = []
    anterior_fin = 0.0
    for n, e in enumerate(entradas, start=1):
        if e.fin <= e.inicio:
            problemas.append(f"entrada {n}: fin ({e.fin}) no es mayor que inicio ({e.inicio})")
        if e.inicio < anterior_fin:
            problemas.append(f"entrada {n}: empieza ({e.inicio}) antes de que termine la anterior ({anterior_fin})")
        if not e.texto:
            problemas.append(f"entrada {n}: texto vacío")
        anterior_fin = e.fin
    return problemas
