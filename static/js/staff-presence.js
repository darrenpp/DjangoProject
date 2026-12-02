(() => {
    const panel = document.getElementById('staff-presence');
    if (!panel) return;
    let interacted = false;
    let running = false;
    let stopped = false;
    ['pointerdown', 'keydown', 'touchstart', 'scroll'].forEach(type => {
        document.addEventListener(type, event => {
            if (event.isTrusted && !document.hidden) interacted = true;
        }, {passive: true});
    });
    const csrf = () => document.querySelector('input[name="csrfmiddlewaretoken"]')?.value ||
        document.cookie.split('; ').find(row => row.startsWith('csrftoken='))?.slice(10);
    async function refresh() {
        if (document.hidden || running || stopped) return;
        running = true;
        try {
            const token = csrf();
            if (interacted && token) {
                const beat = await fetch(panel.dataset.url, {method: 'POST',
                    headers: {'X-CSRFToken': token, 'Accept': 'application/json'}, credentials: 'same-origin', redirect: 'error'});
                if (!beat.ok) throw new Error('Session unavailable');
                interacted = false;
            }
            const response = await fetch(panel.dataset.url, {cache: 'no-store',
                credentials: 'same-origin', headers: {'Accept': 'application/json'}, redirect: 'error'});
            if (!response.ok) throw new Error('Presence unavailable');
            const data = await response.json();
            panel.querySelector('[data-presence-count]').textContent = `(${data.online})`;
            panel.querySelector('[data-presence-summary]').textContent =
                `Medical Board: ${data.counts.medical} | Nursing Council: ${data.counts.nursing} | Shared/other staff: ${data.counts.other}`;
            const list = panel.querySelector('[data-presence-users]');
            list.replaceChildren();
            data.users.forEach(user => {
                const item = document.createElement('li');
                item.className = 'py-2 border-bottom';
                const name = document.createElement('strong');
                name.textContent = user.name;
                const state = document.createElement('span');
                state.textContent = user.status === 'online' ? ' \u25cf Online' : ' \u25cf Away';
                state.style.color = user.status === 'online' ? '#15803d' : '#986800';
                const detail = document.createElement('div');
                detail.className = 'small text-muted';
                detail.textContent = `${user.department} | ${user.role}`;
                if (user.status === 'away') detail.textContent += ` | Last active ${new Date(user.last_active).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})}`;
                item.append(name, state, detail);
                list.appendChild(item);
            });
            if (!data.users.length) list.textContent = 'No active staff sessions.';
            panel.querySelector('[data-presence-updated]').textContent =
                `Updated ${new Date(data.checked_at).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})}`;
        } catch (error) {
            stopped = true;
            window.clearInterval(timer);
            panel.querySelector('[data-presence-count]').textContent = '(unavailable)';
            panel.querySelector('[data-presence-summary]').textContent = 'Active status unavailable. Refresh the page or sign in again.';
            panel.querySelector('[data-presence-users]').replaceChildren();
            panel.querySelector('[data-presence-updated]').textContent = '';
        } finally { running = false; }
    }
    const timer = window.setInterval(refresh, 30000);
    refresh();
    document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
})();
