import io

import pytest

from transcriptor.cli import main
from transcriptor.subtitulos import leer_sub, problemas_de_tiempos

from conftest import convertir, generar_wav, requiere_ffmpeg

pytestmark = requiere_ffmpeg


@pytest.fixture()
def mp4(tmp_path):
    wav = generar_wav(tmp_path / "audio.wav", segundos=150)
    return convertir(wav, tmp_path / "reunion.mp4", con_video=True)


def test_genera_sub_junto_al_original(mp4, modelo_simulado, capsys):
    codigo = main([str(mp4), "--bloque", "60"])

    sub = mp4.with_suffix(".sub")
    assert codigo == 0
    assert sub.parent == mp4.parent and sub.name == "reunion.sub"
    entradas = leer_sub(sub)
    assert len(entradas) == 50          # 150 s / (2 s tono + 1 s silencio)
    assert problemas_de_tiempos(entradas) == []
    assert entradas[-1].fin <= 150
    assert modelo_simulado.llamadas == 3  # 150 s en bloques de ~60 s
    # Los tiempos de los bloques 2 y 3 llevan su desplazamiento
    assert entradas[25].inicio == pytest.approx(75, abs=0.2)
    assert str(sub) in capsys.readouterr().out


def test_no_sobrescribe_sin_terminal(mp4, modelo_simulado, monkeypatch, capsys):
    sub = mp4.with_suffix(".sub")
    sub.write_text("anterior", encoding="utf-8")
    monkeypatch.setattr("sys.stdin", io.StringIO(""))  # sin terminal interactiva

    codigo = main([str(mp4)])

    assert codigo == 1
    assert sub.read_text(encoding="utf-8") == "anterior"
    assert "ya existe" in capsys.readouterr().err
    assert modelo_simulado.llamadas == 0  # ni siquiera se cargó el modelo


@pytest.mark.parametrize("respuesta,sobrescribe", [("s\n", True), ("n\n", False), ("\n", False)])
def test_pregunta_antes_de_sobrescribir(mp4, modelo_simulado, monkeypatch, respuesta, sobrescribe):
    sub = mp4.with_suffix(".sub")
    sub.write_text("anterior", encoding="utf-8")
    entrada = io.StringIO(respuesta)
    entrada.isatty = lambda: True
    monkeypatch.setattr("sys.stdin", entrada)

    main([str(mp4)])

    assert (sub.read_text(encoding="utf-8") != "anterior") == sobrescribe


def test_forzar_sobrescribe(mp4, modelo_simulado):
    sub = mp4.with_suffix(".sub")
    sub.write_text("anterior", encoding="utf-8")

    assert main(["-f", str(mp4)]) == 0
    assert sub.read_text(encoding="utf-8").startswith("[INFORMATION]")


def test_mp3(tmp_path, modelo_simulado):
    mp3 = convertir(generar_wav(tmp_path / "a.wav", segundos=20), tmp_path / "podcast.mp3")
    assert main([str(mp3)]) == 0
    assert len(leer_sub(tmp_path / "podcast.sub")) > 0


def test_rechaza_formatos_no_soportados(tmp_path, modelo_simulado, capsys):
    wav = generar_wav(tmp_path / "a.wav", segundos=5)
    assert main([str(wav)]) == 1
    assert "no soportado" in capsys.readouterr().err
    assert not (tmp_path / "a.sub").exists()


def test_archivo_inexistente(tmp_path, modelo_simulado, capsys):
    assert main([str(tmp_path / "no_existe.mp4")]) == 1
    assert "no existe" in capsys.readouterr().err


def test_transcripcion_vacia_no_crea_sub(tmp_path, modelo_simulado, capsys):
    silencio = convertir(generar_wav(tmp_path / "s.wav", segundos=10, sonido=0, silencio=1), tmp_path / "silencio.mp3")
    assert main([str(silencio)]) == 1
    assert "vacía" in capsys.readouterr().err
    assert not (tmp_path / "silencio.sub").exists()
    assert not any(p.name.endswith(".parcial") for p in tmp_path.iterdir())


def test_idioma_y_modelo_configurables(mp4, monkeypatch):
    recibido = {}

    def cargar(cfg):
        recibido["cfg"] = cfg
        raise RuntimeError("modelo de prueba")

    monkeypatch.setattr("transcriptor.cli.cargar_modelo", cargar)
    monkeypatch.setenv("WHISPER_LANGUAGE", "en")
    assert main(["-m", "medium", "--dispositivo", "cpu", str(mp4)]) == 1
    cfg = recibido["cfg"]
    assert (cfg.modelo, cfg.idioma, cfg.dispositivo, cfg.compute_type) == ("medium", "en", "cpu", "int8")
