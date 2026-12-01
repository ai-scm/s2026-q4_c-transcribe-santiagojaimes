"""Lectura del consumo de memoria del proceso desde /proc (solo Linux)."""

from __future__ import annotations

from pathlib import Path


def _campo_kb(pid: int | str, campo: str) -> float | None:
    try:
        for linea in Path(f"/proc/{pid}/status").read_text().splitlines():
            if linea.startswith(campo + ":"):
                return float(linea.split()[1])
    except (FileNotFoundError, ProcessLookupError, PermissionError, IndexError, ValueError):
        return None
    return None


def rss_mb(pid: int | str = "self") -> float | None:
    """Memoria residente actual (RSS) en MB."""
    kb = _campo_kb(pid, "VmRSS")
    return kb / 1024 if kb is not None else None


def pico_mb(pid: int | str = "self") -> float | None:
    """Pico de memoria residente (VmHWM) en MB."""
    kb = _campo_kb(pid, "VmHWM")
    return kb / 1024 if kb is not None else None
