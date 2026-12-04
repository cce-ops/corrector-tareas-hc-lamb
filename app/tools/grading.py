"""Calificación con IA — portada de la lógica de corrector-feedback.html.

Compara los archivos del mismo alumno, evalúa la rúbrica y devuelve nota,
criterios, justificación, confianza, errores típicos y emisiones detectadas.
Cadena de modelos con 2 reintentos y ~3 s de espera.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Callable

RUBRICA_INVENTARIO = [
    {"id": "c1", "nombre": "Datos reales y anualización", "desc": "Valores anuales propios con facturas/contador y conversión correcta de periodos."},
    {"id": "c2", "nombre": "Reparto proporcional", "desc": "Si comparte vivienda o vehículo, indica su fracción atribuible y el criterio."},
    {"id": "c3", "nombre": "Unidades y trazabilidad", "desc": "Unidades correctas (m³, kWh, kg, L), celdas verdes, fuentes verificables."},
    {"id": "c4", "nombre": "Evidencia y presentación", "desc": "Documento de 1-2 páginas, ordenado, con la anualización explicada."},
]
RUBRICA_HC = [
    {"id": "c1", "nombre": "1-INVENTARIO completado", "desc": "Celdas verdes (A2:A10, A14:P26) rellenas con datos anuales propios."},
    {"id": "c2", "nombre": "Traspaso a OCCC correcto", "desc": "Unidades y alcances correctos (3-2-1-3-3), sin doble conteo ni error de orden de fracciones de residuos."},
    {"id": "c3", "nombre": "Resultado en t CO₂eq", "desc": "Cinco categorías en 2-CÁLCULO (C6:C10), total C11, ≥3 decimales, sin usar Resum!E13."},
    {"id": "c4", "nombre": "Documentación y escenarios", "desc": "Evidencias y, si aplica, escenarios A/B con mejora calculada (base − escenario)."},
]
ERRORES_TIPICOS = [
    "Dato mensual introducido como anual (o litros como m³)",
    "Electricidad en euros (€) en lugar de kWh",
    "Residuos idénticos en todo el equipo (medias estadísticas)",
    "Huella casi cero (kg sin convertir a toneladas o filas vacías)",
    "Transporte duplicado o vehículo eléctrico contado dos veces",
    "Fórmula de mejora invertida (escenario − base)",
    "Error #DIV/0! en porcentaje de reducción",
    "Total base del equipo incorrecto (media en lugar de suma)",
    "Doble conteo de recargas del vehículo eléctrico en electricidad doméstica",
    "Falta anualización o reparto proporcional no justificado",
]
TAREA_LABEL = {"inventario": "Inventario Ambiental (Fase 1)", "hc": "Huella de Carbono (Fase 2)"}
MODELOS = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash",
           "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
REINTENTOS = 2
RETRASO = 3.0
MAX_CHARS = 7000

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "nota": {"type": "NUMBER"},
        "criterios": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "nombre": {"type": "STRING"}, "nota": {"type": "NUMBER"},
            "comentario": {"type": "STRING"}},
            "required": ["nombre", "nota", "comentario"]}},
        "justificacion": {"type": "STRING"},
        "confianza": {"type": "STRING", "enum": ["alta", "media", "baja"]},
        "revisarProfesor": {"type": "BOOLEAN"},
        "erroresTypicos": {"type": "ARRAY", "items": {"type": "STRING"}},
        "emisiones_tco2eq": {"type": "NUMBER"},
        "comparacionArchivos": {"type": "STRING"},
    },
    "required": ["nota", "criterios", "justificacion", "confianza", "revisarProfesor"],
}


def build_prompt(alumno: dict[str, Any], archivos: list[dict[str, Any]], tarea: str,
                 rubrica: list[dict[str, str]]) -> str:
    textos = "\n".join(
        f'--- ARCHIVO: {f["fileName"]} ---\n{f.get("text", "") or "[no se pudo extraer texto]"}\n'
        for f in archivos
    )[:MAX_CHARS * 2]
    rub = "\n".join(f'- {c["nombre"]} (0-2): {c["desc"]}' for c in rubrica)
    return (
        'Eres un profesor que corrige entregas universitarias de "Huella de Carbono y Economía Circular".\n\n'
        f"TAREA: {TAREA_LABEL.get(tarea, tarea)}\n"
        f"SUBGRUPO: {alumno.get('subgrupo','todos')}\n"
        f"ALUMNO: {alumno.get('name','')} (ID {alumno.get('id','')})\n\n"
        "RÚBRICA (califica cada criterio de 0 a 2: 0=no cumple, 1=parcial, 2=cumple):\n"
        f"{rub}\n\n"
        "ENTREGA DEL ALUMNO (contenido extraído de sus archivos adjuntos, uno por bloque):\n"
        f"{textos}\n\n"
        "INSTRUCCIONES:\n"
        f"1. Evalúa cada criterio (0-2) y calcula la nota sobre 10 = (suma / {len(rubrica)*2}) * 10, redondeada a 1 decimal.\n"
        "2. Compara explícitamente los archivos del mismo alumno (por ejemplo, los datos del Excel frente al documento de inventario): "
        "detecta incoherencias, valores que no cuadran, unidades distintas o datos faltantes en un archivo pero presentes en otro.\n"
        "3. Devuelve SOLO un objeto JSON con: nota, criterios [{nombre,nota,comentario}], justificacion (máx 4 líneas), "
        "confianza (alta|media|baja), revisarProfesor (bool), erroresTypicos (de esta lista: "
        f"{json.dumps(ERRORES_TIPICOS, ensure_ascii=False)}), emisiones_tco2eq (número o null), "
        "comparacionArchivos (máx 3 líneas o '—').\n"
        "4. Si falta información clave, marca confianza 'baja' y revisarProfesor true.\n"
        "5. Sé estricto pero justo. Responde únicamente el JSON."
    )


def _call_model(api_key: str, modelo: str, prompt: str) -> dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 1200,
                             "responseMimeType": "application/json", "responseSchema": SCHEMA},
    }).encode("utf-8")
    req = urllib.request.Request(url + "?key=" + api_key, data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detalle = ""
        try:
            detalle = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code}: {detalle}") from e
    texto = ""
    try:
        texto = data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError):
        pass
    if not texto:
        raise RuntimeError("Respuesta vacía")
    ini, fin = texto.find("{"), texto.rfind("}")
    return json.loads(texto[ini:fin + 1] if ini >= 0 and fin > ini else texto)


def call_with_retries(api_key: str, modelos: list[str], prompt: str,
                      on_progress: Callable | None = None) -> dict[str, Any]:
    for modelo in modelos:
        for intento in range(REINTENTOS):
            if on_progress:
                on_progress(f"Probando {modelo} (intento {intento+1}/{REINTENTOS})…")
            try:
                return _call_model(api_key, modelo, prompt)
            except Exception:
                if intento < REINTENTOS - 1:
                    time.sleep(RETRASO * (intento + 1))
    raise RuntimeError("No se pudo obtener respuesta de la IA tras todos los modelos y reintentos.")


def normalizar_resultado(obj: dict[str, Any], rubrica: list[dict[str, str]]) -> dict[str, Any]:
    nota = float(obj.get("nota") or 0)
    nota = max(0, min(10, round(nota, 1)))
    crit = obj.get("criterios") or []
    while len(crit) < len(rubrica):
        crit.append({"nombre": rubrica[len(crit)]["nombre"], "nota": 0, "comentario": ""})
    for c in crit[:len(rubrica)]:
        c["nota"] = max(0, min(2, float(c.get("nota") or 0)))
        c["comentario"] = str(c.get("comentario") or "")
    emisiones = obj.get("emisiones_tco2eq")
    return {
        "nota": nota, "criterios": crit[:len(rubrica)],
        "justificacion": str(obj.get("justificacion") or ""),
        "confianza": obj.get("confianza") if obj.get("confianza") in ("alta", "media", "baja") else "baja",
        "revisar": bool(obj.get("revisarProfesor", True)),
        "errores": obj.get("erroresTypicos") if isinstance(obj.get("erroresTypicos"), list) else [],
        "emisiones": float(emisiones) if emisiones is not None else None,
        "comparacion": str(obj.get("comparacionArchivos") or "—"),
    }
