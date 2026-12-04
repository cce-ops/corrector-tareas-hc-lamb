/* Corrector de Tareas — Huella de Carbono */
(function(){
  var $ = function(id){return document.getElementById(id);};
  var BASE="/demo";
  var DAT=null, RESULT=null, CHARTS={};
  var PESTANAS=[
    {label:'Inventario Ambiental (Fase 1)',tipo:'inventario',subgrupo:'todos'},
    {label:'Huella de Carbono · M31',tipo:'hc',subgrupo:'M31'},
    {label:'Huella de Carbono · M32',tipo:'hc',subgrupo:'M32'},
    {label:'Huella de Carbono · M33',tipo:'hc',subgrupo:'M33'},
    {label:'Huella de Carbono · M34',tipo:'hc',subgrupo:'M34'},
    {label:'Huella de Carbono · Todos',tipo:'hc',subgrupo:'todos'},
    {label:'Dashboard Global',tipo:'dashboard',subgrupo:'todos'}
  ];
  var ACTIVA=PESTANAS[0];
  function esc(s){return String(s==null?"":s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");}
  function get(path){return fetch(BASE+path).then(function(r){return r.json();});}
  function post(path,body){return fetch(BASE+path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body||{})}).then(function(r){return r.json();});}
  function config(){return {api_key:$("apiKey").value.trim(),modelos:$("modelosIA").value.split(",").map(function(s){return s.trim();}).filter(Boolean)};}

  function construirPestanas(){
    $("pestanas").innerHTML=PESTANAS.map(function(p,i){
      return '<button class="tab '+(i===0?'active':'')+'" data-idx="'+i+'">'+esc(p.label)+'</button>';
    }).join("");
    $("pestanas").onclick=function(e){
      var b=e.target.closest(".tab");if(!b)return;
      Array.prototype.forEach.call($("pestanas").children,function(x){x.classList.remove("active");});
      b.classList.add("active");
      ACTIVA=PESTANAS[parseInt(b.dataset.idx)];renderPestana();
    };
  }

  function renderPestana(){
    var c=$("contenidoPestana");
    if(ACTIVA.tipo==="dashboard"){renderDashboard(c);return;}
    var label=ACTIVA.tipo==='inventario'?'Inventario Ambiental (Fase 1)':'Huella de Carbono — '+ACTIVA.subgrupo;
    c.innerHTML=
      '<div class="card"><div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px"><strong style="font-size:15px">'+esc(label)+'</strong>'+
      '<button class="btn btn-sm" onclick="limpiarPestana()">🗑️ Limpiar esta pestaña</button></div></div>'+
      '<div class="card"><strong>1 · Sube las entregas</strong><p class="small">Excel, CSV, PDF, Word — varios archivos de varios alumnos a la vez. La IA agrupa por alumno y compara los archivos entre sí.</p>'+
        '<div class="dropzone" id="dropzone"><input type="file" id="fileInput" multiple /><div style="font-size:15px;font-weight:700">📂 Arrastra archivos o haz clic</div></div></div>'+
      '<div class="card"><strong>2 · Alumnos detectados</strong> <span id="contAlumnos" class="badge">0</span> <span id="contArchivos" class="badge">0 archivos</span><div id="listaAlumnos" style="max-height:360px;overflow:auto;margin-top:8px"></div></div>'+
      '<div class="card"><div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px"><strong>3 · Calificar con IA</strong><button class="btn pri" id="btnCalificar" onclick="calificarPestana()">🤖 Calificar entregas</button></div>'+
        '<div id="logProgreso" class="small" style="display:none;margin-top:8px;background:#f3f4f6;padding:8px;border-radius:6px;max-height:220px;overflow:auto"></div></div>'+
      '<div class="card"><div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px"><strong>4 · Resultados</strong><button class="btn btn-sm" onclick="exportarExcel()">📥 Descargar Excel</button></div>'+
        '<div id="tablaWrap" style="overflow:auto;display:none;margin-top:8px"><table><thead><tr><th>Alumno</th><th>ID</th><th>Subgrupo</th><th>Entrega</th><th>C1</th><th>C2</th><th>C3</th><th>C4</th><th>Nota</th><th>Fallos</th><th>Verif. 2-CÁLCULO</th><th>Justificación</th><th>Confianza</th><th>Revisar</th></tr></thead><tbody id="cuerpoTabla"></tbody></table></div>'+
        '<div id="informe" style="display:none;margin-top:12px"></div></div>';
    var dz=$("dropzone"),inp=$("fileInput");
    dz.addEventListener("dragover",function(e){e.preventDefault();dz.classList.add("drag");});
    dz.addEventListener("dragleave",function(){dz.classList.remove("drag");});
    dz.addEventListener("drop",function(e){e.preventDefault();dz.classList.remove("drag");subir(e.dataTransfer.files);});
    inp.addEventListener("change",function(){subir(inp.files);});
    cargarAlumnos();cargarResultados();
  }

  function subir(files){
    if(!files||!files.length)return;
    var fd=new FormData();
    Array.prototype.forEach.call(files,function(f){fd.append("files",f);});
    fd.append("tarea",ACTIVA.tipo);fd.append("subgrupo",ACTIVA.subgrupo);
    fetch(BASE+"/subir",{method:"POST",body:fd}).then(function(r){return r.json();}).then(function(d){
      cargarAlumnos();
    });
  }
  function cargarAlumnos(){
    var q="/alumnos?tarea="+encodeURIComponent(ACTIVA.tipo)+"&subgrupo="+encodeURIComponent(ACTIVA.subgrupo);
    get(q).then(function(d){
      $("contAlumnos").textContent=d.alumnos.length;
      $("contArchivos").textContent=d.archivos+" archivos";
      $("listaAlumnos").innerHTML=d.alumnos.length?d.alumnos.map(function(a){
        return '<div class="student-card"><div style="flex:1"><strong>'+esc(a.nombre)+'</strong><div class="small">ID '+esc(a.id||'—')+' · '+esc(a.subgrupo)+'</div></div>'+
          '<div style="flex:2">'+a.archivos.map(function(f){return '<div class="file-item"><span class="ext">'+f.ext.toUpperCase()+'</span><span class="mono">'+esc(f.nombre)+'</span><span class="status '+(f.error?'st-err':'st-done')+'">'+(f.error?'error':f.chars+' chars')+'</span></div>';}).join("")+'</div></div>';
      }).join(""):'<div class="small">No hay alumnos. Sube archivos.</div>';
    });
  }
  function limpiarPestana(){post("/limpiar",{}).then(function(){renderPestana();});}

  function calificarPestana(){
    var c=config();if(!c.api_key){alert("Introduce tu API Key de Gemini.");return;}
    var log=$("logProgreso");log.style.display="block";log.textContent="Calificando…";
    post("/calificar",{api_key:c.api_key,modelos:c.modelos,tarea:ACTIVA.tipo,subgrupo:ACTIVA.subgrupo}).then(function(d){
      if(d.error){log.textContent="Error: "+d.error;return;}
      log.textContent=(d.logs||[]).join("\n");
      cargarResultados();
    }).catch(function(e){log.textContent="Error: "+e.message;});
  }

  function emi(r){return (r.emisionesVerificadas!=null?r.emisionesVerificadas:r.emisiones);}

  function verifCelda(r){
    var v=r.verificacion;
    if(!v||!v.chequeos||!v.chequeos.length)return '<span class="ok">—</span>';
    var detalle=v.chequeos.map(function(c){return (c.ok?'OK · ':'FALLO · ')+c.nombre+': '+c.detalle;}).join('\n');
    var alc=(v.alcances||[]).join('-');
    return '<span title="'+esc(detalle)+'" style="cursor:help">'+(v.n?(('<span class="err">⚠️ '+v.n+' fallo(s)</span>')+(alc?'<div class="small">Alcances '+esc(alc)+'</div>':'')):'<span class="ok">✅ OK</span>')+'</span>';
  }

  function cargarResultados(){
    var q="/resultados?tarea="+encodeURIComponent(ACTIVA.tipo)+"&subgrupo="+encodeURIComponent(ACTIVA.subgrupo);
    get(q).then(function(d){
      RESULT=d;
      $("cuerpoTabla").innerHTML=d.resultados.map(function(r){
        var color=r.nota>=7?'ok':(r.nota>=5?'warn':'err');
        var c=r.criterios.map(function(x){return '<td class="numa">'+x.nota+'</td>';}).join("");
        var ev=emi(r);
        var em=ev!=null?' '+ev.toFixed(2)+' t CO₂eq'+(r.emisionesVerificadas!=null&&Math.abs(r.emisionesVerificadas-r.emisiones)>0.001?' (verif.)':'')+'':'';
        var entrega=r.entregaCompleta?'<span class="ok">✅ 2 archivos</span>':'<span class="err">⚠️ 1 archivo</span>';
        var fallos=(r.fallos&&r.fallos.length)?'<span class="err">'+r.fallos.length+'</span><div class="small">'+r.fallos.map(function(f){return '· '+esc(f);}).join('<br>')+'</div>':'<span class="ok">0</span>';
        return '<tr><td>'+esc(r.nombre)+em+'</td><td>'+esc(r.id||'—')+'</td><td>'+esc(r.subgrupo)+'</td><td>'+entrega+'</td>'+c+
          '<td class="numa '+color+'">'+r.nota.toFixed(1)+'</td><td>'+fallos+'</td><td>'+verifCelda(r)+'</td><td><div class="result-note">'+esc(r.justificacion)+'</div>'+
          '<div class="small" style="margin-top:5px"><strong>Comparación:</strong> '+esc(r.comparacion||'—')+'</div></td>'+
          '<td><span class="badge bg-'+r.confianza+'">'+esc(r.confianza)+'</span></td><td>'+(r.revisar?'<span class="err">⚠️ Sí</span>':'<span class="ok">No</span>')+'</td></tr>';
      }).join("");
      $("tablaWrap").style.display=d.resultados.length?"block":"none";
      $("informe").style.display=d.total?"block":"none";
      if(d.total){
        $("informe").innerHTML='<strong>👩‍🏫 Informe profesorado</strong><div class="grid" style="margin:8px 0">'+
          '<div class="kpi"><div class="v">'+d.total+'</div><div class="l">Entregas</div></div>'+
          '<div class="kpi"><div class="v">'+d.media.toFixed(2)+'/10</div><div class="l">Nota media</div></div>'+
          '<div class="kpi"><div class="v">'+d.pct10+'%</div><div class="l">Con nota 10</div></div>'+
          '<div class="kpi"><div class="v">'+(d.regla14?'Cumple':'Revisar')+'</div><div class="l">Regla 1/4</div></div>'+
          '<div class="kpi"><div class="v">'+d.revisar.length+'</div><div class="l">A revisar</div></div>'+
          '<div class="kpi"><div class="v">'+(d.mediaEmisiones!=null?d.mediaEmisiones:'—')+'</div><div class="l">Media emisiones t CO₂eq</div></div></div>'+
          (d.regla14?'':'<div class="alert">⚠️ Menos del 25 % tiene un 10. Salvo deficiencias importantes, revisa antes de publicar.</div>')+
          '<div class="small"><strong>Errores típicos:</strong> '+(d.errores.length?d.errores.map(function(x){return esc(x[0])+' ('+x[1]+')';}).join(' · '):'Ninguno')+'</div>';
      }
    });
  }
  function exportarExcel(){window.location.href=BASE+"/exportar?tarea="+encodeURIComponent(ACTIVA.tipo)+"&subgrupo="+encodeURIComponent(ACTIVA.subgrupo);}

  function renderDashboard(c){
    c.innerHTML='<div class="card"><strong style="font-size:15px">Dashboard Global — Todas las tareas</strong><div id="kpis" class="grid" style="margin:10px 0"></div>'+
      '<div class="grid"><div class="chart-wrap"><div class="chart-title">Distribución de notas</div><canvas id="grafNotas"></canvas></div>'+
      '<div class="chart-wrap"><div class="chart-title">Notas por tarea/subgrupo</div><canvas id="grafBarras"></canvas></div>'+
      '<div class="chart-wrap"><div class="chart-title">Errores típicos</div><canvas id="grafErrores"></canvas></div>'+
      '<div class="chart-wrap"><div class="chart-title">Emisiones (t CO₂eq)</div><canvas id="grafEmisiones"></canvas></div></div></div>';
    Promise.all([get("/resultados?tarea=inventario"),get("/resultados?tarea=hc")]).then(function(ds){
      var todos=ds[0].resultados.concat(ds[1].resultados);
      if(!todos.length)return;
      var media=todos.reduce(function(a,r){return a+r.nota;},0)/todos.length;
      var n10=todos.filter(function(r){return r.nota>=9.95;}).length;
      var em=todos.filter(function(r){return emi(r)!=null;});
      $("kpis").innerHTML='<div class="kpi"><div class="v">'+todos.length+'</div><div class="l">Entregas</div></div>'+
        '<div class="kpi"><div class="v">'+media.toFixed(2)+'/10</div><div class="l">Nota media</div></div>'+
        '<div class="kpi"><div class="v">'+Math.round(n10/todos.length*100)+'%</div><div class="l">Con nota 10</div></div>'+
        '<div class="kpi"><div class="v">'+(em.length?(em.reduce(function(a,r){return a+emi(r);},0)/em.length).toFixed(2):'—')+'</div><div class="l">Media emisiones</div></div>';
      var bins=[0,0,0,0,0,0,0,0,0,0,0];todos.forEach(function(r){bins[Math.min(10,Math.floor(r.nota))]++;});
      chart("grafNotas",{type:"bar",data:{labels:['0-1','1-2','2-3','3-4','4-5','5-6','6-7','7-8','8-9','9-10'],datasets:[{data:bins,backgroundColor:'#1f6f53'}]},options:{responsive:true,plugins:{legend:{display:false}}}});
      var grupos={};todos.forEach(function(r){var g=r.tarea==='inventario'?'Inventario':'HC '+r.subgrupo;(grupos[g]=grupos[g]||[]).push(r.nota);});
      var gl=Object.keys(grupos);
      chart("grafBarras",{type:"bar",data:{labels:gl,datasets:[{data:gl.map(function(g){return grupos[g].reduce(function(a,b){return a+b;},0)/grupos[g].length;}),backgroundColor:'#4f46e5'}]},options:{responsive:true,plugins:{legend:{display:false}},scales:{y:{beginAtZero:true,max:10}}}});
      var conteo={};todos.forEach(function(r){r.errores.forEach(function(e){conteo[e]=(conteo[e]||0)+1;});});
      var eo=Object.keys(conteo).sort(function(a,b){return conteo[b]-conteo[a];}).slice(0,8);
      chart("grafErrores",{type:"bar",data:{labels:eo,datasets:[{data:eo.map(function(e){return conteo[e];}),backgroundColor:'#b45309'}]},options:{indexAxis:'y',responsive:true,plugins:{legend:{display:false}}}});
      var ev=em.sort(function(a,b){return emi(a)-emi(b);});
      chart("grafEmisiones",{type:"bar",data:{labels:ev.map(function(r){return r.nombre;}),datasets:[{data:ev.map(function(r){return emi(r);}),backgroundColor:'#15803d'}]},options:{responsive:true,plugins:{legend:{display:false}}}});
    });
  }
  function chart(id,cfg){var cv=$(id);if(!cv)return;if(CHARTS[id])CHARTS[id].destroy();CHARTS[id]=new Chart(cv.getContext('2d'),cfg);}

  window.mostrarPestana=function(i){};
  window.calificarPestana=calificarPestana;window.limpiarPestana=limpiarPestana;window.exportarExcel=exportarExcel;

  get("/datos").then(function(d){DAT=d;construirPestanas();renderPestana();});
})();
