"""Utilidades compartidas por las pruebas.

Las pruebas no descargan modelos de Whisper: usan un modelo simulado que
devuelve un segmento por cada tramo con sonido. Así se prueba todo el flujo
(lectura por bloques, desplazamiento de tiempos, escritura del .sub,
sobrescritura) sin red y en pocos segundos.
"""

from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

FRECUENCIA = 16000


def generar_wav(ruta: Path, segundos: float, sonido: float = 2.0, silencio: float = 1.0) -> Path:
    """Audio con tono de 440 Hz en tramos de `sonido` s separados por `silencio` s."""
    t = np.arange(int(segundos * FRECUENCIA)) / FRECUENCIA
    senal = 0.5 * np.sin(2 * np.pi * 440 * t)
    periodo = sonido + silencio
    senal[(t % periodo) >= sonido] = 0.0
    pcm = (senal * 32767).astype(np.int16)
    with wave.open(str(ruta), "wb") as archivo:
        archivo.setnchannels(1)
        archivo.setsampwidth(2)
        archivo.setframerate(FRECUENCIA)
        archivo.writeframes(pcm.tobytes())
    return ruta


def convertir(origen: Path, destino: Path, con_video: bool = False) -> Path:
    """Convierte con ffmpeg a .mp3 o a .mp4 (con una pista de video negra)."""
    if con_video:
        comando = [
            "ffmpeg", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=64x64:r=5",
            "-i", str(origen), "-shortest",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(destino),
        ]
    else:
        comando = ["ffmpeg", "-loglevel", "error", "-y", "-i", str(origen), "-b:a", "64k", str(destino)]
    subprocess.run(comando, check=True)
    return destino


requiere_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg no está instalado")


class ModeloSimulado:
    """Imita WhisperModel.transcribe: un segmento por cada tramo con sonido."""

    def __init__(self):
        self.llamadas = 0

    def transcribe(self, muestras, **_opciones):
        self.llamadas += 1
        tramas = len(muestras) // 1600  # 100 ms
        energia = np.sqrt(np.mean(muestras[: tramas * 1600].reshape(tramas, 1600) ** 2, axis=1))
        activo = energia > 0.05

        def segmentos():
            n, inicio = 0, None
            for i, a in enumerate(list(activo) + [False]):
                if a and inicio is None:
                    inicio = i
                elif not a and inicio is not None:
                    n += 1
                    yield SimpleNamespace(start=inicio / 10, end=i / 10, text=f" frase {n} ")
                    inicio = None

        return segmentos(), SimpleNamespace(language="es", language_probability=1.0)


@pytest.fixture()
def modelo_simulado(monkeypatch):
    """Reemplaza la carga del modelo real por el modelo simulado."""
    modelo = ModeloSimulado()
    monkeypatch.setattr("transcriptor.cli.cargar_modelo", lambda cfg: modelo)
    monkeypatch.setenv("WHISPER_DEVICE", "cpu")
    return modelo
