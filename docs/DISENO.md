# Diseño: modelo, backend y control de memoria

## 1. Flujo general

```mermaid
flowchart LR
    A[/media/reunion.mp4/] --> B[PyAV<br/>decodifica trama a trama<br/>16 kHz mono]
    B --> C[Bloque de 10 min<br/>cortado en un silencio]
    C --> D[faster-whisper<br/>VAD + Whisper small int8]
    D --> E[Segmentos con tiempo<br/>+ desplazamiento del bloque]
    E --> F[/media/.reunion.sub.parcial/]
    F -- al terminar bien --> G[/media/reunion.sub/]
    C -. siguiente bloque .-> B
```

1. `audio.py` abre el archivo con PyAV y decodifica solo la pista de audio, trama por trama, convirtiéndola a 16 kHz mono (el formato que usa Whisper).
2. Cuando se acumulan 10 minutos, se busca el tramo de 100 ms más silencioso de los últimos 15 segundos y se corta ahí, para no partir una palabra. Lo que sobra pasa al bloque siguiente.
3. `motor.py` le entrega el bloque a faster-whisper, que primero quita los silencios con Silero VAD y luego transcribe en ventanas de 30 s.
4. Cada segmento se escribe en el `.sub` en cuanto Whisper lo produce, sumándole el instante en que empieza el bloque.
5. Se escribe en un archivo temporal oculto y solo al terminar se renombra a `reunion.sub`. Si algo falla a mitad de camino, un `.sub` anterior no queda dañado.

## 2. Backend: por qué faster-whisper

| Opción | A favor | En contra |
|---|---|---|
| **openai-whisper** (implementación original) | Referencia oficial | Depende de PyTorch (imagen de varios GB), en CPU usa `float32`: más lento y con más memoria |
| **faster-whisper** (CTranslate2) | Mismos pesos y misma calidad que Whisper; cuantización `int8` en CPU y `float16` en GPU; más rápido y con menos memoria; VAD (Silero) incluido; sin PyTorch | Los modelos están en formato CTranslate2 (se descargan ya convertidos) |
| **whisper.cpp** | Muy eficiente en CPU | Se integra por bindings de C++; otro formato de modelos y menos opciones desde Python |
| **transformers** (Hugging Face) | Muy flexible | Depende de PyTorch y es más pesado de ejecutar |

Se eligió **faster-whisper** porque cumple todos los criterios del enunciado a la vez:

- **Calidad en español:** usa los mismos modelos de OpenAI, sin pérdida de precisión por la conversión.
- **Velocidad:** CTranslate2 está optimizado para inferencia; en CPU, `int8` acelera bastante frente a `float32`.
- **Memoria:** con `int8` los pesos ocupan cerca de la cuarta parte que en `float32`.
- **CPU y GPU:** el mismo código corre en los dos; solo cambian `device` y `compute_type`.
- **Archivos largos:** acepta arreglos de audio, lo que permite alimentarlo por bloques (sección 4).
- **Imagen liviana:** no necesita PyTorch.

## 3. Modelo: por qué `small` en CPU

| Modelo | Parámetros | Comentario |
|---|---|---|
| `tiny`, `base` | 39 M, 74 M | Muy rápidos, pero con errores frecuentes en español |
| **`small`** | 244 M | **Por defecto en CPU.** Buena calidad en español, rápido con `int8` y con bajo consumo de memoria |
| `medium` | 769 M | Mejor que `small`, pero bastante más lento en CPU |
| `large-v3` | 1550 M | La mejor calidad; muy lento en CPU y con mucha memoria |
| `large-v3-turbo` | 809 M | Calidad cercana a `large-v3` con un decodificador de 4 capas (mucho más rápido). **Por defecto en GPU** |

El enunciado pide priorizar estabilidad y un consumo razonable de recursos
sobre el modelo más grande. Un portátil de trabajo normalmente no tiene GPU, y
un modelo grande en CPU puede tardar más que la duración del propio audio en
transcribir una reunión de varias horas. Por eso:

- En **CPU** (`WHISPER_DEVICE=auto` sin GPU): `small` con `int8`.
- En **GPU** (si CTranslate2 detecta CUDA): `large-v3-turbo` con `float16`.
- Cualquier otro modelo se elige con `-m` o con `WHISPER_MODEL`, sin cambiar código.

Parámetros de decodificación elegidos por estabilidad:

| Parámetro | Valor | Motivo |
|---|---|---|
| `beam_size` | 5 | Valor estándar de Whisper; mejor texto que la búsqueda voraz |
| `vad_filter` | `True` | Quita silencios largos: menos cómputo y menos texto inventado en los silencios |
| `min_silence_duration_ms` | 500 | Corta en pausas de medio segundo |
| `condition_on_previous_text` | `False` | Evita que un error se repita en bucle en audios largos |

## 4. Control del consumo de memoria

### El problema

Si se le pasa la ruta del archivo a faster-whisper (`model.transcribe("archivo.mp4")`),
la librería decodifica **todo** el audio a un arreglo en memoria antes de empezar.
Se midió con la función que usa internamente (`faster_whisper.audio.decode_audio`),
solo para la decodificación:

| Duración | Decodificar todo el archivo | Decodificar por bloques (este proyecto) |
|---|---|---|
| 30 s | 69 MB | 51 MB |
| 10 min | 171 MB | 160 MB |
| 60 min | 710 MB | 178 MB |
| 180 min | **1809 MB** | **197 MB** |

Con el archivo completo, la memoria crece en línea recta con la duración: un
archivo de 3 horas necesita casi 2 GB solo para el audio, antes de cargar el
modelo y de calcular el espectrograma. Por bloques, la memoria se estabiliza en
cuanto se llena el primer bloque.

Además, `decode_audio` de faster-whisper 1.2.1 falla con PyAV 19, que es la
versión que se instala hoy en Python 3.12 o superior: la función usa un
argumento que PyAV ya no acepta (`metadata_errors`). faster-whisper declara
`av>=11` sin límite superior, así que nada lo impide. Este proyecto no usa esa
función y fija las versiones en `uv.lock`.

### Cómo se controla

| Mecanismo | Dónde | Efecto |
|---|---|---|
| Decodificación incremental con PyAV, solo de la pista de audio | `audio.py` | Nunca se tiene el archivo completo en memoria; el video no se decodifica |
| Bloques de tamaño fijo (`TRANSCRIBIR_SEGUNDOS_BLOQUE`, 600 s) | `audio.py` | En memoria hay como máximo un bloque: unos 19 MB en PCM de 16 bits y 38 MB en `float32` |
| Corte en el punto más silencioso | `audio.py` | Bloques independientes sin partir palabras |
| Segmentos escritos a disco al momento | `subtitulos.py` | El texto no se acumula en memoria |
| Modelo cargado una sola vez | `cli.py` | Los pesos son un costo fijo, sin importar la duración ni la cantidad de archivos |
| `del` y `gc.collect()` entre bloques | `motor.py` | Libera el bloque anterior antes de leer el siguiente |
| Tope de memoria del contenedor (`mem_limit: 4g`) | `docker-compose.yml` | Si algo se sale de control, el contenedor no afecta al resto del equipo |

La memoria total queda aproximadamente así:

```text
memoria ≈ pesos del modelo (fijo) + 1 bloque de audio (fijo) + buffers de Whisper (fijo)
```

Ninguno de los términos depende de la duración del archivo. El tamaño del
bloque es configurable: un bloque más pequeño usa menos memoria y tiene más
cortes; uno más grande, al revés.

### Medición del flujo completo

Pruebas con el comando `transcribir` real y el modelo reemplazado por uno
simulado (la red de desarrollo no permitía descargar los pesos), sobre audios
de 30 s, 10 min, 60 min y 3 h. Así se mide todo lo que no es el modelo:
decodificación, bloques, VAD simulado y escritura.

| Duración | Bloques | Segmentos | Pico de memoria |
|---|---|---|---|
| 30 s | 1 | 10 | 64 MB |
| 10 min | 2 | 200 | 173 MB |
| 60 min | 7 | 1200 | 209 MB |
| 180 min | 19 | 3600 | 209 MB |

Entre 60 minutos y 3 horas la memoria no cambia. Además, los 3600 segmentos de
3 horas corresponden exactamente a uno cada 3 segundos (el patrón del audio de
prueba): los cortes entre bloques no perdieron ni duplicaron segmentos.

Con el modelo real hay que sumar el costo fijo de los pesos de `small`. El
comando `validar` mide el pico de memoria con el modelo real (ver VALIDACION.md).

## 5. Otras decisiones

- **Formato `.sub` SubViewer 2.0:** es un formato `.sub` estándar con tiempos de inicio y fin, que los reproductores cargan como subtítulos. Un formato propio, como `[inicio -> fin] texto`, sería legible pero no se podría usar como subtítulo.
- **Confirmación de sobrescritura:** `docker exec` sin `-it` no tiene terminal, así que no se puede preguntar. En ese caso el comando avisa, sugiere `-it` o `-f` y termina con código 1, sin tocar el archivo. No se cancela en silencio.
- **Dueño del `.sub`:** el contenedor corre como root. El `.sub` se deja con el mismo dueño que el archivo original para que en Linux el usuario pueda editarlo o borrarlo.
- **Modelo dentro de la imagen:** se descarga al construir (`MODELO_PRECARGADO`), así que en uso no hace falta internet. Los modelos que se pidan después se guardan en el volumen `modelos`.
- **uv:** gestiona el entorno con versiones exactas (`uv.lock`), así la imagen se construye igual siempre.
- **Contenedor en espera (`sleep infinity`):** el enunciado pide ejecutar con `docker exec`, así que el contenedor solo necesita estar vivo; no expone puertos ni servicios.

## 6. Diferencias con el proyecto de referencia

| Aspecto | Referencia | Este proyecto |
|---|---|---|
| Lectura del audio | Ruta completa a faster-whisper (todo el audio en memoria) | Decodificación por bloques: memoria constante |
| Versiones | Rangos abiertos (`av>=12`). Funciona en Python 3.11, pero en 3.12+ se instala PyAV 19 y `decode_audio` falla | Versiones exactas en `uv.lock`; no usa `decode_audio` |
| Modelo por defecto en CPU | `large-v3-turbo` | `small` (y `large-v3-turbo` en GPU) |
| Formato del `.sub` | Texto propio `[inicio -> fin] texto` | SubViewer 2.0, que los reproductores cargan |
| `.sub` existente sin terminal | Cancela y sale con código 0 | Avisa, sugiere `-it`/`-f` y sale con código 1 |
| Fallo a mitad de transcripción | Deja un `.sub` incompleto | Escribe en un temporal; el `.sub` anterior no se daña |
| Dueño del `.sub` en el host | root | El mismo del archivo original |
| Pruebas | No incluye | 22 pruebas automáticas + comando `validar` de punta a punta |
| Interfaz | CLI + Streamlit | Solo CLI, que es lo que pide el enunciado |
