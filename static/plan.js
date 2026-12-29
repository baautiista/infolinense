// Importa encargos en la agenda privada de Desk. No crea publicaciones sociales.
(() => {
  const button = document.createElement('button');
  button.className = 'btn small';
  button.textContent = 'Parrilla';
  button.onclick = () => {
    const dlg = document.createElement('dialog');
    dlg.style.cssText = 'width:min(94vw,640px);border:0;border-radius:20px;padding:24px;color:#061e5c';
    dlg.innerHTML = '<button class="btn small" style="float:right">Cerrar</button><h2>Parrilla editorial</h2><p>Elige el JSON del calendario. Solo se añadirán encargos futuros a la agenda. Desk puede enviar recordatorios. No se programarán publicaciones.</p><input type="file" accept=".json"><p><select aria-label="Cuenta"></select> <input type="month" aria-label="Mes"></p><output></output><ol style="max-height:30vh;overflow:auto"></ol><button class="btn primary" disabled>Añadir a la agenda</button>';
    document.body.appendChild(dlg);
    const [close,save] = dlg.querySelectorAll('button'), [file,month] = dlg.querySelectorAll('input');
    const brand=dlg.querySelector('select'), out=dlg.querySelector('output'), list=dlg.querySelector('ol');
    let rows=[], pending=[], busy=false;
    close.onclick=()=>dlg.close();
    dlg.oncancel=e=>{if(busy)e.preventDefault()};
    dlg.onclose=()=>dlg.remove();
    dlg.showModal();
    const key=e=>e.day+'|'+e.title.toLowerCase();
    function show(){
      const seen=new Set(), today=madridDate();
      pending=[];list.replaceChildren();
      for(const row of rows){
        if(row.brand!==brand.value || !row.day.startsWith(month.value) || row.day<today)continue;
        const item={day:row.day,time:row.time,title:('Redacción · '+row.brand+' · '+row.title).slice(0,200),kind:row.series.slice(0,40)};
        if(seen.has(key(item)))continue;
        seen.add(key(item));pending.push(item);
        const li=document.createElement('li');
        li.textContent=item.day+' '+item.time+' · '+row.title;
        list.append(li);
      }
      out.textContent=pending.length+' encargos antes de comprobar duplicados';
      save.disabled=!pending.length;
    }
    file.onchange=async()=>{
      rows=[];show();brand.replaceChildren();
      try{
        const f=file.files[0]; if(!f || f.size>3000000)throw Error();
        const data=JSON.parse(await f.text());
        if(!Array.isArray(data)||!data.length||data.length>1500||data.some(x=>!x||!['brand','day','title','time','series'].every(k=>typeof x[k]==='string')||!/^\d{4}-\d{2}-\d{2}$/.test(x.day)||!/^([01]\d|2[0-3]):[0-5]\d$/.test(x.time)))throw Error();
        rows=data;
        for(const name of new Set(rows.map(r=>r.brand)))brand.add(new Option(name,name));
        month.value=(rows.find(r=>r.day>=madridDate())||rows[0]).day.slice(0,7);
        show();
      }catch{out.textContent='Archivo no válido. Usa el JSON de la parrilla.'}
    };
    brand.onchange=month.onchange=show;
    save.onclick=async()=>{
      let added=0,skipped=0;
      const lock=v=>{busy=v;[close,save,month,file,brand].forEach(x=>x.disabled=v)};
      lock(true);
      try{
        const max=new Date(madridDate()+'T00:00:00Z');max.setUTCDate(max.getUTCDate()+179);
        if(pending.some(x=>x.day>max.toISOString().slice(0,10)))throw Error('Selecciona fechas dentro de los próximos 180 días.');
        const existing=new Set((await api('/api/agenda?days=180')).items.map(key));
        for(const item of pending){
          if(existing.has(key(item))){skipped++;continue}
          await api('/api/agenda',{method:'POST',body:JSON.stringify(item)});
          added++;existing.add(key(item));out.textContent=added+' añadidos';
        }
        out.textContent=added+' añadidos · '+skipped+' ya estaban en la agenda. Vuelve a abrir Agenda para verlos.';
      }catch(e){out.textContent=added+' añadidos. '+e.message+' Puedes reintentar.'}
      finally{lock(false)}
    };
  };
  document.getElementById('scanBtn').before(button);
})();
