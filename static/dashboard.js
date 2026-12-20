(() => {
    const $ = id => document.getElementById(id);
    const node = (tag, text='', cls='') => {
        const el = document.createElement(tag);
        el.textContent = text;
        el.className = cls;
        return el;
    };
    const cameras = JSON.parse($('inventory').textContent);
    const labels = {live:'Live',idle:'Siaga',pending:'Menghubungkan',fault:'Gangguan',unknown:'Belum ada data'};
    const history = [];
    let page = 0, selected = null, busy = false;
    const size = 10;
    function table() {
        const q = $('query').value.trim().toLowerCase(), filter = $('filter').value;
        const list = cameras.filter(c => (!selected || c.group === selected) &&
            (filter === 'total' || filter === c.state) &&
            (c.name+' '+c.group).toLowerCase().includes(q));
        page = Math.min(page,Math.max(0,Math.ceil(list.length/size)-1));
        const from = page*size;
        $('chosen').textContent = selected || '';
        $('channels').replaceChildren(...list.slice(from,from+size).map(c => {
            const tr=node('tr'), name=node('td'), link=node('a',c.name), status=node('td');
            link.href='/cctv-viewer?cam_id='+c.id;
            name.append(link);
            status.append(node('span',labels[c.state] || labels.unknown,'state '+(c.state || 'unknown')));
            tr.append(name,node('td',c.group),status);
            return tr;
        }));
        $('range').textContent = list.length ? (from+1)+'–'+Math.min(from+size,list.length)+' dari '+list.length : 'Tidak ada kamera';
        $('prev').disabled = !page;
        $('next').disabled = from+size>=list.length;
    }
    function select(filter,group=null) {
        $('filter').value=filter;
        $('query').value='';
        selected=group;
        page=0;
        table();
        groups();
        $('catalog').scrollIntoView({block:'nearest'});
    }
    function groups() {
        const counts=new Map();
        for (const c of cameras) {
            if (!counts.has(c.group)) counts.set(c.group,{live:0,fault:0,total:0});
            const row=counts.get(c.group);
            row.total++;
            if (c.state==='live'||c.state==='fault') row[c.state]++;
        }
        $('group-list').replaceChildren(...[...counts].sort((a,b)=>b[1].fault-a[1].fault).map(([group,row])=>{
            const btn=node('button'),line=node('div','','cc-line'),bar=node('div','','cc-track');
            line.append(node('span',group),node('b',row.live+' / '+row.total));
            for(const key of ['live','fault']) {
                const part=node('i','',key);
                part.style.width=(row[key]*100/row.total)+'%';
                bar.append(part);
            }
            btn.title=group+' · '+row.fault+' gangguan';
            btn.setAttribute('aria-pressed',String(group===selected));
            btn.append(line,bar);
            btn.onclick=()=>select('total',group);
            return btn;
        }));
        if (!counts.size) $('group-list').textContent='Belum ada kanal terdaftar.';
    }
    const canvas=$('history-chart');
    function chart() {
        const w=canvas.clientWidth,h=canvas.clientHeight,k=devicePixelRatio || 1;
        canvas.width=w*k;canvas.height=h*k;
        const ctx=canvas.getContext('2d');
        ctx.scale(k,k);
        const now=Date.now(),max=Math.ceil(Math.max(4,...history.map(p=>Math.max(p.live,p.fault)))/4)*4;
        const x=t=>w-16-(w-55)*(now-t)/300000, y=v=>h-25-v*(h-35)/max;
        ctx.font='11px Segoe UI, sans-serif';ctx.fillStyle='#657693';ctx.strokeStyle='#e7edf6';
        for(let i=0;i<=4;i++) {
            const n=max*i/4;
            ctx.fillText(n,0,y(n)+3);
            ctx.beginPath();ctx.moveTo(36,y(n));ctx.lineTo(w-14,y(n));ctx.stroke();
        }
        for(let i=0;i<=5;i++) ctx.fillText(i?'-'+i+'m':'Kini',x(now-i*60000)-10,h-4);
        for(const [key,color] of [['fault','#df4862'],['live','#009979']]) {
            ctx.lineWidth=2.5;ctx.strokeStyle=ctx.fillStyle=color;
            ctx.beginPath();
            let prev;
            for(const point of history) {
                const px=x(point.time),py=y(point[key]);
                if(prev && point.time-prev.time<12000)ctx.lineTo(px,py);
                else ctx.moveTo(px,py);
                prev=point;
            }
            ctx.stroke();
            if(prev) {ctx.beginPath();ctx.arc(x(prev.time),y(prev[key]),3.5,0,Math.PI*2);ctx.fill();}
        }
    }
    async function update() {
        if (busy || document.hidden) return;
        busy=true;
        try {
            const res=await fetch('/api/camera_statuses?center=1',{cache:'no-store',signal:AbortSignal.timeout(8500)});
            if(!res.ok) throw Error();
            const data=await res.json(), counts={live:0,idle:0,fault:0,pending:0,unknown:0};
            for(const c of cameras) {
                const st=data.statuses[c.id];
                c.state=!st?'unknown':st.startsWith('Live')?'live':st==='Connecting...'?'pending':
                    ['Error','Reconnecting...'].includes(st)?'fault':'idle';
                counts[c.state]++;
            }
            for(const key of ['live','idle','fault']) $('n-'+key).textContent=counts[key];
            $('pending').textContent=counts.pending+' menghubungkan';
            for(const key of ['cpu','ram','ffmpeg']) {
                $(key).textContent=data[key]==null?'—':data[key].toLocaleString('id-ID')+'%';
                $(key+'-bar').style.width=(data[key] || 0)+'%';
            }
            $('transport').textContent=(data.media?data.rtc.length+' kanal WebRTC':'Mode JPEG')+' · '+data.processes+' proses FFmpeg';
            history.push({...counts,time:Date.now()});
            while(history.length && history[0].time<Date.now()-300000) history.shift();
            chart();groups();table();
            $('fresh').className='ok';
            $('fresh').textContent='Diperbarui '+new Date().toLocaleTimeString('id-ID');
        } catch {
            $('fresh').className='error';
            $('fresh').textContent='Pembaruan gagal · data terakhir';
        } finally {busy=false;}
    }
    $('query').oninput=$('filter').onchange=()=>{page=0;table();};
    $('prev').onclick=()=>{page--;table();};
    $('next').onclick=()=>{page++;table();};
    $('reset').onclick=()=>select('total');
    document.querySelectorAll('[data-filter]').forEach(button=>button.onclick=()=>{
        if(button.dataset.filter==='nvr') location.href='/cameras';
        else select(button.dataset.filter);
    });
    new ResizeObserver(chart).observe(canvas);
    document.addEventListener('visibilitychange',update);
    table();update();setInterval(update,5000);
})();
