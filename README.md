# Alquileres Montevideo (v2)

Plataforma modular multi-portal para recolectar, filtrar y almacenar publicaciones de alquiler para vivienda permanente en **Montevideo**, con perfiles de búsqueda reutilizables y una interfaz web local para pruebas.

> **Estado actual:** núcleo de ingesta incremental sobre SQLite + perfiles con filtros en 2 niveles (`configs/searches.yaml`) + conectores **InfoCasas v2** y **Gallito Luis** + comparador web local con fotos, niveles de optimalidad y modo revisión rápida.

## Requisitos

- Python 3.12+
- Dependencias en `requirements.txt` (`httpx`, `beautifulsoup4`, `lxml`, `PyYAML`).

## Instalación

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Perfiles y filtros (`configs/searches.yaml`)

Cada perfil en `configs/searches.yaml` define:
- **`params`**: filtros aplicados directo en la consulta/URL del portal (ciudad, tipo de propiedad, dormitorios, barrio opcional, `max_pages`).
- **`filters`**: red de seguridad común a todos los portales aplicada antes de guardar en SQLite (`cities`, `property_types`, `bedrooms_min`/`bedrooms_max`, `max_price_uyu`, `exclude_neighborhoods`, etc.).

También podés crear y guardar nuevos perfiles directamente desde la interfaz web.

## Comandos principales

```powershell
# Ver conectores activos
.\.venv\Scripts\python.exe main.py sources

# Ver perfiles guardados en configs/searches.yaml
.\.venv\Scripts\python.exe main.py profiles

# Ejecutar perfiles habilitados (o uno puntual con --search)
.\.venv\Scripts\python.exe main.py run --max-pages 3
.\.venv\Scripts\python.exe main.py run --search montevideo_1dorm_aptos --max-pages 3

# Ver estadísticas de la base SQLite
.\.venv\Scripts\python.exe main.py stats

# Exportar a CSV o JSONL
.\.venv\Scripts\python.exe main.py export --format csv --output data/exports/montevideo.csv

# Abrir la interfaz web local de pruebas (http://127.0.0.1:8000)
.\.venv\Scripts\python.exe main.py serve --port 8000
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
