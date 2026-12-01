"""Transcripción de un archivo con faster-whisper, bloque por bloque."""

from __future__ import annotations

import gc
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from transcriptor.audio import Bloque, duracion_segundos, leer_bloques
from transcriptor.config import Configuracion
from transcriptor.subtitulos import EscritorSub


class TranscripcionVaciaError(RuntimeError):
    """Whisper no produjo ningún segmento de texto."""


@dataclass
class Resultado:
    salida: Path
    segmentos: int
    bloques: int
    duracion_audio: float
    segundos_proceso: float

    @property
    def velocidad(self) -> float:
        """Segundos de audio procesados por cada segundo de cómputo."""
        return self.duracion_audio / self.segundos_proceso if self.segundos_proceso else 0.0


def cargar_modelo(cfg: Configuracion):
    """Carga el modelo una sola vez (se reutiliza para todos los bloques)."""
    from faster_whisper import WhisperModel

    return WhisperModel(
        cfg.modelo,
        device=cfg.dispositivo,
        compute_type=cfg.compute_type,
        cpu_threads=cfg.hilos_cpu,
        download_root=cfg.directorio_modelos,
    )


def transcribir_archivo(
    modelo,
    entrada: Path,
    salida: Path,
    cfg: Configuracion,
    al_terminar_bloque: Callable[[Bloque, float | None, int], None] | None = None,
) -> Resultado:
    """Transcribe `entrada` y escribe los subtítulos en `salida`.

    El audio se procesa en bloques (ver audio.py). Para cada bloque Whisper
    devuelve un generador de segmentos, que se escriben a disco de inmediato
    sumando el desplazamiento del bloque a sus tiempos.
    """
    duracion_total = duracion_segundos(entrada)
    escritor = EscritorSub(
        salida,
        titulo=entrada.stem,
        origen=entrada.name,
        modelo=cfg.modelo,
        idioma=cfg.idioma or "auto",
    )
    inicio_reloj = time.monotonic()
    audio_procesado = 0.0
    bloques = 0
    try:
        for bloque in leer_bloques(entrada, cfg.segundos_bloque, cfg.segundos_ventana_corte):
            segmentos, _info = modelo.transcribe(
                bloque.muestras,
                language=cfg.idioma,
                beam_size=cfg.beam_size,
                vad_filter=cfg.vad,
                vad_parameters={"min_silence_duration_ms": 500},
                # Evita bucles de texto repetido ("alucinaciones") en audios largos
                condition_on_previous_text=False,
            )
            for segmento in segmentos:
                escritor.escribir(
                    bloque.inicio + segmento.start,
                    bloque.inicio + segmento.end,
                    segmento.text,
                )
            audio_procesado = bloque.inicio + bloque.duracion
            bloques += 1
            if al_terminar_bloque:
                al_terminar_bloque(bloque, duracion_total, escritor.entradas)
            # Libera el bloque antes de leer el siguiente
            del bloque, segmentos
            gc.collect()

        if escritor.entradas == 0:
            raise TranscripcionVaciaError(
                "No se detectó voz en el archivo: la transcripción quedó vacía."
            )
        escritor.confirmar(propietario_de=entrada)
    except BaseException:
        escritor.descartar()
        raise

    return Resultado(
        salida=salida,
        segmentos=escritor.entradas,
        bloques=bloques,
        duracion_audio=audio_procesado,
        segundos_proceso=time.monotonic() - inicio_reloj,
    )
