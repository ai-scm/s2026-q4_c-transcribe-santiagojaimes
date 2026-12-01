# Servicio local de transcripción de audio/video (Whisper + Docker)

Herramienta dockerizada que transcribe archivos `.mp4` y `.mp3` a subtítulos
`.sub` con marcas de tiempo, usando **faster-whisper** de forma 100 % local:
sin APIs ni servicios externos, y sin instalar Python ni Whisper en el host.

```text
/media/reunion.mp4  ->  /media/reunion.sub
```

- **Backend:** faster-whisper (CTranslate2), cuantizado a `int8` en CPU.
- **Modelo por defecto:** `small` en CPU y `large-v3-turbo` si hay GPU (configurable).
- **Idioma por defecto:** español (`es`), configurable o con detección automática.
- **Memoria acotada:** el audio se decodifica y transcribe por bloques de 10 minutos, así que
  un archivo de 3 horas usa la misma memoria que uno de 15 minutos.
- **Salida:** formato SubViewer 2.0 (`.sub`), que abren VLC, MPV y otros reproductores.

La justificación del modelo y del manejo de memoria está en
[docs/DISENO.md](docs/DISENO.md), y las pruebas en [docs/VALIDACION.md](docs/VALIDACION.md).

---

## Guía de inicio rápido

Requisitos en el host: **Docker** con el plugin **docker compose**. Nada más.

### 1. Construir la imagen e iniciar el contenedor

```bash
git clone <url-del-repositorio>
cd s2026-q4_c-transcribe-santiagojaimes

docker compose up -d --build
```

La construcción instala Python, faster-whisper y sus dependencias con **uv**, y
descarga el modelo `small` dentro de la imagen. Con eso, transcribir no
requiere internet. La primera construcción tarda unos minutos.

### 2. Copiar los archivos a la carpeta `media/`

La carpeta `./media` del proyecto está montada en `/media` dentro del contenedor:

```bash
cp ~/Videos/reunion.mp4 media/
```

### 3. Transcribir

```bash
docker exec transcriptor transcribir /media/reunion.mp4
```

El resultado queda en `media/reunion.sub` en el host, junto al archivo original
y con el mismo dueño (no queda como `root`).

Durante el proceso se muestra el avance por bloque y la memoria usada:

```text
Modelo: small | dispositivo: cpu (int8) | idioma: es | bloque: 600 s | VAD: sí
Cargando modelo (la primera vez se descarga y puede tardar)...
Transcribiendo: /media/reunion.mp4
  bloque 1: 00:09:47 / 01:12:30 (13 %) | <segmentos> segmentos | memoria <MB> MB
  bloque 2: 00:19:51 / 01:12:30 (27 %) | <segmentos> segmentos | memoria <MB> MB
  ...
Listo: /media/reunion.sub | <segmentos> segmentos | 01:12:30 de audio en <tiempo> (<N>x tiempo real) | pico de memoria <MB> MB
```

La memoria se mantiene casi igual de un bloque a otro; la velocidad depende del equipo y del modelo.

### 4. Detener o borrar el contenedor

```bash
docker compose stop        # detener
docker compose down        # borrar el contenedor (el volumen de modelos se conserva)
docker compose down -v     # borrar también los modelos descargados
```

---

## Uso del comando `transcribir`

```bash
# Básico
docker exec transcriptor transcribir /media/pelicula.mp4

# Si el .sub ya existe: preguntar antes de sobrescribir (requiere -it)
docker exec -it transcriptor transcribir /media/pelicula.mp4

# Sobrescribir sin preguntar
docker exec transcriptor transcribir -f /media/pelicula.mp4

# Otro idioma, o detección automática
docker exec transcriptor transcribir -l en /media/talk.mp4
docker exec transcriptor transcribir -l auto /media/video.mp4

# Otro modelo (se descarga la primera vez y queda en el volumen de modelos)
docker exec transcriptor transcribir -m medium /media/entrevista.mp3

# Varios archivos con una sola carga del modelo
docker exec transcriptor transcribir /media/parte1.mp3 /media/parte2.mp4
```

| Opción | Descripción | Por defecto |
|---|---|---|
| `-f`, `--forzar`, `--force` | Sobrescribe el `.sub` existente sin preguntar | no |
| `-m`, `--modelo` | `tiny`, `base`, `small`, `medium`, `large-v3`, `large-v3-turbo`... | `auto` |
| `-l`, `--idioma` | Código de idioma (`es`, `en`, `pt`...) o `auto` | `es` |
| `--dispositivo` | `auto`, `cpu` o `cuda` | `auto` |
| `--compute-type` | `int8`, `int8_float16`, `float16`, `float32` | `auto` |
| `--beam-size` | Tamaño del beam search (más alto: algo mejor y más lento) | `5` |
| `--bloque SEG` | Segundos de audio que se procesan a la vez | `600` |
| `--sin-vad` | Desactiva el filtro de voz (VAD) | VAD activo |

**Si el `.sub` ya existe:**
- Con `docker exec -it`, el comando pregunta `¿Desea sobrescribirlo? [s/N]`.
- Sin `-it` no hay terminal para responder: avisa, no toca el archivo y termina con código 1.
- Con `-f` lo sobrescribe directamente.

**Códigos de salida:** `0` todo bien · `1` algún archivo falló o se omitió · `2` uso incorrecto.

---

## Configuración

Los valores por defecto se definen en `docker-compose.yml` y cada opción del
comando los puede sobrescribir en una ejecución puntual.

| Variable | Por defecto | Descripción |
|---|---|---|
| `WHISPER_MODEL` | `auto` | `small` en CPU, `large-v3-turbo` en GPU |
| `WHISPER_LANGUAGE` | `es` | Idioma, o `auto` para detectarlo |
| `WHISPER_DEVICE` | `auto` | `cpu`, `cuda` o `auto` |
| `WHISPER_COMPUTE_TYPE` | `auto` | `int8` en CPU, `float16` en GPU |
| `WHISPER_BEAM_SIZE` | `5` | Beam search |
| `WHISPER_CPU_THREADS` | `0` | Hilos de CPU (0 = automático) |
| `WHISPER_VAD` | `true` | Filtro de silencios (Silero VAD) |
| `TRANSCRIBIR_SEGUNDOS_BLOQUE` | `600` | Audio que se tiene en memoria a la vez |

Argumento de construcción: `MODELO_PRECARGADO` (por defecto `small`) define qué
modelo se descarga dentro de la imagen. Por ejemplo:

```bash
docker compose build --build-arg MODELO_PRECARGADO=large-v3-turbo
```

Después de cambiar `docker-compose.yml`, aplica los cambios con `docker compose up -d`.

---

## Formato del archivo `.sub`

Se usa **SubViewer 2.0**, el formato `.sub` de texto con tiempos
(`horas:minutos:segundos.centésimas`):

```text
[INFORMATION]
[TITLE]reunion
[AUTHOR]transcribir (faster-whisper small)
[SOURCE]reunion.mp4
...
[END INFORMATION]
[SUBTITLE]
[COLF]&HFFFFFF,[STYLE]bd,[SIZE]18,[FONT]Arial

00:00:01.20,00:00:04.80
Buenos días a todos, empecemos con la reunión.

00:00:05.10,00:00:08.95
El primer punto es el avance del proyecto.
```

Para verlo como subtítulo: `vlc media/reunion.mp4 --sub-file media/reunion.sub`.

---

## Pruebas

**Pruebas automáticas** (no descargan modelos, tardan unos 20 segundos):

```bash
docker exec transcriptor pytest -q /app/tests
```

**Validación de punta a punta** con un archivo real con voz en español. Genera
versiones corta, media (10 min) y larga (60 min), transcribe cada una, mide la
memoria y revisa los `.sub`:

```bash
cp ~/Videos/muestra.mp4 media/
docker exec transcriptor validar /media/muestra.mp4

# Prueba de 3 horas
docker exec transcriptor validar /media/muestra.mp4 --largo-min 180
```

El reporte queda en `media/validacion/REPORTE.md`. Más detalles en [docs/VALIDACION.md](docs/VALIDACION.md).

---

## Estructura del proyecto

```text
.
├── Dockerfile              # Imagen: Python 3.12 + uv + faster-whisper + modelo precargado
├── docker-compose.yml      # Contenedor, volúmenes y configuración
├── pyproject.toml          # Dependencias y comandos (transcribir, validar)
├── uv.lock                 # Versiones exactas de las dependencias
├── src/transcriptor/
│   ├── cli.py              # Comando transcribir
│   ├── config.py           # Variables de entorno y valores "auto"
│   ├── audio.py            # Decodificación por bloques (memoria acotada)
│   ├── motor.py            # Transcripción bloque a bloque con faster-whisper
│   ├── subtitulos.py       # Escritura y lectura del .sub (SubViewer 2.0)
│   ├── memoria.py          # Medición de memoria desde /proc
│   └── validar.py          # Comando validar (pruebas de punta a punta)
├── tests/                  # Pruebas con pytest y un modelo simulado
├── docs/
│   ├── DISENO.md           # Justificación del modelo/backend y control de memoria
│   └── VALIDACION.md       # Pruebas, mediciones y cómo reproducirlas
└── media/                  # Carpeta montada en /media (ignorada por git)
```

---

## Solución de problemas

| Síntoma | Causa y solución |
|---|---|
| `Error: no such container: transcriptor` | El contenedor no está corriendo: `docker compose up -d` |
| `no existe el archivo '/media/...'` | El archivo no está en `./media` del proyecto, o el nombre tiene otra mayúscula o extensión |
| `Aviso: el archivo ... ya existe` y no pregunta | Faltó `-it` en `docker exec`; o usa `-f` |
| `No se detectó voz en el archivo` | El audio no tiene voz o está muy bajo; prueba con `--sin-vad` |
| Error de memoria (código 137) | Bájale a `--bloque` (por ejemplo 300) o usa un modelo más pequeño |
| La transcripción es lenta | Usa un modelo más pequeño (`-m base`), o una GPU con `large-v3-turbo` |
| `permission denied` con docker | Agrega tu usuario al grupo docker: `sudo usermod -aG docker $USER` y vuelve a iniciar sesión |
