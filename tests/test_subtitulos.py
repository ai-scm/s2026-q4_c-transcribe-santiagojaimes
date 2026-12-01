from transcriptor.subtitulos import (
    EscritorSub,
    formato_tiempo,
    leer_sub,
    problemas_de_tiempos,
)


def test_formato_tiempo():
    assert formato_tiempo(0) == "00:00:00.00"
    assert formato_tiempo(3661.257) == "01:01:01.26"
    assert formato_tiempo(59.999) == "00:01:00.00"
    assert formato_tiempo(10 * 3600 + 5.5) == "10:00:05.50"
    assert formato_tiempo(-3) == "00:00:00.00"


def _escritor(tmp_path):
    return EscritorSub(tmp_path / "x.sub", titulo="x", origen="x.mp4", modelo="small", idioma="es")


def test_escribe_formato_subviewer_y_lee_de_vuelta(tmp_path):
    escritor = _escritor(tmp_path)
    escritor.escribir(1.0, 3.5, " Hola,  mundo ")
    escritor.escribir(4.0, 6.25, "segunda línea")
    escritor.confirmar()

    contenido = (tmp_path / "x.sub").read_text(encoding="utf-8")
    assert contenido.startswith("[INFORMATION]")
    assert "[SUBTITLE]" in contenido
    assert "00:00:01.00,00:00:03.50\nHola, mundo\n" in contenido

    entradas = leer_sub(tmp_path / "x.sub")
    assert [(e.inicio, e.fin, e.texto) for e in entradas] == [
        (1.0, 3.5, "Hola, mundo"),
        (4.0, 6.25, "segunda línea"),
    ]
    assert problemas_de_tiempos(entradas) == []


def test_corrige_tiempos_solapados_o_invertidos(tmp_path):
    escritor = _escritor(tmp_path)
    escritor.escribir(5.0, 8.0, "a")
    escritor.escribir(7.0, 9.0, "empieza antes de que termine la anterior")
    escritor.escribir(9.5, 9.5, "duración cero")
    escritor.escribir(10.0, 11.0, "   ")  # vacío: se omite
    escritor.confirmar()

    entradas = leer_sub(tmp_path / "x.sub")
    assert len(entradas) == 3
    assert problemas_de_tiempos(entradas) == []
    assert entradas[1].inicio == 8.0


def test_descartar_no_toca_el_sub_existente(tmp_path):
    destino = tmp_path / "x.sub"
    destino.write_text("anterior", encoding="utf-8")
    escritor = _escritor(tmp_path)
    escritor.escribir(0, 1, "nuevo")
    escritor.descartar()

    assert destino.read_text(encoding="utf-8") == "anterior"
    assert list(tmp_path.iterdir()) == [destino]


def test_detecta_problemas_de_tiempos():
    from transcriptor.subtitulos import Entrada

    problemas = problemas_de_tiempos([Entrada(2, 1, "a"), Entrada(0.5, 3, "")])
    assert len(problemas) == 3
