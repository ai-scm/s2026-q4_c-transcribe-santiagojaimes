import numpy as np
import pytest

from transcriptor.audio import (
    FRECUENCIA,
    ArchivoSinAudioError,
    duracion_segundos,
    leer_bloques,
)

from conftest import convertir, generar_wav, requiere_ffmpeg


def test_bloques_cubren_todo_el_audio_sin_huecos(tmp_path):
    wav = generar_wav(tmp_path / "a.wav", segundos=200)
    bloques = list(leer_bloques(wav, segundos_bloque=60, segundos_ventana_corte=10))

    assert len(bloques) == 4
    total = sum(len(b.muestras) for b in bloques)
    assert total == 200 * FRECUENCIA
    # Cada bloque empieza donde terminó el anterior
    for anterior, siguiente in zip(bloques, bloques[1:]):
        assert siguiente.inicio == pytest.approx(anterior.inicio + anterior.duracion)
    # Ningún bloque supera el tamaño configurado
    assert max(b.duracion for b in bloques) <= 60
    assert all(b.muestras.dtype == np.float32 for b in bloques)


def test_los_cortes_caen_en_silencio(tmp_path):
    # Tramos de 2 s de tono y 1 s de silencio: el corte debe caer en un silencio
    wav = generar_wav(tmp_path / "a.wav", segundos=200, sonido=2.0, silencio=1.0)
    bloques = list(leer_bloques(wav, segundos_bloque=60, segundos_ventana_corte=10))
    for bloque in bloques[:-1]:
        fin = bloque.inicio + bloque.duracion
        assert fin % 3.0 >= 2.0, f"corte en {fin:.2f} s cae sobre el tono"


@requiere_ffmpeg
@pytest.mark.parametrize("con_video,extension", [(False, ".mp3"), (True, ".mp4")])
def test_lee_mp3_y_mp4(tmp_path, con_video, extension):
    wav = generar_wav(tmp_path / "a.wav", segundos=30)
    archivo = convertir(wav, tmp_path / f"a{extension}", con_video=con_video)

    bloques = list(leer_bloques(archivo, segundos_bloque=60))
    duracion = sum(b.duracion for b in bloques)
    assert duracion == pytest.approx(30, abs=0.2)
    assert duracion_segundos(archivo) == pytest.approx(30, abs=0.2)


@requiere_ffmpeg
def test_mp4_sin_audio(tmp_path):
    import subprocess

    video = tmp_path / "solo_video.mp4"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x64:r=5",
         "-t", "2", "-c:v", "libx264", "-preset", "ultrafast", str(video)],
        check=True,
    )
    with pytest.raises(ArchivoSinAudioError):
        list(leer_bloques(video))
