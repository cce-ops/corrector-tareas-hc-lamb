"""Verificación determinista de la hoja 2-CÁLCULO (fase 2).

Reglas tomadas de:
  · 1.2. Cálculo de la huella de carbono personal v2.pdf
  · DRAFT_Guia_visual_V2_Calculadora_OCCC_y_traspaso_2026.pdf
  · Factores d'emissió de la calculadora OCCC 2026 (hoja "Factors emissió OCCC")

Regla docente de alcances: Agua 3 · Electricidad 2 · Combustibles 1 ·
Residuos 3 · Transporte 3  (celdas A6:A10).
Salidas: Resum!E55/E44/E27/E52/E46 -> 2-CÁLCULO!C6:C10, total C11.
"""

from __future__ import annotations

import io
import re
from typing import Any

CATEGORIAS = ["Agua", "Electricidad", "Combustibles", "Residuos", "Transporte"]
ALCANCE_ESPERADO = [3, 2, 1, 3, 3]
RESUM_CELDAS = {"Agua": "E55", "Electricidad": "E44", "Combustibles": "E27",
                "Residuos": "E52", "Transporte": "E46"}

# Factores oficiales de la calculadora OCCC 2026 (kg CO2eq por unidad).
F_AGUA = 0.5169553873708913          # kg CO2eq / m3
F_ELECTRICIDAD = 0.258                # kg CO2eq / kWh (mix de xarxa 2025)
F_COMBUSTIBLE = {"gas natural": 2.12139, "gasoleo": 2.86767, "butano": 2.996,
                 "propano": 2.966, "glp": 2.98463, "fuel": 3.12696}
F_RESIDUOS = {"vidrio": 0.0305, "envases": 0.07781, "papel": 0.15987,
              "organico": 0.11498, "otros": 0.71647}

TOL = {"Agua": 0.05, "Electricidad": 0.25, "Combustibles": 0.25,
       "Residuos": 0.40, "Transporte": 0.40}


def _num(v: Any) -> float | None:
    try:
        if v is None or isinstance(v, bool) or str(v).strip() == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _wb(data: bytes):
    import openpyxl
    return openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)


def leer_calculo(data: bytes) -> dict[str, Any]:
    """Lee A6:C10 y C11 de 2-CÁLCULO."""
    wb = _wb(data)
    if "2-CÁLCULO" not in wb.sheetnames:
        wb.close()
        return {"filas": [], "total": None}
    ws = wb["2-CÁLCULO"]
    filas = []
    for i, r in enumerate(range(6, 11)):
        filas.append({"fila": r, "categoria": str(ws.cell(r, 2).value or "").strip(),
                      "alcance": _num(ws.cell(r, 1).value), "tco2": _num(ws.cell(r, 3).value)})
    total = _num(ws["C11"].value)
    wb.close()
    return {"filas": filas, "total": total}


def leer_inventario(data: bytes) -> dict[str, float]:
    """Cantidades físicas anuales de la primera fila de datos de 1-INVENTARIO."""
    wb = _wb(data)
    ws = next((w for w in wb.worksheets if w.title.strip().lower() == "1-inventario"), None)
    if ws is None:
        wb.close()
        return {}
    fila = next((r for r in range(1, min(ws.max_row, 60) + 1)
                 if isinstance(ws.cell(r, 2).value, (int, float))), None)
    if fila is None:
        wb.close()
        return {}
    cols = {2: "agua_m3", 3: "electricidad_kwh", 5: "combustible_m3",
            6: "papel_kg", 7: "envases_kg", 8: "vidrio_kg",
            9: "organico_kg", 10: "otros_kg", 11: "coche_km",
            12: "ev_km", 13: "bus_barco_km", 14: "tren_km"}
    out = {}
    for c, nombre in cols.items():
        v = _num(ws.cell(fila, c).value)
        if v is not None:
            out[nombre] = v
    out["combustible_tipo"] = str(ws.cell(fila, 4).value or "").strip().lower()
    out["vuelos"] = any(ws.cell(r, 15).value for r in range(fila, min(ws.max_row, 60) + 1))
    wb.close()
    return out


def leer_occc(data: bytes) -> dict[str, float]:
    """Subtotales del Resum de la calculadora OCCC (.xlsm)."""
    wb = _wb(data)
    if "Resum" not in wb.sheetnames:
        wb.close()
        return {}
    ws = wb["Resum"]
    out = {}
    for cat, celda in RESUM_CELDAS.items():
        v = _num(ws[celda].value)
        if v is not None:
            out[cat] = v
    wb.close()
    return out


def texto_occc(data: bytes) -> str:
    vals = leer_occc(data)
    if not vals:
        return ""
    return ("SUBTOTALES DE LA CALCULADORA OCCC del alumno (Resum):\n"
            + "\n".join(f"- {c}: {v:.5f} t CO2eq" for c, v in vals.items()) + "\n")


def esperados(inv: dict[str, Any]) -> dict[str, float | None]:
    """Emisiones esperadas en toneladas según los factores de la asignatura."""
    agua = inv.get("agua_m3")
    elec = inv.get("electricidad_kwh")
    gas = inv.get("combustible_m3")
    tipo = inv.get("combustible_tipo", "")
    factor = next((f for k, f in F_COMBUSTIBLE.items() if k in str(tipo)), F_COMBUSTIBLE["gas natural"])
    residuos = sum(inv.get(k + "_kg", 0.0) * f for k, f in F_RESIDUOS.items())
    return {
        "Agua": agua * F_AGUA / 1000 if agua is not None else None,
        "Electricidad": elec * F_ELECTRICIDAD / 1000 if elec is not None else None,
        "Combustibles": gas * factor / 1000 if gas is not None else None,
        "Residuos": residuos / 1000 if residuos else None,
        "Transporte": None,  # depende de tipo de vehículo, litros, ocupación e ICAO
    }


def verificar_documentos(inv: dict[str, Any], textos: list[str] | None = None) -> list[str]:
    """Coherencia con el documento de evidencias de fase 1, si se ha subido.

    Extrae los valores personales que el alumno calcula en su memoria y los
    compara con los que arrastra en 1-INVENTARIO de la fase 2.
    """
    fallos: list[str] = []
    for txt in (textos or []):
        if not txt:
            continue
        seccion = re.search(r"CONSUMO\s+DE\s+AGUA", txt, re.I)
        seg = txt[seccion.end(): seccion.end() + 900] if seccion else txt
        m = re.search(r"([\d.,]+)\s*m\s*[³3]\s*/?\s*año[^.]{0,60}personal(?:es)?", seg, re.I)
        if m and inv.get("agua_m3"):
            personal = float(m.group(1).replace(",", "."))
            if abs(personal - inv["agua_m3"]) > 0.01:
                fallos.append(f"Agua: el documento calcula {personal:g} m³/año personales pero "
                              f"1-INVENTARIO arrastra {inv['agua_m3']:g} m³ (total del hogar)")
        m = re.search(r"(?:es decir|computan|imputan|personal)[^.]{0,40}?([\d.,]+)\s*k\s*W\s*h\s*/?\s*año", txt, re.I)
        if m and inv.get("electricidad_kwh"):
            personal = float(m.group(1).replace(",", "."))
            if abs(personal - inv["electricidad_kwh"]) > 0.01:
                fallos.append(f"Electricidad: el documento calcula {personal:g} kWh/año personales pero "
                              f"1-INVENTARIO arrastra {inv['electricidad_kwh']:g} kWh (total del hogar)")
        if re.search(r"\b(?:26|veintiséis)\s+semanas\b", txt, re.I) and any(
                inv.get(k + "_kg") for k in F_RESIDUOS):
            fallos.append("Residuos: el documento indica que los kg corresponden a 26 semanas, "
                          "pero 1-INVENTARIO los usa como valor anual sin anualizar")
        break  # basta el primer documento con texto
    return fallos


def verificar(calculo: dict[str, Any], inv: dict[str, Any] | None = None,
              occc: dict[str, float] | None = None,
              textos: list[str] | None = None) -> dict[str, Any]:
    """Devuelve chequeos, fallos y un texto listo para inyectar en el prompt."""
    inv = inv or {}
    occc = occc or {}
    fallos: list[str] = []
    chequeos: list[dict[str, Any]] = []

    def add(nombre: str, ok: bool, detalle: str) -> None:
        chequeos.append({"nombre": nombre, "ok": ok, "detalle": detalle})
        if not ok:
            fallos.append(detalle)

    filas = calculo.get("filas") or []
    if not filas:
        return {"chequeos": [], "fallos": ["Falta la hoja 2-CÁLCULO con las cinco categorías."],
                "texto": "2-CÁLCULO no encontrada o vacía.", "n": 1}

    # 1) Alcances 3-2-1-3-3
    alcances = [f["alcance"] for f in filas]
    ok = alcances == ALCANCE_ESPERADO
    add("Alcances (3-2-1-3-3)", ok,
        f"Alcances incorrectos en A6:A10: encontrado {alcances}, esperado {ALCANCE_ESPERADO}"
        if not ok else "Alcances correctos: Agua 3 · Electricidad 2 · Combustibles 1 · Residuos 3 · Transporte 3")

    # 2) Categorías en orden
    cats = [f["categoria"] for f in filas]
    ok = cats == CATEGORIAS
    add("Categorías B6:B10", ok,
        f"Categorías incorrectas o desordenadas: {cats}" if not ok else "Categorías correctas y en orden")

    # 3) Valores numéricos, no negativos y en toneladas
    vals: dict[str, float] = {}
    for f in filas:
        cat, v = f["categoria"], f["tco2"]
        if v is None:
            add(f"Valor {cat}", False, f"{cat} (fila {f['fila']}) sin valor en t CO₂eq")
        elif v < 0:
            add(f"Valor {cat}", False, f"{cat} tiene un valor negativo ({v})")
        elif v > 100:
            add(f"Valor {cat}", False, f"{cat} = {v} parece estar en kg, no en toneladas")
        else:
            vals[cat] = v
    if vals:
        add("Valores en t CO₂eq", True, "Los cinco valores son numéricos, no negativos y en toneladas")

    # 4) Total C11 = suma C6:C10
    total = calculo.get("total")
    suma = round(sum(vals.values()), 5)
    if total is None:
        add("Total C11", False, "C11 no contiene el total")
    elif abs(total - suma) <= 0.00002:
        add("Total C11", True, f"C11 = {total:.5f} t coincide con la suma C6:C10")
    else:
        add("Total C11", False, f"C11 = {total} no coincide con la suma de C6:C10 = {suma:.5f}")

    # 5) Coherencia con la calculadora OCCC del alumno (si la ha subido)
    suma_occc = round(sum(occc.values()), 5) if occc else None
    if occc:
        for cat in CATEGORIAS:
            if cat in vals and cat in occc:
                diff = abs(vals[cat] - occc[cat])
                ok = diff <= max(0.001, occc[cat] * 0.01)
                add(f"Traspaso OCCC · {cat}", ok,
                    f"{cat}: 2-CÁLCULO tiene {vals[cat]:.5f} t pero Resum!{RESUM_CELDAS[cat]} "
                    f"tiene {occc[cat]:.5f} t (diferencia {diff:.5f} t)"
                    if not ok else f"{cat} coincide con Resum!{RESUM_CELDAS[cat]}")
        if suma_occc is not None and total is not None and abs(total - suma_occc) > 0.00002:
            # Es consecuencia de los fallos anteriores: se muestra pero NO cuenta
            # como fallo adicional (evita duplicar el mismo error).
            chequeos.append({
                "nombre": "Total de la actividad (no Resum!E13)", "ok": False, "informativo": True,
                "detalle": (f"C11 = {total} t, pero la suma de los cinco subtotales válidos de la "
                            f"OCCC es {suma_occc} t. No usar Resum!E13 como total: incluye "
                            f"categorías ajenas a la actividad."),
            })

    # 6) Coherencia con el inventario y los factores oficiales
    exp = esperados(inv)
    actividad = {"Agua": inv.get("agua_m3"), "Electricidad": inv.get("electricidad_kwh"),
                 "Combustibles": inv.get("combustible_m3"),
                 "Residuos": sum(inv.get(k + "_kg", 0) for k in F_RESIDUOS),
                 "Transporte": sum(inv.get(k, 0) for k in ("coche_km", "ev_km", "bus_barco_km", "tren_km"))
                              or inv.get("vuelos")}
    for cat in CATEGORIAS:
        v = vals.get(cat)
        act = actividad.get(cat)
        expected = exp.get(cat)
        if act and (v is None or v == 0):
            add(f"Coherencia inventario · {cat}", False,
                f"{cat}: el inventario declara actividad ({act} unidades) pero 2-CÁLCULO pone 0 o está vacío")
        elif not act and v and v > 0:
            add(f"Coherencia inventario · {cat}", False,
                f"{cat}: 2-CÁLCULO tiene {v} t pero el inventario no registra actividad de esa categoría")
        elif expected is not None and v is not None and expected > 0:
            dif = abs(v - expected) / expected
            if dif > TOL[cat]:
                unidad = {"Agua": "m³ × 0,51696 kg/m³", "Electricidad": "kWh × 0,258 kg/kWh",
                          "Combustibles": "m³ × factor del combustible",
                          "Residuos": "kg por fracción × factor OCCC"}[cat]
                add(f"Factor OCCC · {cat}", False,
                    f"{cat}: {v:.5f} t no cuadra con el inventario ({unidad} ≈ {expected:.5f} t)")

    # 7) Coherencia con el documento de evidencias de fase 1 (si se ha subido)
    for detalle in verificar_documentos(inv, textos):
        chequeos.append({"nombre": "Coherencia con documento de fase 1", "ok": False,
                         "detalle": detalle})
        fallos.append(detalle)

    texto = "VERIFICACIÓN DETERMINISTA DE 2-CÁLCULO (reglas de la asignatura):\n"
    texto += "\n".join(
        f"- [{('AVISO' if c.get('informativo') else ('OK' if c['ok'] else 'FALLO'))}] "
        f"{c['nombre']}: {c['detalle']}" for c in chequeos)
    texto += "\nLos AVISOS son informativos: NO los copies a `fallos` ni los cuentes como errores.\n"
    # Comparación generada por el servidor: impide que el modelo invoque celdas
    # inexistentes (p. ej. Resum!E58) o dé por válido un total que no lo es.
    detalles = [c["detalle"] for c in chequeos if not c["ok"]]
    comparacion = ("; ".join(detalles))[:900] if detalles else \
        "2-CÁLCULO coherente con la OCCC y con el inventario."
    compactas: list[str] = []
    for cat in CATEGORIAS:
        if cat in vals and cat in occc and abs(vals[cat] - occc[cat]) > max(0.001, occc[cat] * 0.01):
            compactas.append(f"{cat} {vals[cat]:.5f} t vs {occc[cat]:.5f} t en Resum!{RESUM_CELDAS[cat]}")
        elif cat in vals and exp.get(cat) and abs(vals[cat] - exp[cat]) / exp[cat] > TOL[cat]:
            compactas.append(f"{cat} {vals[cat]:.5f} t vs {exp[cat]:.5f} t esperado")
    if total is not None and suma_occc is not None and abs(total - suma_occc) > 0.00002:
        compactas.append(f"C11 {total:.5f} t vs {suma_occc:.5f} t válido")
    for f in fallos:
        if "documento" in f.lower() or "anualizar" in f.lower():
            compactas.append(f[:110])
    resumen = ("Incidencias verificadas: " + "; ".join(compactas))[:400] if compactas else \
        "Sin incidencias: 2-CÁLCULO coherente con la OCCC y el inventario."
    return {"chequeos": chequeos, "fallos": fallos, "texto": texto, "n": len(fallos),
            "valores": vals, "alcances": alcances, "total": total, "suma": suma,
            "comparacion": comparacion, "resumen": resumen,
            "emisionesVerificadas": suma_occc if suma_occc is not None else suma}
