(() => {
    const el = id => document.getElementById(id);
    const pct = x => x == null ? '—' : x.toFixed(1).replace('.', ',') + '%';
    const tone = x => x >= 80 ? 'var(--red)' : x >= 50 ? 'var(--amber)' : 'var(--green)';
    const samples = [];
    const canvas = el('trend');
    function draw() {
        const w = canvas.clientWidth, h = canvas.clientHeight, scale = window.devicePixelRatio || 1;
        canvas.width = w * scale;
        canvas.height = h * scale;
        const ctx = canvas.getContext('2d');
        ctx.scale(scale,scale);
        const y = value => 10 + (100-value) * (h-38)/100;
        const x = age => w-12 - (w-57)*age/60000;
        ctx.font = '12px Segoe UI, sans-serif';
        ctx.fillStyle = '#718099';
        ctx.strokeStyle = '#e7ebf3';
        for(let n=0;n<=100;n+=25) {
            ctx.fillText(n+'%',0,y(n)+4);
            ctx.beginPath(); ctx.moveTo(44,y(n)); ctx.lineTo(w-10,y(n)); ctx.stroke();
        }
        for(const n of [60,45,30,15,0]) ctx.fillText(n ? '-'+n+'s':'Kini',x(n*1000)-12,h-4);
        const now = performance.now();
        for(const [key,color] of [['cpu','#5865ed'],['ffmpeg','#0da18a']]) {
            ctx.strokeStyle = ctx.fillStyle = color;
            ctx.beginPath();
            ctx.lineWidth = 2.4;
            let last = null;
            for(const point of samples) {
                if(point[key] == null || now-point.time > 60000) {last=null;continue;}
                const px = x(now-point.time), py = y(point[key]);
                if(last && point.time-last.time < 5000) ctx.lineTo(px,py);
                else ctx.moveTo(px,py);
                last = point;
            }
            ctx.stroke();
            if(last) {
                ctx.beginPath(); ctx.arc(x(now-last.time),y(last[key]),3.5,0,Math.PI*2); ctx.fill();
            }
        }
    }
    function node(tag,text,cls) {
        const n = document.createElement(tag);
        n.textContent = text;
        if(cls) n.className = cls;
        return n;
    }
    function bar(value,color) {
        const track = node('div','','nr-track'), fill = node('div','');
        fill.style.width = (value ?? 0)+'%';
        if(color) fill.style.background = color;
        track.append(fill);
        return track;
    }
    function render(data) {
        for(const key of ['cpu','ffmpeg','ram']) {
            el(key).textContent = pct(data[key]);
            el(key+'-bar').style.width = (data[key] ?? 0)+'%';
        }
        el('level').textContent = data.level || '';
        el('level').style.color = tone(data.cpu);
        el('core-count').textContent = data.cores.length+' CPU logis';
        el('cpu-detail').textContent = 'Rata-rata '+data.cores.length+' CPU logis';
        el('ram-detail').textContent = data.usedGiB+' dari '+data.totalGiB+' GiB';
        el('process-count').textContent = el('ffmpeg-detail').textContent = data.processes.length+' proses aktif';
        el('cores').replaceChildren(...data.cores.map((value,i) => {
            const row = node('div','','nr-core');
            row.append(node('span','Core '+i),bar(value,tone(value)),node('span',pct(value)));
            return row;
        }));
        el('empty').hidden = data.processes.length > 0;
        el('processes').replaceChildren(...data.processes.sort((a,b)=>b.cpu-a.cpu).map(item=>{
            const row=node('tr',''), usage=node('td','');
            usage.append(bar(item.cpu),pct(item.cpu));
            row.append(node('td',item.name),node('td',item.pid),usage);
            return row;
        }));
        samples.push({time:performance.now(),cpu:data.cpu,ffmpeg:data.ffmpeg});
        while(samples.length > 1 && performance.now()-samples[0].time > 60000) samples.shift();
        draw();
    }
    let busy = false;
    async function poll() {
        if (busy || document.hidden) return;
        busy = true;
        const sync = el('nr-sync');
        try {
            const response = await fetch('/api/resource-nuvra',{cache:'no-store',signal:AbortSignal.timeout(6000)});
            if(!response.ok) throw Error();
            const data = await response.json();
            render(data);
            sync.className = 'nr-sync'+(data.cpu == null ? '' : ' live');
            sync.textContent = data.cpu == null ? 'Mengambil sampel…' : 'Live · setiap 2 detik · '+new Date().toLocaleTimeString('id-ID');
        } catch {
            sync.className = 'nr-sync error';
            sync.textContent = 'Koneksi terputus · data terakhir';
        } finally {
            busy=false;
        }
    }
    new ResizeObserver(draw).observe(canvas);
    document.addEventListener('visibilitychange',poll);
    setInterval(poll,2000);
    poll();
})();
