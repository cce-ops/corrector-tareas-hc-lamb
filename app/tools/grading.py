"""Calificación con IA — portada de la lógica de corrector-feedback.html.

Compara los archivos del mismo alumno, evalúa la rúbrica y devuelve nota,
criterios, justificación, confianza, errores típicos y emisiones detectadas.
Cadena de modelos con 2 reintentos y ~3 s de espera.
"""

from __future__ import annotations

import difflib
import json
import re
import time
import unicodedata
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
    {"id": "c4", "nombre": "Documentación y trazabilidad", "desc": "Evidencias, unidades y reparto justificados; coherencia entre 1-INVENTARIO, la OCCC y 2-CÁLCULO. Los escenarios A/B están fuera de alcance en esta tarea."},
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
        "fallos": {"type": "ARRAY", "items": {"type": "STRING"}},
        "todoMal": {"type": "BOOLEAN"},
    },
    "required": ["nota", "criterios", "justificacion", "confianza", "revisarProfesor",
                 "fallos", "todoMal"],
}


def build_prompt(alumno: dict[str, Any], archivos: list[dict[str, Any]], tarea: str,
                 rubrica: list[dict[str, str]], verificacion_extra: str = "") -> str:
    textos = "\n".join(
        f'--- ARCHIVO: {f["fileName"]} ---\n{f.get("text", "") or "[no se pudo extraer texto]"}\n'
        for f in archivos
    )[:MAX_CHARS * 2]
    rub = "\n".join(f'- {c["nombre"]} (0-2): {c["desc"]}' for c in rubrica)
    errores_lista = (ERRORES_TIPICOS if tarea == "inventario"
                     else [e for e in ERRORES_TIPICOS
                           if "escenario" not in e.lower() and "anualizaci" not in e.lower()])
    valores: dict[str, Any] = {}
    for f in archivos:
        for k, v in (f.get("valores") or {}).items():
            valores[k] = v
    verificacion = ""
    if valores and tarea == "inventario":
        verificacion = (
            "VERIFICACIÓN AUTOMÁTICA — valores literales extraídos por el servidor de la hoja 1-INVENTARIO:\n"
            + "\n".join(f"- {k}: {v}" for k, v in valores.items())
            + "\n\nContrasta LITERALMENTE cada uno de estos números con los que el alumno calcula en el PDF. "
            "Si el PDF contiene un total del hogar y una parte personal distinta, y el Excel contiene el total, "
            "es una INCOHERENCIA: indícalo con ambos números. No des por válida la coincidencia sin haberlo comprobado.\n\n"
        )
    if tarea == "inventario":
        alcance = (
            "ALCANCE — IMPORTANTE: esta entrega es SOLO el INVENTARIO AMBIENTAL (Fase 1). "
            "Evalúa únicamente la hoja 1-INVENTARIO y el documento de inventario. "
            "NO evalues, NO comentes y NO cuentes como fallo la hoja 2-CÁLCULO, las emisiones en t CO₂eq, "
            "los escenarios A/B ni ningún cálculo de huella: eso se corrige en la tarea siguiente y está FUERA de alcance. "
            "Devuelve emisiones_tco2eq = null y no menciones que esas secciones estén vacías.\n\n"
        )
    else:
        alcance = (
            "ALCANCE — IMPORTANTE: esta entrega es la HUELLA DE CARBONO (Fase 2). "
            "Evalúa ÚNICAMENTE la hoja 2-CÁLCULO: alcances, toneladas de CO₂eq y su coherencia con "
            "1-INVENTARIO y con la calculadora OCCC. "
            "NO evalues, NO comentes y NO cuentes como fallo las hojas ESCENARIO A/B ni la fórmula de mejora: "
            "están FUERA de alcance en esta tarea. Devuelve emisiones_tco2eq con el total de C11.\n\n"
        )
    if tarea == "inventario":
        instruccion_2 = (
            "2. COMPARACIÓN OBLIGATORIA DATO A DATO. NUNCA escribas que 'coinciden plenamente' sin haber verificado cada número. "
            "Para cada dato del documento PDF, localiza su celda correspondiente en la hoja 1-INVENTARIO del Excel y cita AMBOS valores. "
            "Revisa explícitamente, como mínimo: agua (B14), electricidad (C14), gas/combustible (E14), las 5 fracciones de residuos (F14:J14), "
            "coche (K14), tren/metro (N14) y vuelos (O14:P15). "
            "ES UNA INCOHERENCIA y debe figurar en `fallos` y en `comparacionArchivos` si: el PDF calcula una parte personal distinta del total del hogar "
            "pero el Excel contiene el total; o si el alumno describe un reparto/anualización en el PDF que no aplicó al copiar el dato al Excel. "
            "Ejemplo de redacción correcta: 'Agua: PDF 16 m³ personales vs Excel 64 m³ (total hogar); electricidad: 333 kWh vs 1332 kWh; "
            "gas: 231 m³ vs 924 m³; residuos del PDF corresponden a 26 semanas y el Excel los copia sin anualizar'. "
            "Si hay UNA SOLA discrepancia, dilo: está prohibido responder 'coinciden plenamente'.\n"
        )
    else:
        instruccion_2 = (
            "2. FASE 2 — Verifica la hoja 2-CÁLCULO: los alcances deben ser 3-2-1-3-3 (Agua, Electricidad, "
            "Combustibles, Residuos, Transporte); C11 debe ser la suma de C6:C10; los valores deben estar en t CO₂eq, "
            "ser no negativos y ser coherentes con las cantidades físicas del inventario y con la calculadora OCCC "
            "(Resum!E55/E44/E27/E52/E46). Cita los números concretos. "
            "La verificación determinista del servidor que aparece arriba es VINCULANTE: reproduce cada FALLO en `fallos` "
            "y en `comparacionArchivos`, con las cifras indicadas, aunque la nota final sea alta.\n"
        )
    return (
        'Eres un profesor que corrige entregas universitarias de "Huella de Carbono y Economía Circular".\n\n'
        f"TAREA: {TAREA_LABEL.get(tarea, tarea)}\n"
        f"SUBGRUPO: {alumno.get('subgrupo','todos')}\n"
        f"ALUMNO: {alumno.get('name','')} (ID {alumno.get('id','')})\n\n"
        f"{alcance}"
        "RÚBRICA (califica cada criterio de 0 a 2: 0=no cumple, 1=parcial, 2=cumple):\n"
        f"{rub}\n\n"
        "ENTREGA DEL ALUMNO (contenido extraído de sus archivos adjuntos, uno por bloque):\n"
        f"{textos}\n\n"
        f"{verificacion}"
        f"{verificacion_extra}"
        "INSTRUCCIONES:\n"
        f"1. Evalúa cada criterio (0-2) de la rúbrica. NO calcules la nota final: el sistema aplica la escala generosa del profesorado.\n"
        f"{instruccion_2}"
        "3. Enumera en `fallos` CADA error concreto detectado (frases cortas, máx 8). Un fallo = un problema real y verificable: "
        "dato del hogar en lugar del personal, residuos sin anualizar, unidad incorrecta, celda sin rellenar, "
        "incoherencia entre PDF y Excel, fuente no justificada, etc. Si no hay fallos, devuelve []. "
        "Nunca incluyas en `fallos` algo que esté fuera del alcance indicado arriba. "
        "Marca `todoMal` en true solo si la entrega es casi totalmente incorrecta o está vacía.\n"
        "4. Devuelve SOLO un objeto JSON con: nota (pon 0, se ignorará), criterios [{nombre,nota,comentario}], "
        "justificacion (máx 4 líneas; DEBE citar con números cada fallo indicado en la verificación del servidor; "
        "está prohibido escribir 'ligeras discrepancias' u otras frases genéricas sin cifras), "
        "confianza (alta|media|baja), revisarProfesor (bool), "
        "erroresTypicos (de esta lista: "
        f"{json.dumps(errores_lista, ensure_ascii=False)}), emisiones_tco2eq (número o null), "
        "comparacionArchivos (máx 4 líneas, SIEMPRE con los números comparados, o '—' solo si no hay archivos que comparar), "
        "fallos (array de frases), todoMal (bool).\n"
        "5. Si falta información clave, marca confianza 'baja' y revisarProfesor true.\n"
        "6. IMPORTANTE: la generosidad se aplica ÚNICAMENTE a la nota final, que calcula el servidor con la escala del profesorado. "
        "Tu trabajo de feedback es riguroso y honesto: detecta y lista TODOS los errores reales aunque la nota final sea alta. "
        "No suavices, no omitas fallos y no inventes coincidencias. Responde únicamente el JSON."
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


_FIRMAS = {
    "electricidad": ("electricidad", "kwh"),
    "combustibles": ("combustible", "gas natural", "butano", "propano", "gasoleo", "gasoil"),
    "agua": ("agua", "m3"),
    "residuos": ("residuo", "papel", "envase", "vidrio", "organico", "resto"),
    "transporte": ("transporte", "coche", "vuelo", "avion", "tren", "metro"),
    "escenarios": ("escenario", "mejora", "reduccion"),
    "alcances": ("alcance",),
    "unidades": ("kg", "tonelada", "unidad"),
}


def _normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _firma(texto: str) -> str:
    """Categoría principal del fallo, para agrupar frases que dicen lo mismo."""
    n = _normalizar(texto)
    for k, palabras in _FIRMAS.items():
        if any(p in n for p in palabras):
            return k
    return ""


def fallos_parecidos(a: str, b: str) -> bool:
    """Dos frases de feedback dicen lo mismo (texto igual, contenido o similares)."""
    na, nb = _normalizar(a), _normalizar(b)
    if na == nb or na in nb or nb in na:
        return True
    return difflib.SequenceMatcher(None, na, nb).ratio() >= 0.35


def deduplicar_fallos(fallos: list[str]) -> list[str]:
    """Quita fallos repetidos por significado, conservando el más concreto.

    Dos frases sobre la misma categoría (p. ej. 'Discrepancia en Electricidad…'
    y 'Electricidad: 0,40227 t vs 0,34366 t…') cuentan como un solo fallo.
    Se conserva la que aporta más cifras, que suele ser la verificación
    determinista del servidor.
    """
    grupos: dict[str, list[str]] = {}
    sueltos: list[str] = []
    for f in fallos:
        firma = _firma(f)
        if firma:
            grupos.setdefault(firma, []).append(f)
        else:
            sueltos.append(f)
    out: list[str] = []
    for grupo in list(grupos.values()) + [sueltos]:
        vistos: list[str] = []
        for f in grupo:
            if any(fallos_parecidos(f, v) for v in vistos):
                actual = sum(c.isdigit() for c in f)
                previo = max(sum(c.isdigit() for c in v) for v in vistos)
                if actual > previo:
                    vistos = [f]
                continue
            vistos.append(f)
        out.extend(vistos)
    return out


def entregas_completas(archivos: list[dict[str, Any]], tarea: str = "") -> bool:
    """Entrega completa según la tarea.

    Fase 1 (inventario): documento (PDF/Word) + hoja (Excel/CSV).
    Fase 2 (huella): Excel de la actividad con 2-CÁLCULO + calculadora OCCC (.xlsm).
    """
    if not tarea:
        tarea = "hc" if any(f.get("calculo") or f.get("occc") for f in archivos) else "inventario"
    if tarea == "hc":
        calculo = any(f.get("calculo") for f in archivos)
        occc = any(f.get("occc") for f in archivos)
        if calculo or occc:
            return calculo and occc
        return sum(1 for f in archivos
                   if str(f.get("ext", "")).lower() in ("xlsx", "xlsm", "csv")) >= 2
    exts = {str(f.get("ext", "")).lower() for f in archivos}
    documento = bool(exts & {"pdf", "docx", "doc"})
    hoja = bool(exts & {"xlsx", "xlsm", "csv"})
    return documento and hoja


def nota_generosa(obj: dict[str, Any], archivos: list[dict[str, Any]],
                  fallos: list[str] | None = None, tarea: str = "") -> tuple[float, list[str], bool]:
    """Escala del profesorado (se aplica en servidor, la IA solo detecta fallos).

    - Entrega completa (documento + hoja): base 7.
    - Solo un archivo: 5.
    - Sin fallos: 10.
    - 1 fallo: 9 · 2 fallos: 8,5 (tirando al 9).
    - 3 o más fallos: 7.
    - Todo mal: 6 si entregó todo, 5 si solo un documento.
    """
    completo = entregas_completas(archivos, tarea)
    if fallos is None:
        fallos = [str(x).strip() for x in (obj.get("fallos") or []) if str(x).strip()]
    todo_mal = bool(obj.get("todoMal", False))
    if not completo:
        nota = 5.0
    elif todo_mal:
        nota = 6.0
    elif len(fallos) == 0:
        nota = 10.0
    elif len(fallos) == 1:
        nota = 9.0
    elif len(fallos) == 2:
        nota = 8.5
    else:
        nota = 7.0
    return nota, fallos, todo_mal


def normalizar_resultado(obj: dict[str, Any], rubrica: list[dict[str, str]],
                         archivos: list[dict[str, Any]] | None = None,
                         fallos_extra: list[str] | None = None, tarea: str = "") -> dict[str, Any]:
    archivos = archivos or []
    fallos = [str(x).strip() for x in (obj.get("fallos") or []) if str(x).strip()]
    for extra in (fallos_extra or []):
        extra = str(extra).strip()
        if extra and extra not in fallos:
            fallos.append(extra)
    fallos = deduplicar_fallos(fallos)[:8]
    nota, fallos, todo_mal = nota_generosa(obj, archivos, fallos, tarea)
    revisar = bool(obj.get("revisarProfesor", True)) or bool(fallos_extra) or len(fallos) >= 3
    confianza = obj.get("confianza") if obj.get("confianza") in ("alta", "media", "baja") else "baja"
    if fallos_extra and confianza == "alta":
        confianza = "media"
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
        "confianza": confianza,
        "revisar": revisar,
        "errores": obj.get("erroresTypicos") if isinstance(obj.get("erroresTypicos"), list) else [],
        "emisiones": float(emisiones) if emisiones is not None else None,
        "comparacion": str(obj.get("comparacionArchivos") or "—"),
        "fallos": fallos,
        "todoMal": todo_mal,
        "entregaCompleta": entregas_completas(archivos, tarea),
        "archivos": [f.get("fileName", "") for f in archivos],
    }
