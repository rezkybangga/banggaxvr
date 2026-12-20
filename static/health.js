(() => {
    const el = id => document.getElementById('hm-' + id);
    const group = el('group'), filter = el('filter'), search = el('search');
    const pageSize = 20;
    let rows = [], page = 0, loading = false, groupsKey;
    const isLive = c => c.status.startsWith('Live');
    const isIssue = c => /Error|Reconnect|Failed/i.test(c.status);
    const isIdle = c => /Standby|Stopped|Idle/i.test(c.status);
    const filters = {
        all: () => true, live: isLive, issue: isIssue, idle: isIdle,
        low: c => (c.health?.score ?? 100) < 70,
        critical: c => (c.health?.score ?? 100) < 50,
        unknown: c => c.health?.score == null
    };
    const connections = {connected:'Terhubung', failed:'Gagal terhubung', checking:'Memeriksa', unknown:'Belum diketahui'};
    function add(parent, tag, text, cls = '') {
        const item = document.createElement(tag);
        item.textContent = text;
        item.className = cls;
        parent.append(item);
        return item;
    }
    function cameraRow(c) {
        const tr = document.createElement('tr');
        const name = tr.insertCell();
        add(name, 'a', c.name).href = '/cctv-viewer?cam_id=' + c.id;
        add(name, 'small', c.group);
        const device = tr.insertCell();
        add(device, 'b', c.recorder ? c.recorder + ' · CH ' + c.channel : c.brand);
        add(device, 'small', c.recorder ? c.brand + ' · NVR ' + (connections[c.connection] || 'belum dicek') : c.protocol);
        const spec = tr.insertCell();
        add(spec, 'span', [c.protocol, c.ptz && 'PTZ', c.sub && 'Substream', c.recording && 'Rekam'].filter(Boolean).join(' · '));
        for (const label of c.profiles.length ? c.profiles : ['Profil belum tersedia']) add(spec,'small',label);
        const state = tr.insertCell();
        const live = isLive(c), issue = isIssue(c);
        add(state, 'span', live ? 'Live' : issue ? 'Gangguan' : isIdle(c) ? 'Siaga' : 'Menghubungkan',
            'hm-tag ' + (live ? 'ok' : issue ? 'bad' : ''));
        if (live) add(state, 'small', c.rtc ? 'WebRTC' : 'FFmpeg');
        const health = tr.insertCell(), h = c.health, score = h?.score;
        const tone = score == null ? '' : score < 50 ? 'bad' : score < 70 ? 'warn' : 'ok';
        add(health, 'b', score == null ? '—' : score.toLocaleString('id-ID') + '%', tone);
        if (score != null) {
            const bar = add(health, 'progress', '', tone);
            bar.max = 100;
            bar.value = score;
        }
        add(health, 'small', !h ? 'Belum diukur' : h.good + '/' + h.samples + ' Live' + (h.age >= 10 ? ' · ' + h.age + ' dtk lalu' : ''));
        add(tr.insertCell(), 'b', h?.notice || 'Belum cukup data', tone);
        return tr;
    }
    function render() {
        const q = search.value.toLowerCase().trim();
        const list = rows.filter(c => (group.value === 'all' || String(c.groupId) === group.value)
            && (c.name + ' ' + (c.recorder || '')).toLowerCase().includes(q));
        for (const key of ['live','low','unknown']) el(key).textContent = list.filter(filters[key]).length;
        el('total').textContent = list.length;
        const results = list.filter(filters[filter.value]);
        page = Math.max(0, Math.min(page, Math.ceil(results.length/pageSize)-1));
        const start = page * pageSize, batch = results.slice(start,start+pageSize);
        el('rows').replaceChildren(...batch.map(cameraRow));
        el('count').textContent = batch.length ? (start+1) + '–' + (start+batch.length) + ' dari ' + results.length : 'Tidak ada kamera yang cocok';
        el('prev').disabled = !page;
        el('next').disabled = start+pageSize >= results.length;
    }
    async function sync() {
        if (loading || document.hidden) return;
        loading = true;
        try {
            const response = await fetch('/api/camera_statuses?health=1', {cache:'no-store', signal:AbortSignal.timeout(10000)});
            if (!response.ok) throw Error();
            rows = (await response.json()).cameras;
            const groups = new Map(rows.map(c => [String(c.groupId), c.group]));
            const key = JSON.stringify([...groups]);
            if (key !== groupsKey) {
                const old = group.value;
                group.replaceChildren(new Option('Semua grup','all'));
                groups.forEach((label,id) => group.add(new Option(label,id)));
                group.value = groups.has(old) ? old : 'all';
                groupsKey = key;
            }
            render();
            el('sync').className = 'ok';
            el('sync').textContent = '● Diperbarui ' + new Date().toLocaleTimeString('id-ID');
        } catch {
            el('sync').className = 'bad';
            el('sync').textContent = 'Pembaruan gagal · data mungkin kedaluwarsa';
        } finally { loading = false; }
    }
    for (const control of [group,filter,search]) control.oninput = () => { page = 0; render(); };
    el('prev').onclick = () => { page--; render(); };
    el('next').onclick = () => { page++; render(); };
    document.addEventListener('visibilitychange',sync);
    setInterval(sync,5000);
    sync();
})();
