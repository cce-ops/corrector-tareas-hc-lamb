"""Corrector de Tareas — Huella de Carbono (feedback docente) — rutas demo y LTI."""

from __future__ import annotations

from fastapi import APIRouter, Request, UploadFile, File
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates

from .. import sessions
from ..tools import carbon, extract, grading as G

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

_SESSIONS: dict[str, dict] = {}


def _key(request: Request, demo: bool) -> str:
    return "demo" if demo else sessions.resolve_session(request)["token"]


def _state(request: Request, demo: bool) -> dict:
    k = _key(request, demo)
    if k not in _SESSIONS:
        _SESSIONS[k] = {"files": [], "results": [], "subgrupos": {}}
    return _SESSIONS[k]


def _ctx(request: Request, demo: bool) -> dict:
    return {"session_token": "demo" if demo else sessions.resolve_session(request)["token"]}


@router.get("/tools", response_class=HTMLResponse)
def tools_page(request: Request):
    return templates.TemplateResponse(request, "corrector.html", _ctx(request, False))

@router.get("/demo/corrector", response_class=HTMLResponse)
def demo_page(request: Request):
    return templates.TemplateResponse(request, "corrector.html", _ctx(request, True))


@router.get("/demo/datos")
def demo_datos():
    return JSONResponse({"rubricas": {"inventario": G.RUBRICA_INVENTARIO, "hc": G.RUBRICA_HC},
                         "errores": G.ERRORES_TIPICOS, "modelos": G.MODELOS,
                         "subgrupos": ["M31", "M32", "M33", "M34"]})


@router.post("/demo/subir")
async def demo_subir(request: Request, files: list[UploadFile] = File(...),
                     tarea: str = "inventario", subgrupo: str = "todos"):
    state = _state(request, True)
    anyadidos = []
    for f in files:
        data = await f.read()
        try:
            info = extract.procesar_entrega(f.filename or "archivo", data, tarea)
            info["tarea"] = tarea
            info["subgrupo"] = subgrupo
            if tarea == "hc" and info["ext"] in ("xlsx", "xlsm"):
                calc = carbon.leer_calculo(data)
                inv = carbon.leer_inventario(data)
                occ = carbon.leer_occc(data)
                if calc["filas"]:
                    info["calculo"] = calc
                    info["inv"] = inv
                if occ:
                    info["occc"] = occ
            state["files"].append(info)
            state["subgrupos"][info["key"]] = subgrupo
            anyadidos.append({"nombre": info["name"], "id": info["id"], "chars": len(info["text"])})
        except Exception as e:
            anyadidos.append({"nombre": f.filename, "error": str(e)})
    return JSONResponse({"ok": True, "anadir": anyadidos, "total": len(state["files"])})


@router.get("/demo/alumnos")
def demo_alumnos(request: Request, tarea: str = "inventario", subgrupo: str = "todos"):
    state = _state(request, True)
    mapa: dict[str, dict] = {}
    for f in state["files"]:
        if f["tarea"] != tarea:
            continue
        if tarea == "hc" and subgrupo != "todos" and f["subgrupo"] not in (subgrupo, "todos"):
            continue
        if f["key"] not in mapa:
            mapa[f["key"]] = {"key": f["key"], "nombre": f.get("studentName") or f.get("name") or f.get("fileName",""),
                              "id": f.get("studentId") or f.get("id",""), "subgrupo": f["subgrupo"],
                              "archivos": []}
        mapa[f["key"]]["archivos"].append({"nombre": f["fileName"], "ext": f["ext"],
                                           "chars": len(f.get("text", "")), "error": f.get("textErr", "")})
    return JSONResponse({"alumnos": list(mapa.values()), "archivos": len(state["files"])})


@router.post("/demo/limpiar")
async def demo_limpiar(request: Request):
    _SESSIONS["demo"] = {"files": [], "results": [], "subgrupos": {}}
    return JSONResponse({"ok": True})


@router.post("/demo/calificar")
async def demo_calificar(request: Request):
    b = await request.json()
    state = _state(request, True)
    api_key = b.get("api_key", "")
    if not api_key:
        return JSONResponse({"error": "Introduce tu API Key de Gemini."}, status_code=400)
    modelos = b.get("modelos") or G.MODELOS
    tarea = b.get("tarea", "inventario")
    subgrupo = b.get("subgrupo", "todos")
    rubrica = G.RUBRICA_INVENTARIO if tarea == "inventario" else G.RUBRICA_HC

    alumnos: dict[str, dict] = {}
    for f in state["files"]:
        if f["tarea"] != tarea:
            continue
        if tarea == "hc" and subgrupo != "todos" and f["subgrupo"] not in (subgrupo, "todos"):
            continue
        k = f["key"]
        if k not in alumnos:
            alumnos[k] = {"key": k, "name": f.get("studentName") or f.get("name") or f.get("fileName",""),
                          "id": f.get("studentId") or f.get("id",""), "subgrupo": f["subgrupo"],
                          "tarea": tarea, "archivos": []}
        alumnos[k]["archivos"].append(f)

    logs = []
    for al in alumnos.values():
        logs.append(f"{al['name']} ({al['subgrupo']})")
        ver = None
        if tarea == "hc":
            calc = next((f["calculo"] for f in al["archivos"] if f.get("calculo")), {"filas": []})
            inv = next((f["inv"] for f in al["archivos"] if f.get("inv")), {})
            occ = next((f["occc"] for f in al["archivos"] if f.get("occc")), {})
            textos = [f.get("text", "") for f in al["archivos"]
                      if f.get("ext") in ("pdf", "docx", "doc")]
            ver = carbon.verificar(calc, inv, occ, textos)
            logs.append(f"  verificación 2-CÁLCULO: {ver['n']} fallo(s) deterministas")
        prompt = G.build_prompt(al, al["archivos"], tarea, rubrica,
                                ver["texto"] if ver else "")
        try:
            obj = G.call_with_retries(api_key, modelos, prompt, lambda m: logs.append("  " + m))
            if ver:
                avisos = [c["detalle"] for c in ver["chequeos"] if c.get("informativo")]
                if avisos:
                    obj = {**obj, "fallos": [f for f in (obj.get("fallos") or [])
                                             if not any(G.fallos_parecidos(f, a) for a in avisos)]}
            res = G.normalizar_resultado(obj, rubrica, al["archivos"],
                                         ver["fallos"] if ver else [], tarea)
        except Exception as e:
            fallos = list(ver["fallos"]) if ver else []
            res = {"nota": 0, "criterios": [{"nombre": c["nombre"], "nota": 0, "comentario": ""} for c in rubrica],
                   "justificacion": f"No se pudo calificar: {e}", "confianza": "baja", "revisar": True,
                   "errores": [], "emisiones": None, "comparacion": "—", "fallos": fallos, "todoMal": False,
                   "entregaCompleta": G.entregas_completas(al["archivos"], tarea),
                   "archivos": [f.get("fileName", "") for f in al["archivos"]]}
        if ver:
            res["verificacion"] = {"chequeos": ver["chequeos"], "n": ver["n"],
                                   "valores": ver["valores"], "alcances": ver["alcances"],
                                   "total": ver["total"]}
            res["emisionesVerificadas"] = ver["emisionesVerificadas"]
            if ver["fallos"]:
                # La comparación la fija el servidor: nunca el modelo inventando celdas.
                res["comparacion"] = ver["comparacion"]
                # La justificación usa las cifras verificadas y descarta frases
                # genéricas del modelo tipo "ligeras discrepancias".
                ia_just = str(res.get("justificacion") or "")
                vago = any(p in ia_just.lower() for p in
                           ("ligeras", "ligera", "pequeños fallos", "en su mayor parte"))
                if vago or not any(ch.isdigit() for ch in ia_just):
                    ia_just = ""
                res["justificacion"] = (ver["resumen"] + (" " + ia_just if ia_just else "")).strip()
        res.update({"key": al["key"], "nombre": al["name"], "id": al["id"],
                    "subgrupo": al["subgrupo"], "tarea": tarea})
        idx = next((i for i, r in enumerate(state["results"]) if r["key"] == al["key"] and r["tarea"] == tarea), -1)
        if idx >= 0:
            state["results"][idx] = res
        else:
            state["results"].append(res)
        logs.append(f"  → nota {res['nota']}")
    return JSONResponse({"ok": True, "logs": logs, "calificadas": len(alumnos)})


@router.get("/demo/resultados")
def demo_resultados(request: Request, tarea: str = "inventario", subgrupo: str = "todos"):
    state = _state(request, True)
    rs = [r for r in state["results"] if r["tarea"] == tarea and
          (tarea != "hc" or subgrupo == "todos" or r["subgrupo"] == subgrupo)]
    total = len(rs)
    media = sum(r["nota"] for r in rs) / total if total else 0
    n10 = sum(1 for r in rs if r["nota"] >= 9.95)
    pct10 = round(n10 / total * 100) if total else 0
    revisar = [r for r in rs if r["revisar"] or r["confianza"] == "baja"]
    conteo: dict[str, int] = {}
    for r in rs:
        for e in r["errores"]:
            conteo[e] = conteo.get(e, 0) + 1
    errores = sorted(conteo.items(), key=lambda x: -x[1])[:8]
    emis = [(r.get("emisionesVerificadas") if r.get("emisionesVerificadas") is not None else r["emisiones"])
            for r in rs if r["emisiones"] is not None]
    return JSONResponse({"resultados": rs, "total": total, "media": round(media, 2),
                         "pct10": pct10, "n10": n10, "regla14": pct10 >= 25,
                         "revisar": revisar, "errores": errores,
                         "mediaEmisiones": round(sum(emis)/len(emis), 2) if emis else None})


@router.post("/demo/recalcular")
async def demo_recalcular(request: Request):
    # El cliente vuelve a pedir /calificar con la API key
    return JSONResponse({"ok": True})


@router.get("/demo/exportar")
def demo_exportar(request: Request, tarea: str = "inventario", subgrupo: str = "todos"):
    """Exporta resultados a XLSX (3 hojas) con openpyxl."""
    import datetime as _dt
    import openpyxl
    state = _state(request, True)
    rs = [r for r in state["results"] if r["tarea"] == tarea and
          (tarea != "hc" or subgrupo == "todos" or r["subgrupo"] == subgrupo)]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Resultados"
    cols = ["Alumno", "ID", "Subgrupo", "Tarea", "Entrega_completa", "Archivos",
            "C1", "C2", "C3", "C4", "Nota", "Fallos", "Justificacion", "Confianza",
            "RevisarProfesor", "Emisiones_tCO2eq", "Emisiones_verificadas",
            "Comparacion_archivos", "Verif_2CALCULO", "Fecha"]
    ws.append(cols)
    for r in rs:
        c = [x.get("nota", "") for x in r["criterios"][:4]]
        ws.append([r["nombre"], r["id"], r["subgrupo"], G.TAREA_LABEL.get(r["tarea"], ""),
                   "SÍ" if r.get("entregaCompleta") else "NO",
                   "; ".join(r.get("archivos", [])),
                   *c, r["nota"], "; ".join(r.get("fallos", [])),
                   r["justificacion"], r["confianza"],
                   "SÍ" if r["revisar"] else "NO", r["emisiones"],
                   r.get("emisionesVerificadas"), r["comparacion"],
                   "\n".join(str(c["detalle"]) for c in r.get("verificacion", {}).get("chequeos", [])
                             if not c["ok"]),
                   _dt.date.today().isoformat()])
    ws2 = wb.create_sheet("Informe profesor")
    total = len(rs); n10 = sum(1 for r in rs if r["nota"] >= 9.95)
    pct10 = round(n10/total*100) if total else 0
    media = round(sum(r["nota"] for r in rs)/total, 2) if total else 0
    emis = [(r.get("emisionesVerificadas") if r.get("emisionesVerificadas") is not None else r["emisiones"])
            for r in rs if r["emisiones"] is not None]
    for k, v in [("Total entregas", total), ("Nota media", media), ("Con nota 10", n10),
                 ("% con nota 10", f"{pct10} %"),
                 ("Regla 1/4", "Cumple" if pct10 >= 25 else "REVISAR"),
                 ("A revisar", sum(1 for r in rs if r["revisar"] or r["confianza"]=="baja")),
                 ("Media emisiones", round(sum(emis)/len(emis),2) if emis else "—")]:
        ws2.append([k, v])
    ws3 = wb.create_sheet("Errores típicos")
    ws3.append(["Error típico", "Frecuencia"])
    conteo: dict[str, int] = {}
    for r in rs:
        for e in r["errores"]:
            conteo[e] = conteo.get(e, 0) + 1
    for e, c in sorted(conteo.items(), key=lambda x: -x[1]):
        ws3.append([e, c])
    import io
    buf = io.BytesIO(); wb.save(buf)
    nombre = f"corrector_{tarea}_{subgrupo}.xlsx"
    return Response(buf.getvalue(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{nombre}"'})
