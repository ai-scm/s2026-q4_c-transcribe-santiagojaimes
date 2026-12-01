"""Prueba del comando `validar` con un `transcribir` simulado en el PATH."""

import sys
from pathlib import Path

from transcriptor.validar import main

from conftest import convertir, generar_wav, requiere_ffmpeg

pytestmark = requiere_ffmpeg

TESTS = Path(__file__).parent


def test_validar_corto_medio_largo(tmp_path, monkeypatch):
    # `transcribir` falso: el CLI real con el modelo simulado
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shim = bin_dir / "transcribir"
    shim.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"sys.path.insert(0, {str(TESTS)!r})\n"
        "from conftest import ModeloSimulado\n"
        "import transcriptor.cli as cli\n"
        "cli.cargar_modelo = lambda cfg: ModeloSimulado()\n"
        "sys.exit(cli.main(sys.argv[1:]))\n"
    )
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{__import__('os').environ['PATH']}")
    monkeypatch.setenv("WHISPER_DEVICE", "cpu")

    muestra = convertir(generar_wav(tmp_path / "m.wav", segundos=20), tmp_path / "muestra.mp4", con_video=True)
    codigo = main([str(muestra), "--medio-min", "2", "--largo-min", "6", "--", "--bloque", "60"])

    reporte = (tmp_path / "validacion" / "REPORTE.md").read_text(encoding="utf-8")
    assert codigo == 0, reporte
    assert reporte.count("| OK |") == 3
    assert "--bloque 60" in reporte
    for nombre in ("corto.sub", "medio.sub", "largo.sub"):
        assert (tmp_path / "validacion" / nombre).is_file()
