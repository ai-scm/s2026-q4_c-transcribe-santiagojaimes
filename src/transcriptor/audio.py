"""Lectura del audio por bloques, sin cargar el archivo completo en memoria.

faster-whisper puede recibir la ruta del archivo, pero en ese caso decodifica
TODO el audio a un arreglo en memoria (unos 340 MB por hora de audio, y más
durante la conversión). Aquí el archivo se decodifica de forma incremental
con PyAV y se entrega en bloques de duración fija:

    archivo .mp4/.mp3 --(PyAV, frame a frame)--> PCM 16 kHz mono
        --> bloque de N segundos (por defecto 10 min) --> Whisper

Para no partir una palabra por la mitad, cada bloque se corta en el punto más
silencioso de sus últimos segundos y el sobrante pasa al bloque siguiente.
La memoria ocupada depende del tamaño del bloque, no de la duración del archivo.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import av
import numpy as np

FRECUENCIA = 16000          # Whisper trabaja a 16 kHz mono
MUESTRAS_TRAMA_RMS = 1600   # 100 ms para buscar el punto más silencioso


@dataclass
class Bloque:
    indice: int
    inicio: float           # segundos desde el inicio del archivo
    muestras: np.ndarray    # float32 en [-1, 1]

    @property
    def duracion(self) -> float:
        return len(self.muestras) / FRECUENCIA


class ArchivoSinAudioError(ValueError):
    """El archivo no tiene una pista de audio que se pueda decodificar."""


def duracion_segundos(ruta: Path) -> float | None:
    """Duración de la pista de audio (None si no se conoce).

    Se usa la pista de audio y no la del contenedor: en un .mp4 el video
    puede durar un poco más que el audio.
    """
    try:
        with av.open(str(ruta)) as contenedor:
            if not contenedor.streams.audio:
                return None
            stream = contenedor.streams.audio[0]
            if stream.duration and stream.time_base:
                return float(stream.duration * stream.time_base)
            if contenedor.duration:
                return contenedor.duration / 1_000_000
    except (av.error.FFmpegError, IndexError):
        return None
    return None


def _tramas_pcm(ruta: Path) -> Iterator[np.ndarray]:
    """Decodifica el audio trama por trama y entrega PCM int16 mono a 16 kHz."""
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=FRECUENCIA)
    with av.open(str(ruta)) as contenedor:
        if not contenedor.streams.audio:
            raise ArchivoSinAudioError(f"'{ruta.name}' no tiene pista de audio.")
        # demux(stream) entrega solo los paquetes de audio: el video no se decodifica
        stream = contenedor.streams.audio[0]
        for paquete in contenedor.demux(stream):
            try:
                tramas = paquete.decode()
            except av.error.InvalidDataError:
                continue  # paquete dañado: se omite, igual que faster-whisper
            for trama in tramas:
                for salida in resampler.resample(trama):
                    yield salida.to_ndarray().reshape(-1)
        # Vaciar lo que haya quedado dentro del resampler
        for salida in resampler.resample(None):
            yield salida.to_ndarray().reshape(-1)


def _indice_corte(pcm: np.ndarray, muestras_ventana: int) -> int:
    """Posición del tramo de 100 ms más silencioso dentro de la ventana final."""
    inicio_ventana = max(0, len(pcm) - muestras_ventana)
    ventana = pcm[inicio_ventana:].astype(np.float32)
    n_tramas = len(ventana) // MUESTRAS_TRAMA_RMS
    if n_tramas < 2:
        return len(pcm)
    tramas = ventana[: n_tramas * MUESTRAS_TRAMA_RMS].reshape(n_tramas, MUESTRAS_TRAMA_RMS)
    energia = np.sqrt(np.mean(tramas**2, axis=1))
    mas_silenciosa = int(np.argmin(energia))
    # Se corta en la mitad de la trama más silenciosa
    return inicio_ventana + mas_silenciosa * MUESTRAS_TRAMA_RMS + MUESTRAS_TRAMA_RMS // 2


def leer_bloques(
    ruta: Path, segundos_bloque: int = 600, segundos_ventana_corte: int = 15
) -> Iterator[Bloque]:
    """Entrega el audio del archivo en bloques de unos `segundos_bloque` segundos.

    En memoria solo hay, como máximo, un bloque más una trama decodificada.
    """
    objetivo = segundos_bloque * FRECUENCIA
    ventana = segundos_ventana_corte * FRECUENCIA
    pendientes: list[np.ndarray] = []
    acumuladas = 0
    inicio_muestras = 0
    indice = 0

    def emitir(pcm: np.ndarray) -> Bloque:
        nonlocal inicio_muestras, indice
        bloque = Bloque(
            indice=indice,
            inicio=inicio_muestras / FRECUENCIA,
            muestras=pcm.astype(np.float32) / 32768.0,
        )
        inicio_muestras += len(pcm)
        indice += 1
        return bloque

    for pcm in _tramas_pcm(ruta):
        pendientes.append(pcm)
        acumuladas += len(pcm)
        if acumuladas < objetivo:
            continue
        actual = np.concatenate(pendientes)
        corte = _indice_corte(actual[:objetivo], ventana)
        yield emitir(actual[:corte])
        sobrante = actual[corte:]
        pendientes = [sobrante] if len(sobrante) else []
        acumuladas = len(sobrante)

    if acumuladas:
        yield emitir(np.concatenate(pendientes))
