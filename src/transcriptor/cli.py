"""Comando `transcribir`.

Uso (dentro del contenedor):
    transcribir /media/pelicula.mp4
    transcribir -f /media/reunion.mp3            # sobrescribe sin preguntar
    transcribir -l en -m large-v3-turbo /media/charla.mp4
    transcribir /media/a.mp3 /media/b.mp4        # varios archivos, un solo modelo

Códigos de salida: 0 todo bien, 1 algún archivo falló u omitido, 2 uso incorrecto.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from transcriptor import EXTENSIONES_SOPORTADAS, __version__
from transcriptor.audio import ArchivoSinAudioError, Bloque
from transcriptor.config import Configuracion
from transcriptor.memoria import pico_mb, rss_mb
from transcriptor.motor import TranscripcionVaciaError, cargar_modelo, transcribir_archivo
from transcriptor.subtitulos import formato_tiempo

RESPUESTAS_SI = {"s", "si", "sí", "y", "yes"}


def info(mensaje: str) -> None:
    print(mensaje, file=sys.stderr, flush=True)


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="transcribir",
        description="Transcribe archivos .mp4 o .mp3 a subtítulos .sub con Whisper (local, sin servicios externos).",
    )
    parser.add_argument("archivos", nargs="+", type=Path, help="archivo(s) .mp4 o .mp3")
    parser.add_argument(
        "-f", "--forzar", "--force", dest="forzar", action="store_true",
        help="sobrescribe el .sub si ya existe, sin pedir confirmación",
    )
    parser.add_argument("-m", "--modelo", help="modelo de Whisper (small, medium, large-v3-turbo...). Defecto: auto")
    parser.add_argument("-l", "--idioma", help="código de idioma (es, en...) o 'auto'. Defecto: es")
    parser.add_argument("--dispositivo", choices=["auto", "cpu", "cuda"], help="defecto: auto")
    parser.add_argument("--compute-type", help="int8, int8_float16, float16, float32. Defecto: auto")
    parser.add_argument("--beam-size", type=int, help="tamaño del beam search. Defecto: 5")
    parser.add_argument("--bloque", type=int, metavar="SEG", help="segundos de audio por bloque. Defecto: 600")
    parser.add_argument("--sin-vad", action="store_true", help="desactiva el filtro de voz (VAD)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def configuracion_desde_args(args: argparse.Namespace) -> Configuracion:
    cfg = Configuracion.desde_entorno()
    if args.modelo:
        cfg.modelo = args.modelo
    if args.idioma:
        cfg.idioma = args.idioma
    if args.dispositivo:
        cfg.dispositivo = args.dispositivo
    if args.compute_type:
        cfg.compute_type = args.compute_type
    if args.beam_size:
        cfg.beam_size = args.beam_size
    if args.bloque:
        cfg.segundos_bloque = args.bloque
    if args.sin_vad:
        cfg.vad = False
    return cfg.resolver()


def validar_entrada(ruta: Path) -> str | None:
    """Retorna un mensaje de error, o None si el archivo es válido."""
    if not ruta.is_file():
        return f"no existe el archivo '{ruta}'"
    if ruta.suffix.lower() not in EXTENSIONES_SOPORTADAS:
        permitidas = ", ".join(sorted(EXTENSIONES_SOPORTADAS))
        return f"formato '{ruta.suffix}' no soportado (permitidos: {permitidas})"
    return None


def confirmar_sobrescritura(salida: Path) -> bool:
    """Pregunta si se sobrescribe el .sub existente.

    Si no hay terminal interactiva (por ejemplo `docker exec` sin -it) no se
    puede preguntar: se avisa y no se sobrescribe.
    """
    info(f"Aviso: el archivo '{salida}' ya existe.")
    if not sys.stdin.isatty():
        info(
            "No hay una terminal interactiva para confirmar. No se sobrescribió.\n"
            "  Use -f para forzar, o ejecute con 'docker exec -it' para responder la pregunta."
        )
        return False
    try:
        respuesta = input("¿Desea sobrescribirlo? [s/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        info("")
        return False
    return respuesta in RESPUESTAS_SI


def _progreso(bloque: Bloque, duracion_total: float | None, segmentos: int) -> None:
    hasta = bloque.inicio + bloque.duracion
    total = f" / {formato_tiempo(duracion_total)[:8]}" if duracion_total else ""
    porcentaje = f" ({min(100, hasta / duracion_total * 100):.0f} %)" if duracion_total else ""
    memoria = rss_mb()
    texto_memoria = f" | memoria {memoria:.0f} MB" if memoria else ""
    info(
        f"  bloque {bloque.indice + 1}: {formato_tiempo(hasta)[:8]}{total}{porcentaje}"
        f" | {segmentos} segmentos{texto_memoria}"
    )


def main(argv: list[str] | None = None) -> int:
    args = construir_parser().parse_args(argv)
    try:
        cfg = configuracion_desde_args(args)
    except ValueError as error:
        info(f"Error de configuración: {error}")
        return 2

    # Primero se valida todo y se resuelven las confirmaciones, para no
    # cargar el modelo si no hay nada que transcribir.
    pendientes: list[tuple[Path, Path]] = []
    hubo_errores = False
    for archivo in args.archivos:
        entrada = archivo.resolve()
        error = validar_entrada(entrada)
        if error:
            info(f"Error: {error}")
            hubo_errores = True
            continue
        salida = entrada.with_suffix(".sub")
        if salida.exists() and not args.forzar and not confirmar_sobrescritura(salida):
            info(f"Omitido: {entrada.name} (se conserva el .sub existente)")
            hubo_errores = True
            continue
        pendientes.append((entrada, salida))

    if not pendientes:
        return 1

    info(
        f"Modelo: {cfg.modelo} | dispositivo: {cfg.dispositivo} ({cfg.compute_type}) | "
        f"idioma: {cfg.idioma or 'auto'} | bloque: {cfg.segundos_bloque} s | VAD: {'sí' if cfg.vad else 'no'}"
    )
    info("Cargando modelo (la primera vez se descarga y puede tardar)...")
    try:
        modelo = cargar_modelo(cfg)
    except Exception as error:  # noqa: BLE001
        info(f"Error al cargar el modelo '{cfg.modelo}': {error}")
        return 1

    for entrada, salida in pendientes:
        info(f"Transcribiendo: {entrada}")
        try:
            resultado = transcribir_archivo(modelo, entrada, salida, cfg, _progreso)
        except (TranscripcionVaciaError, ArchivoSinAudioError) as error:
            info(f"Error: {error}")
            hubo_errores = True
            continue
        except KeyboardInterrupt:
            info("Cancelado por el usuario. No se modificó el .sub.")
            return 1
        except Exception as error:  # noqa: BLE001
            info(f"Error al transcribir '{entrada.name}': {type(error).__name__}: {error}")
            hubo_errores = True
            continue
        pico = pico_mb()
        info(
            f"Listo: {resultado.salida} | {resultado.segmentos} segmentos | "
            f"{formato_tiempo(resultado.duracion_audio)[:8]} de audio en "
            f"{formato_tiempo(resultado.segundos_proceso)[:8]} "
            f"({resultado.velocidad:.1f}x tiempo real)"
            + (f" | pico de memoria {pico:.0f} MB" if pico else "")
        )
        print(resultado.salida)  # stdout: solo la ruta, útil para scripts

    return 1 if hubo_errores else 0


if __name__ == "__main__":
    sys.exit(main())
