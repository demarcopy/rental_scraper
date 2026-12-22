# Plataforma de Alquileres (v2)

Plataforma modular para recolectar, normalizar y almacenar publicaciones de alquiler desde múltiples portales con dos verticales diferenciados:

- **Vivienda permanente (`permanent`)**: alquiler mensual, gastos comunes, garantías y superficie.
- **Alquiler vacacional (`vacation`)**: estadías por fecha (`check_in`/`check_out`), huéspedes, tarifa por noche, cargos adicionales y valoraciones.

> **Estado actual (Step 2):** núcleo de ingesta completo + conector **InfoCasas v2** (soporta `permanent` y `vacation` leyendo fichas completas desde `fetchResult.searchFast` con paginación concurrente). Próximos pasos: segundo portal permanente y conectores vacacionales dedicados.

## Requisitos

- Python 3.12+
- Dependencias en `requirements.txt` (`httpx`, `beautifulsoup4`, `lxml`, `PyYAML`).

## Instalación

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Comandos principales

Listar conectores registrados:

```powershell
.\.venv\Scripts\python.exe main.py sources
```

Ver estadísticas de la base SQLite:

```powershell
.\.venv\Scripts\python.exe main.py stats
```

Ejecutar búsquedas configuradas en `configs/searches.yaml`:

```powershell
.\.venv\Scripts\python.exe main.py run --config configs/searches.yaml
```

Exportar datos desde SQLite a CSV o JSONL:

```powershell
.\.venv\Scripts\python.exe main.py export --vertical permanent --format csv --output data/exports/permanent.csv
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
