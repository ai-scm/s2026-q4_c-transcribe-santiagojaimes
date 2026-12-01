# Validación

El enunciado pide probar archivos cortos, de varios minutos y de larga
duración, y verificar cinco cosas. Esta tabla muestra cómo se cubre cada una:

| Verificación | Prueba automática (`pytest`) | Prueba de punta a punta (`validar`) |
|---|---|---|
| La transcripción no queda vacía | `test_genera_sub_junto_al_original`, `test_transcripcion_vacia_no_crea_sub` | chequeo "transcripción no vacía" |
| Timestamps válidos y ordenados | `test_corrige_tiempos_solapados_o_invertidos`, `test_genera_sub_junto_al_original` | chequeo "tiempos válidos y ordenados" |
| Resultado en el directorio correcto | `test_genera_sub_junto_al_original` | chequeo ".sub en el mismo directorio y nombre" |
| Memoria que no crece con la duración | `test_bloques_cubren_todo_el_audio_sin_huecos` (tamaño de bloque acotado) | chequeo "memoria acotada" (MB por hora de audio) |
| Una segunda ejecución detecta el `.sub` | `test_no_sobrescribe_sin_terminal`, `test_pregunta_antes_de_sobrescribir` | chequeo "2.a ejecución detecta el .sub existente" |

## 1. Pruebas automáticas

```bash
docker exec transcriptor pytest -q /app/tests
```

Son 22 pruebas que tardan unos 20 segundos y no descargan modelos. En lugar de
Whisper usan un modelo simulado que devuelve un segmento por cada tramo con
sonido; los audios de prueba (tono de 2 s y silencio de 1 s) se generan con
numpy y ffmpeg. Cubren:

- Formato y lectura del `.sub`, y corrección de tiempos solapados.
- Lectura por bloques: sin huecos ni solapes, cortes en silencio, `.mp3` y `.mp4` (con video) y error claro si un `.mp4` no tiene audio.
- Comando `transcribir`: ubicación del `.sub`, desplazamiento de tiempos entre bloques, confirmación de sobrescritura (con y sin terminal), `-f`, formatos no soportados, archivo inexistente, audio sin voz y configuración de modelo e idioma.
- Comando `validar` completo, con los tres casos.

Resultado en el entorno de desarrollo:

```text
22 passed in 19.77s
```

## 2. Mediciones del flujo con audios de 30 s a 3 horas

Se ejecutó el comando `transcribir` real con el modelo simulado sobre
archivos `.mp3` de 30 s, 10 min, 60 min y 180 min. El detalle está en
[DISENO.md, sección 4](DISENO.md#4-control-del-consumo-de-memoria).

| Duración | Bloques | Segmentos | Errores de tiempo | Pico de memoria |
|---|---|---|---|---|
| 30 s | 1 | 10 | 0 | 64 MB |
| 10 min | 2 | 200 | 0 | 173 MB |
| 60 min | 7 | 1200 | 0 | 209 MB |
| 180 min | 19 | 3600 | 0 | 209 MB |

Como comparación, decodificar el archivo completo (lo que hace faster-whisper
si se le pasa la ruta) llegó a 710 MB con 60 min y a 1809 MB con 180 min,
solo para el audio.

## 3. Validación de punta a punta con Whisper real

El comando `validar` se debe correr con el modelo real, dentro del contenedor.
Necesita un archivo con voz, idealmente en español. Sirve un video de una
reunión, un podcast o una grabación de un minuto hecha con el celular.

```bash
cp ~/Videos/muestra.mp4 media/

# Corto (la muestra), medio (10 min) y largo (60 min)
docker exec transcriptor validar /media/muestra.mp4

# Caso largo de 3 horas
docker exec transcriptor validar /media/muestra.mp4 --largo-min 180

# Con otras opciones de transcribir (después de --)
docker exec transcriptor validar /media/muestra.mp4 -- -m medium
```

Qué hace:

1. Copia la muestra como `corto` y, con ffmpeg, la repite hasta 10 y 60 minutos (`medio.mp3` y `largo.mp3`), en `media/validacion/`.
2. Ejecuta `transcribir -f` sobre cada archivo y registra el tiempo y el pico de memoria del proceso (`ru_maxrss`).
3. Revisa cada `.sub`: que esté junto al archivo, que no esté vacío y que sus tiempos sean válidos, ordenados y no pasen del final del audio.
4. Ejecuta `transcribir` otra vez sin `-f` y sin terminal: debe avisar que el `.sub` existe y no modificarlo.
5. Compara el pico de memoria del caso medio con el largo y calcula cuántos MB crece por cada hora de audio. El límite es 100 MB/h; leer el archivo completo en memoria pasaría de 500 MB/h.
6. Guarda el reporte en `media/validacion/REPORTE.md`.

### Resultados

> Pendiente: pegar aquí el contenido de `media/validacion/REPORTE.md` después de
> ejecutar `validar` con el modelo real en el portátil.
