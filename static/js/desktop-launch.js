(() => {
    const nativeApp = navigator.userAgent.includes('PNGRegulatoryDesktop/');
    const installedBrowserApp = window.matchMedia('(display-mode: standalone)').matches;
    const setupUrl = '/desktop/';
    document.querySelectorAll('[data-desktop-open]').forEach(link => {
        if (nativeApp || installedBrowserApp) {
            link.hidden = true;
            return;
        }
        // Forward only the origin and path; never send form data or query tokens.
        const path = location.pathname === setupUrl ? '/' : location.pathname;
        link.href = 'pngregulatory://open/?url=' + encodeURIComponent(location.origin + path);
        link.addEventListener('click', () => {
            const message = document.querySelector('[data-desktop-launch-status]');
            if (message) message.textContent = 'Accept the browser prompt to open the app. If nothing opens, install the Windows package first.';
        });
    });
    document.querySelectorAll('[data-desktop-setup]').forEach(link => {
        if (nativeApp || installedBrowserApp) link.hidden = true;
    });
    let installPrompt;
    window.addEventListener('beforeinstallprompt', event => {
        event.preventDefault();
        installPrompt = event;
        document.querySelectorAll('[data-pwa-install]').forEach(button => { button.hidden = false; });
    });
    document.querySelectorAll('[data-pwa-install]').forEach(button => {
        button.addEventListener('click', async () => {
            if (!installPrompt) return;
            await installPrompt.prompt();
            installPrompt = null;
            button.hidden = true;
        });
    });
    // Browsers permit installation/service workers on secure origins. HTTP LAN
    // continues to work through the Windows client without weakening browser flags.
    if (!nativeApp && window.isSecureContext && 'serviceWorker' in navigator) {
        navigator.serviceWorker.register('/desktop-worker.js', {scope: '/'})
            .catch(() => { /* Installation remains available through the desktop package. */ });
    }
})();
