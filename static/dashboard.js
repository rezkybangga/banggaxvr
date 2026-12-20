(() => {
    const cameras = document.querySelectorAll('[data-camera]');
    const states = {
        'Live': ['live', 'Live'],
        'Live (Recording)': ['live', 'Merekam'],
        'Standby (Idle)': ['idle', 'Siaga'],
        'Connecting...': ['pending', 'Menghubungkan'],
        'Reconnecting...': ['pending', 'Menghubungkan ulang'],
        'Stopped': ['off', 'Terhenti'],
        'Error': ['off', 'Error']
    };
    async function refresh() {
        const updated = document.getElementById('updated');
        try {
            const response = await fetch('/api/camera_statuses', {cache: 'no-store', signal: AbortSignal.timeout(8000)});
            if (!response.ok) throw Error();
            const status = await response.json();
            const counts = {live: 0, idle: 0, pending: 0, off: 0};
            let recording = 0;
            cameras.forEach(el => {
                const value = status[el.dataset.camera];
                const [key, label] = states[value] || ['', 'Tidak diketahui'];
                if (key) counts[key]++;
                if (value === 'Live (Recording)') recording++;
                el.className = 'state ' + key;
                el.textContent = label;
            });
            document.getElementById('recording').textContent = recording;
            for (const [key, count] of Object.entries(counts)) {
                const bar = document.getElementById(key);
                bar.style.width = (count * 100 / cameras.length) + '%';
                bar.parentElement.nextElementSibling.textContent = count;
            }
            updated.textContent = 'Diperbarui ' + new Date().toLocaleTimeString('id-ID');
        } catch {
            updated.textContent = 'Pembaruan gagal';
            document.getElementById('recording').textContent = '–';
            cameras.forEach(el => { el.className = 'state'; el.textContent = '–'; });
            document.querySelectorAll('.bar-row b').forEach(bar => bar.style.width = '0');
            document.querySelectorAll('.bar-row output').forEach(el => el.textContent = '–');
        } finally {
            setTimeout(refresh, 10000);
        }
    }
    refresh();
})();
