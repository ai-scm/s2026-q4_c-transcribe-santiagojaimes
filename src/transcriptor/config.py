"""Configuración del transcriptor.

Cada parámetro se puede definir con una variable de entorno (por ejemplo en
docker-compose.yml) y sobrescribir con una opción del comando `transcribir`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

# Modelo por defecto según el dispositivo:
# - CPU: "small" equilibra calidad en español, velocidad y memoria.
# - GPU: "large-v3-turbo" da calidad cercana a large-v3 con decodificación rápida.
MODELO_POR_DEFECTO = {"cpu": "small", "cuda": "large-v3-turbo"}
COMPUTE_POR_DEFECTO = {"cpu": "int8", "cuda": "float16"}


def _entero(nombre: str, defecto: int) -> int:
    valor = os.getenv(nombre, "").strip()
    return int(valor) if valor else defecto


def _booleano(nombre: str, defecto: bool) -> bool:
    valor = os.getenv(nombre, "").strip().lower()
    if not valor:
        return defecto
    return valor in {"1", "true", "si", "sí", "yes", "on"}


@dataclass
class Configuracion:
    modelo: str = "auto"
    idioma: str = "es"
    dispositivo: str = "auto"
    compute_type: str = "auto"
    beam_size: int = 5
    hilos_cpu: int = 0              # 0 = que CTranslate2 decida
    segundos_bloque: int = 600      # audio que se tiene en memoria a la vez
    segundos_ventana_corte: int = 15
    vad: bool = True
    directorio_modelos: str | None = None

    @classmethod
    def desde_entorno(cls) -> "Configuracion":
        return cls(
            modelo=os.getenv("WHISPER_MODEL", "auto"),
            idioma=os.getenv("WHISPER_LANGUAGE", "es"),
            dispositivo=os.getenv("WHISPER_DEVICE", "auto"),
            compute_type=os.getenv("WHISPER_COMPUTE_TYPE", "auto"),
            beam_size=_entero("WHISPER_BEAM_SIZE", 5),
            hilos_cpu=_entero("WHISPER_CPU_THREADS", 0),
            segundos_bloque=_entero("TRANSCRIBIR_SEGUNDOS_BLOQUE", 600),
            segundos_ventana_corte=_entero("TRANSCRIBIR_VENTANA_CORTE", 15),
            vad=_booleano("WHISPER_VAD", True),
            directorio_modelos=os.getenv("WHISPER_MODELS_DIR") or None,
        )

    def resolver(self) -> "Configuracion":
        """Reemplaza los valores "auto" según el hardware disponible."""
        if self.dispositivo == "auto":
            self.dispositivo = "cuda" if _hay_gpu() else "cpu"
        if self.modelo == "auto":
            self.modelo = MODELO_POR_DEFECTO.get(self.dispositivo, "small")
        if self.compute_type == "auto":
            self.compute_type = COMPUTE_POR_DEFECTO.get(self.dispositivo, "int8")
        if self.idioma.lower() in {"", "auto"}:
            self.idioma = None  # Whisper detecta el idioma
        if self.segundos_bloque < 60:
            raise ValueError("El bloque debe ser de al menos 60 segundos.")
        if not 0 < self.segundos_ventana_corte < self.segundos_bloque:
            raise ValueError("La ventana de corte debe ser mayor que 0 y menor que el bloque.")
        return self


def _hay_gpu() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:  # noqa: BLE001 - sin CUDA disponible
        return False
