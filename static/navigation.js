(() => {
    const sidebar = document.querySelector('#sidebar');
    const search = document.querySelector('#find-menu');
    const mobile = matchMedia('(max-width: 960px)');
    function toggle(open) {
        document.body.classList.toggle('menu-open', open);
        sidebar.inert = !open;
        document.querySelectorAll('.menu-toggle').forEach(btn => btn.setAttribute('aria-expanded', open));
    }
    toggle(!mobile.matches);
    mobile.addEventListener('change', () => toggle(!mobile.matches));
    document.querySelectorAll('.menu-toggle, #shade').forEach(btn => {
        btn.onclick = () => toggle(sidebar.inert);
    });
    search.oninput = () => {
        toggle(true);
        const query = search.value.trim().toLowerCase();
        sidebar.querySelectorAll('nav a').forEach(a => a.hidden = !a.textContent.toLowerCase().includes(query));
        sidebar.querySelectorAll('section').forEach(el => el.hidden = !el.querySelector('a:not([hidden])'));
        document.querySelector('#no-match').hidden = !!sidebar.querySelector('a:not([hidden]):not(.brand)');
    };
    search.onkeydown = e => {
        if (e.key === 'Enter') sidebar.querySelector('nav a:not([hidden])')?.click();
    };
    document.addEventListener('keydown', e => {
        if (e.key === 'Escape') {
            if (search.value) { search.value = ''; search.oninput(); }
            if (mobile.matches) toggle(false);
        }
    });
})();
