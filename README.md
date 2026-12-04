# Corrector de Tareas — Huella de Carbono (LAMB)

Migración de `cce-ops/corrector-tareas-hc` (un único HTML con librerías CDN) a la
plantilla `lamb-tool-template`: **Python 3.12 + FastAPI + Jinja2 + SQLite + LTI 1.1**.

Herramienta de feedback docente para evaluar entregas de Inventario Ambiental
(Fase 1) y Huella de Carbono (Fase 2, subgrupos M31–M34).

## Funciones (todas las del original)

- **Pestañas por tarea y subgrupo**: Inventario, M31, M32, M33, M34, Todos y Dashboard Global.
- Subida de **varios archivos de varios alumnos** en formatos mixtos (Excel .xlsx/.xlsm/.csv, PDF, Word .docx/.doc) con extracción de texto en servidor (SheetJS/openpyxl/pdf.js/PyMuPDF/python-docx).
- **Agrupación por alumno** desde nombres de Moodle (`Apellido Nombre_ID_assignsubmission_file_...`).
- **Calificación con IA** (BYOK Gemini): 4 criterios con comentarios, justificación, confianza, bandera de revisión, errores típicos, emisiones detectadas, **fallos concretos** y **comparación entre los archivos del mismo alumno** (Excel vs documento de inventario).
- **Escala generosa del profesorado** (se aplica en servidor, no la decide la IA): entrega completa (documento + hoja) = base 7; solo un archivo = 5; sin fallos = 10; 1 fallo = 9; 2 fallos = 8,5; 3 o más = 7; todo mal pero entregado todo = 6; todo mal con un solo archivo = 5.
- **Fase 2 — verificación de `2-CÁLCULO`** con las reglas de la asignatura (ficha 1.2 y guía visual V2): alcances `3-2-1-3-3` en A6:A10, C11 = suma C6:C10, toneladas no negativas y en t CO₂eq, traspaso desde `Resum!E55/E44/E27/E52/E46` de la calculadora OCCC (si se sube el `.xlsm`) y coherencia con las cantidades del inventario mediante los factores oficiales (agua 0,51696 kg/m³, electricidad 0,258 kg/kWh, gas natural 2,12139 kg/Nm³, residuos por fracción). Cada fallo determinista se muestra en la tabla y cuenta para la nota.
- Cadena de **5 modelos** con **2 reintentos** y ~3 s de espera antes de pasar al siguiente.
- **Tabla de notas** y **detalle** por entrega.
- **Informe profesorado**: nota media, regla del 1/4 (≥25 % con 10), errores típicos frecuentes y entregas a revisar.
- **Dashboard global** con 4 gráficas (notas, notas por tarea/subgrupo, errores, emisiones).
- **Exportación Excel** (3 hojas: resultados, informe y errores típicos).
- Opción de feedback al alumno desde el principio o tras cerrar la entrega.

## Estructura

| Módulo | Contenido |
|--------|-----------|
| `app/tools/extract.py` | Extracción de archivos y parseo de nombres Moodle |
| `app/tools/carbon.py` | Verificación determinista de `2-CÁLCULO`: alcances 3-2-1-3-3, total C11, factores OCCC y coherencia con el inventario |
| `app/tools/grading.py` | Rúbricas, prompts, cadena de modelos y normalización |
| `app/routers/tools.py` | Rutas `/demo/*` y `/tools/*` |

## Puesta en marcha

```bash
pip install openpyxl pymupdf python-docx python-multipart
cp .env.example .env
set -a; . .env; set +a
uvicorn app.main:app --host 127.0.0.1 --port 8080
```

Prueba sin LMS: `http://localhost:8080/demo/corrector`.

## Licencia

GPL-3.0 (plantilla LAMB).
