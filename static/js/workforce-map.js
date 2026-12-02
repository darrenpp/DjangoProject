/* Local Leaflet, offline XYZ basemap, and public aggregate polling. */
(() => {
    'use strict';
    const initial = JSON.parse(document.getElementById('workforce-map-data').textContent);
    const status = document.getElementById('mapRefreshStatus');
    if (!window.L) {
        status.textContent = 'Map controls could not load. Reload this page.';
        return;
    }
    const map = L.map('offlineWorkforceMap').setView([-6.5, 147], 6);
    const markers = L.layerGroup().addTo(map);
    const text = (tag, value, className) => {
        const node = document.createElement(tag);
        node.textContent = value;
        if (className) node.className = className;
        return node;
    };
    const tileStatus = document.getElementById('tileStatus');
    const layers = {};
    let offline;
    if (initial.tiles) {
        const options = {attribution: '© <a href="https://www.naturalearthdata.com/">Natural Earth</a>', maxZoom: 19, noWrap: true};
        offline = L.layerGroup([
            L.tileLayer(initial.tiles.url, {...options, maxNativeZoom: 3}),
            L.tileLayer(initial.tiles.url, {...options, minZoom: 4, maxNativeZoom: initial.tiles.maxNativeZoom, bounds: initial.tiles.bounds})
        ]);
        layers['Offline regional map'] = offline;
    }
    const streets = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19, referrerPolicy: 'strict-origin-when-cross-origin',
        attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
    });
    layers['Online street map'] = streets;
    const showOfflineStatus = () => {
        tileStatus.textContent = 'Local raster tiles installed. Offline map shows regional coastlines and boundaries; street detail and Google Maps require internet.';
    };
    const fallback = () => {
        if (offline && map.hasLayer(streets)) {
            map.removeLayer(streets);
            offline.addTo(map);
            showOfflineStatus();
        } else if (!offline) {
            tileStatus.textContent = 'Online map unavailable. Facility records remain available below.';
        }
    };
    streets.on('tileerror', fallback);
    window.addEventListener('offline', fallback);
    L.control.layers(layers).addTo(map);
    map.on('baselayerchange', (event) => {
        if (event.layer === offline) showOfflineStatus();
        else tileStatus.textContent = 'Online street map. Local raster tiles are available from the map layer menu.';
    });
    if (navigator.onLine || !offline) {
        streets.addTo(map);
        tileStatus.textContent = 'Online street map with automatic offline fallback.';
    } else {
        offline.addTo(map);
        showOfflineStatus();
    }
    function render(data, first = false) {
        markers.clearLayers();
        const stats = document.getElementById('mapStats');
        stats.replaceChildren();
        for (const [key, label] of [['phas', 'PHA records'], ['facilities', 'Facility records'], ['workers', 'Facility workers (recorded)'], ['pha_workers', 'PHA workers (recorded)'], ['mapped', 'Records with coordinates']]) {
            const box = text('div', label, 'map-status-pill');
            box.append(text('strong', data.stats[key].toLocaleString()));
            stats.append(box);
        }
        const references = document.getElementById('mapReferences');
        const scrollTop = references.scrollTop;
        references.replaceChildren();
        const positions = [];
        for (const entity of data.entities) {
            const row = text('div', '', 'map-reference-item');
            const link = text('a', entity.name);
            link.href = entity.google_maps_url;
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
            row.append(link, text('div', `${entity.entity_type} · ${entity.province || 'Province not set'}`),
                text('strong', `Total workers (recorded): ${entity.active_workforce_count.toLocaleString()}`),
                text('div', entity.location_status, 'map-location-status'));
            if (entity.cadre_summary && typeof entity.cadre_summary === 'object') {
                for (const [cadre, count] of Object.entries(entity.cadre_summary)) {
                    if (typeof count === 'number') row.append(text('div', `${cadre}: ${count}`));
                }
            }
            references.append(row);
            if (entity.detail_url) {
                const detail = text('a', 'View platform record', 'd-block small mt-1');
                detail.href = entity.detail_url;
                row.append(detail);
            }
            if (entity.latitude === null || entity.longitude === null) continue;
            const position = [entity.latitude, entity.longitude];
            positions.push(position);
            const marker = L.marker(position, {
                title: `${entity.name} — ${entity.active_workforce_count} workers — ${entity.location_status}. Open Google Maps`,
                icon: L.divIcon({className: `map-marker ${entity.office_scope_key} ${entity.location_status === 'Verified coordinates' ? '' : 'approximate'}`, iconSize: [16, 16], iconAnchor: [8, 8]})
            }).addTo(markers);
            const tooltip = text('div', '');
            tooltip.append(text('strong', entity.name), text('div', `${entity.entity_type} · ${entity.active_workforce_count} workers (recorded)`), text('div', entity.location_status), text('div', 'Click to open Google Maps'));
            marker.bindTooltip(tooltip);
            marker.on('click', () => window.open(entity.google_maps_url, '_blank', 'noopener,noreferrer'));
        }
        if (!data.entities.length) references.append(text('p', 'No records match these filters.', 'p-3'));
        references.scrollTop = scrollTop;
        const provinceStats = document.getElementById('provinceStats');
        provinceStats.replaceChildren();
        for (const province of data.provinces) {
            const row = document.createElement('tr');
            for (const key of ['province', 'phas', 'facilities', 'workers', 'pha_workers']) row.append(text('td', province[key]));
            provinceStats.append(row);
        }
        if (first && positions.length) map.fitBounds(positions, {padding: [30, 30], maxZoom: 12});
        status.textContent = `Updated ${new Date(data.refreshed_at).toLocaleTimeString()} · ${data.stats.mapped} of ${data.stats.records} records mapped · refreshes every 30 seconds`;
    }
    render(initial, true);
    let refreshing = false;
    async function refresh() {
        if (refreshing || document.hidden) return;
        refreshing = true;
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 15000);
        try {
            const url = new URL(window.location.href);
            url.searchParams.set('format', 'json');
            const response = await fetch(url, {cache: 'no-store', signal: controller.signal});
            if (!response.ok) throw new Error('Refresh failed');
            const data = await response.json();
            render(data);
        } catch (_) {
            status.textContent = 'Refresh unavailable — displaying the last loaded records. Retrying every 30 seconds.';
        } finally {
            clearTimeout(timeout);
            refreshing = false;
        }
    }
    document.getElementById('refreshMap').addEventListener('click', refresh);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
    setInterval(refresh, 30000);
})();
