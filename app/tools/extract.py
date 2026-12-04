"""Extracción de texto de las entregas (Excel/CSV, PDF, Word) — portado del JS.

Máximo 7000 caracteres por archivo para mantener los prompts cortos.
"""

from __future__ import annotations

import io
import re
from typing import Any

MAX_CHARS = 7000
SUPPORTED = ["xlsx", "xlsm", "csv", "pdf", "docx", "doc"]


def parse_student(file_name: str) -> dict[str, str]:
    """Extrae alumno e ID del nombre de Moodle: Apellido Nombre_ID_assignsubmission_file_..."""
    m = re.match(r"^(.+?)_(\d+)_assignsubmission_file_", file_name, re.I)
    if m:
        nombre = m.group(1).strip()
        return {"key": nombre + "_" + m.group(2), "name": nombre, "id": m.group(2)}
    base = re.sub(r"\.[^/.]+$", "", file_name)
    return {"key": base, "name": base, "id": ""}


def extraer_xlsx(data: bytes, tarea: str = "") -> str:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    txt = ""
    # La tarea de INVENTARIO solo evalúa la hoja 1-INVENTARIO. La hoja
    # 2-CÁLCULO (emisiones) y los escenarios pertenecen a la tarea siguiente.
    permitidas = {"1-inventario"} if tarea == "inventario" else None
    for ws in wb.worksheets:
        if permitidas and ws.title.strip().lower() not in permitidas:
            continue
        txt += f"[Hoja: {ws.title}]\n"
        for fila in ws.iter_rows(values_only=True):
            celdas = ["" if c is None else str(c) for c in fila]
            if any(c.strip() for c in celdas):
                txt += "\t".join(celdas) + "\n"
        txt += "\n"
    return txt


def valores_inventario(data: bytes) -> dict[str, Any]:
    """Valores etiquetados de la hoja 1-INVENTARIO para forzar la comparación."""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    ws = next((w for w in wb.worksheets if w.title.strip().lower() == "1-inventario"), None)
    if ws is None:
        return {}
    fila = None
    for r in range(1, min(ws.max_row, 60) + 1):
        if isinstance(ws.cell(r, 2).value, (int, float)):
            fila = r
            break
    if fila is None:
        return {}
    cols = [("B", "Agua (m3/año)"), ("C", "Electricidad (kWh/año)"),
            ("D", "Tipo combustible"), ("E", "Combustible (m3/año)"),
            ("F", "Papel (kg/año)"), ("G", "Envases (kg/año)"),
            ("H", "Vidrio (kg/año)"), ("I", "Orgánico (kg/año)"),
            ("J", "Otros residuos (kg/año)"), ("K", "Coche (km o L/año)"),
            ("L", "Vehículo eléctrico (km/año)"), ("M", "Autobús/barco (km/año)"),
            ("N", "Tren/metro (km/año)"), ("O", "Vuelo origen"), ("P", "Vuelo destino")]
    out: dict[str, Any] = {}
    for i, (col, etiqueta) in enumerate(cols, start=2):  # 1=A, 2=B, ...
        v = ws.cell(fila, i).value
        if v is not None and str(v).strip() != "":
            out[f"{etiqueta} [{col}{fila}]"] = v
    return out


def extraer_csv(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def extraer_pdf(data: bytes) -> str:
    try:
        import fitz
        doc = fitz.open(stream=data, filetype="pdf")
        txt = "\n".join(p.get_text("text") for p in doc)
        doc.close()
        return txt
    except Exception:
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                return "\n".join(p.extract_text() or "" for p in pdf.pages)
        except Exception as e:
            raise ValueError(f"No se pudo extraer texto del PDF: {e}") from e


def extraer_docx(data: bytes) -> str:
    from docx import Document
    doc = Document(io.BytesIO(data))
    partes = [p.text for p in doc.paragraphs if p.text.strip()]
    for tabla in doc.tables:
        for fila in tabla.rows:
            celdas = [c.text.strip() for c in fila.cells]
            if any(celdas):
                partes.append("\t".join(celdas))
    return "\n".join(partes)


def extraer_texto(nombre: str, data: bytes, ext: str, tarea: str = "") -> str:
    if ext in ("xlsx", "xlsm"):
        txt = extraer_xlsx(data, tarea)
    elif ext == "csv":
        txt = extraer_csv(data)
    elif ext == "pdf":
        txt = extraer_pdf(data)
    elif ext == "docx":
        txt = extraer_docx(data)
    elif ext == "xlsm":
        from . import carbon
        txt = carbon.texto_occc(data) or "[calculadora OCCC: no se encontró el Resum]"
    elif ext == "doc":
        raise ValueError(".doc binario no legible automáticamente; convierte a .docx")
    else:
        raise ValueError(f"Formato no soportado: .{ext}")
    return txt[:MAX_CHARS]


def procesar_entrega(nombre: str, data: bytes, tarea: str = "") -> dict[str, Any]:
    ext = nombre.rsplit(".", 1)[-1].lower() if "." in nombre else ""
    est = parse_student(nombre)
    return {
        **est, "fileName": nombre, "ext": ext,
        "text": extraer_texto(nombre, data, ext, tarea),
        "valores": valores_inventario(data) if tarea == "inventario" and ext in ("xlsx", "xlsm") else {},
    }
