"""Comando `validar`: pruebas de punta a punta con archivos de varias duraciones.

A partir de un archivo de muestra con voz en español genera:

    corto   la muestra tal cual (mantiene su extensión, .mp4 o .mp3)
    medio   la muestra repetida hasta N minutos (por defecto 10), en .mp3
    largo   la muestra repetida hasta M minutos (por defecto 60), en .mp3

y para cada uno ejecuta `transcribir`, mide el pico de memoria del proceso y
verifica que:

    - el .sub se cree en el mismo directorio y con el mismo nombre,
    - la transcripción no quede vacía,
    - los tiempos sean válidos y estén ordenados,
    - una segunda ejecución sin -f detecte el .sub existente y no lo toque,
    - la memoria no crezca proporcionalmente con la duración.

Uso (dentro del contenedor):
    validar /media/muestra.mp4
    validar /media/muestra.mp3 --medio-min 10 --largo-min 180

El reporte queda en <directorio de la muestra>/validacion/REPORTE.md
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from transcriptor.audio import duracion_segundos
from transcriptor.subtitulos import formato_tiempo, leer_sub, problemas_de_tiempos

# Crecimiento máximo aceptado de memoria por cada hora adicional de audio.
# Cargar el audio completo en memoria añadiría más de 500 MB por hora
# (PCM + espectrograma), así que 100 MB/h separa con claridad los dos casos.
LIMITE_MB_POR_HORA = 100


@dataclass
class Caso:
    nombre: str
    archivo: Path
    duracion: float = 0.0
    codigo: int | None = None
    segundos: float = 0.0
    pico_mb: float | None = None
    entradas: int = 0
    chequeos: dict[str, bool] = field(default_factory=dict)
    detalle: list[str] = field(default_factory=list)
    muestra_texto: list[str] = field(default_factory=list)

    @property
    def aprobado(self) -> bool:
        return bool(self.chequeos) and all(self.chequeos.values())


def _ffmpeg_repetir(origen: Path, destino: Path, minutos: float) -> None:
    """Repite el audio de la muestra hasta la duración indicada (mp3 mono 16 kHz)."""
    comando = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-stream_loop", "-1", "-i", str(origen),
        "-t", str(int(minutos * 60)),
        "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
        str(destino),
    ]
    subprocess.run(comando, check=True)


def _mismo_dueno(origen: Path, *destinos: Path) -> None:
    """Los archivos de prueba quedan con el dueño de la muestra, no como root."""
    info = origen.stat()
    for destino in destinos:
        try:
            shutil.chown(destino, info.st_uid, info.st_gid)
        except (PermissionError, OSError, LookupError):
            pass


def _hash(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def _ejecutar_midiendo(comando: list[str], entrada_estandar=None) -> tuple[int, float, float | None, str]:
    """Ejecuta el comando y retorna (código, segundos, pico de memoria en MB, salida).

    El pico de memoria es el máximo de memoria residente (ru_maxrss) que el
    sistema operativo registra para el proceso hijo al terminar.
    """
    with tempfile.TemporaryFile("w+") as log:
        inicio = time.monotonic()
        proceso = subprocess.Popen(comando, stdin=entrada_estandar, stdout=log, stderr=subprocess.STDOUT, text=True)
        _, estado, uso = os.wait4(proceso.pid, 0)
        proceso.returncode = os.waitstatus_to_exitcode(estado)
        segundos = time.monotonic() - inicio
        log.seek(0)
        salida = log.read()
    return proceso.returncode, segundos, uso.ru_maxrss / 1024, salida


def _probar(caso: Caso, opciones_transcribir: list[str]) -> None:
    sub = caso.archivo.with_suffix(".sub")
    sub.unlink(missing_ok=True)
    caso.duracion = duracion_segundos(caso.archivo) or 0.0

    print(f"\n== {caso.nombre}: {caso.archivo.name} ({formato_tiempo(caso.duracion)[:8]})", flush=True)
    codigo, segundos, pico, log = _ejecutar_midiendo(
        ["transcribir", "-f", *opciones_transcribir, str(caso.archivo)]
    )
    caso.codigo, caso.segundos, caso.pico_mb = codigo, segundos, pico
    print(log.strip(), flush=True)

    caso.chequeos["termina sin error"] = codigo == 0
    caso.chequeos[".sub en el mismo directorio y nombre"] = sub.is_file()
    if not sub.is_file():
        return

    entradas = leer_sub(sub)
    caso.entradas = len(entradas)
    caso.muestra_texto = [f"{formato_tiempo(e.inicio)} -> {formato_tiempo(e.fin)}  {e.texto}" for e in entradas[:3]]
    caso.chequeos["transcripción no vacía"] = len(entradas) > 0
    problemas = problemas_de_tiempos(entradas)
    if entradas and caso.duracion and entradas[-1].fin > caso.duracion + 1:
        problemas.append(f"el último subtítulo termina después del final del audio ({entradas[-1].fin:.2f} s)")
    caso.chequeos["tiempos válidos y ordenados"] = not problemas
    caso.detalle.extend(problemas[:5])

    # Segunda ejecución sin -f y sin terminal: debe avisar y no tocar el .sub
    antes = _hash(sub)
    codigo2, _, _, log2 = _ejecutar_midiendo(
        ["transcribir", *opciones_transcribir, str(caso.archivo)], entrada_estandar=subprocess.DEVNULL
    )
    caso.chequeos["2.a ejecución detecta el .sub existente"] = (
        codigo2 != 0 and "ya existe" in log2 and _hash(sub) == antes
    )


def _reporte(casos: list[Caso], muestra: Path, opciones: list[str], crecimiento: float | None) -> str:
    lineas = [
        "# Reporte de validación",
        "",
        f"- Fecha: {datetime.now():%Y-%m-%d %H:%M}",
        f"- Muestra: `{muestra.name}`",
        f"- Opciones de transcribir: `{' '.join(opciones) or '(por defecto)'}`",
        "",
        "| Caso | Archivo | Duración | Tiempo de proceso | Velocidad | Pico de memoria | Subtítulos | Resultado |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in casos:
        velocidad = f"{c.duracion / c.segundos:.1f}x" if c.segundos else "-"
        pico = f"{c.pico_mb:.0f} MB" if c.pico_mb else "-"
        lineas.append(
            f"| {c.nombre} | `{c.archivo.name}` | {formato_tiempo(c.duracion)[:8]} | "
            f"{formato_tiempo(c.segundos)[:8]} | {velocidad} | {pico} | {c.entradas} | "
            f"{'OK' if c.aprobado else 'FALLA'} |"
        )
    lineas += ["", "## Chequeos", ""]
    for c in casos:
        lineas.append(f"**{c.nombre}**")
        lineas += [f"- [{'x' if ok else ' '}] {nombre}" for nombre, ok in c.chequeos.items()]
        lineas += [f"  - {d}" for d in c.detalle]
        if c.muestra_texto:
            lineas += ["", "```text", *c.muestra_texto, "```"]
        lineas.append("")
    lineas += ["## Memoria frente a duración", ""]
    if crecimiento is None:
        lineas.append("No se calculó: se necesitan los casos medio y largo.")
    else:
        estado = "OK" if crecimiento <= LIMITE_MB_POR_HORA else "FALLA"
        lineas.append(
            f"Crecimiento del pico de memoria entre el caso medio y el largo: "
            f"**{crecimiento:.0f} MB por hora de audio** (límite {LIMITE_MB_POR_HORA} MB/h): {estado}."
        )
    return "\n".join(lineas) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="validar", description=__doc__.split("\n\n")[0])
    parser.add_argument("muestra", type=Path, help="archivo .mp4 o .mp3 con voz (idealmente en español)")
    parser.add_argument("--medio-min", type=float, default=10, help="duración del caso medio (min)")
    parser.add_argument("--largo-min", type=float, default=60, help="duración del caso largo (min)")
    parser.add_argument("--solo-corto", action="store_true", help="prueba rápida solo con la muestra")
    parser.epilog = "Opciones extra para transcribir van al final, después de --  (ej: -- -m medium)"
    argv = list(sys.argv[1:] if argv is None else argv)
    # Lo que va después de "--" se pasa tal cual al comando transcribir
    opciones: list[str] = []
    if "--" in argv:
        corte = argv.index("--")
        argv, opciones = argv[:corte], argv[corte + 1:]
    args = parser.parse_args(argv)

    muestra = args.muestra.resolve()
    if not muestra.is_file() or muestra.suffix.lower() not in {".mp4", ".mp3"}:
        print(f"Error: la muestra debe ser un archivo .mp4 o .mp3 existente: {muestra}", file=sys.stderr)
        return 2

    carpeta = muestra.parent / "validacion"
    carpeta.mkdir(exist_ok=True)
    corto = carpeta / f"corto{muestra.suffix.lower()}"
    shutil.copyfile(muestra, corto)
    casos = [Caso("corto", corto)]
    if not args.solo_corto:
        print("Generando archivos de prueba con ffmpeg...", flush=True)
        medio, largo = carpeta / "medio.mp3", carpeta / "largo.mp3"
        _ffmpeg_repetir(muestra, medio, args.medio_min)
        _ffmpeg_repetir(muestra, largo, args.largo_min)
        casos += [Caso("medio", medio), Caso("largo", largo)]

    _mismo_dueno(muestra, carpeta, *(c.archivo for c in casos))

    for caso in casos:
        _probar(caso, opciones)

    # La memoria crece mientras se llena el primer bloque (10 min por defecto)
    # y después debe mantenerse. Por eso se compara el caso medio con el largo.
    crecimiento = None
    if len(casos) == 3 and casos[1].pico_mb and casos[2].pico_mb and casos[2].duracion > casos[1].duracion:
        medio, largo = casos[1], casos[2]
        crecimiento = max(0.0, largo.pico_mb - medio.pico_mb) / ((largo.duracion - medio.duracion) / 3600)
        for c in (medio, largo):
            c.chequeos["memoria acotada"] = crecimiento <= LIMITE_MB_POR_HORA

    reporte = _reporte(casos, muestra, opciones, crecimiento)
    ruta_reporte = carpeta / "REPORTE.md"
    ruta_reporte.write_text(reporte, encoding="utf-8")
    _mismo_dueno(muestra, ruta_reporte)
    print("\n" + reporte)
    print(f"Reporte guardado en {ruta_reporte}")
    return 0 if all(c.aprobado for c in casos) else 1


if __name__ == "__main__":
    sys.exit(main())
