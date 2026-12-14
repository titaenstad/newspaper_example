let currentIndex = 0;
let totalPages = 0;
let zoomLevel = 100;
let lastScrollPercent = { x: 0, y: 0 };
let cachedPageData = null;
let loadToken = 0;

const leftPanel = document.getElementById('leftPanel');
const rightPanel = document.getElementById('rightPanel');

// Checkbox id -> class added to <body> when that overlay type is hidden
const VISIBILITY_TOGGLES = {
    showComposedBlock: 'hide-composed-block',
    showIllustration: 'hide-illustration',
    showTextLine: 'hide-text-line',
    showString: 'hide-string'
};

function updateOverlays() {
    // Toggling visibility is pure CSS: no overlay elements are rebuilt
    for (const [id, cls] of Object.entries(VISIBILITY_TOGGLES)) {
        document.body.classList.toggle(cls, !document.getElementById(id).checked);
    }
}

function adjustZoom(delta) {
    const newZoom = zoomLevel + delta * 25;
    if (newZoom >= 25 && newZoom <= 400) {
        zoomLevel = newZoom;
        document.getElementById('zoomLevel').textContent = zoomLevel + '%';
        if (cachedPageData) {
            renderPage(cachedPageData, { scrollXPercent: lastScrollPercent.x, scrollYPercent: lastScrollPercent.y });
        }
    }
}

// Synchronized scrolling, plus tracking the relative scroll position for zooming
let syncing = false;

leftPanel.addEventListener('scroll', () => {
    if (syncing) return;
    syncing = true;
    rightPanel.scrollTop = leftPanel.scrollTop;
    rightPanel.scrollLeft = leftPanel.scrollLeft;
    syncing = false;
});

rightPanel.addEventListener('scroll', () => {
    const maxScrollX = rightPanel.scrollWidth - rightPanel.clientWidth;
    const maxScrollY = rightPanel.scrollHeight - rightPanel.clientHeight;
    if (maxScrollX > 0 || maxScrollY > 0) {
        lastScrollPercent.x = maxScrollX > 0 ? rightPanel.scrollLeft / maxScrollX : 0;
        lastScrollPercent.y = maxScrollY > 0 ? rightPanel.scrollTop / maxScrollY : 0;
    }
    if (syncing) return;
    syncing = true;
    leftPanel.scrollTop = rightPanel.scrollTop;
    leftPanel.scrollLeft = rightPanel.scrollLeft;
    syncing = false;
});

// Keyboard navigation
document.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowLeft') navigate(-1);
    if (e.key === 'ArrowRight') navigate(1);
});

function showMessage(message) {
    leftPanel.innerHTML = `<div class="loading">${escapeHtml(message)}</div>`;
    rightPanel.innerHTML = `<div class="loading">${escapeHtml(message)}</div>`;
}

async function loadPage(index) {
    currentIndex = index;
    const token = ++loadToken;

    document.getElementById('prevBtn').disabled = currentIndex <= 0;
    document.getElementById('nextBtn').disabled = currentIndex >= totalPages - 1;
    showMessage('Loading...');

    try {
        // Page data is zoom-independent, so it is fetched once per page
        const response = await fetch(`/api/page/${index}`);
        const data = await response.json();
        if (token !== loadToken) return;  // a newer page was requested meanwhile

        if (data.error) {
            showMessage(data.error);
            return;
        }

        cachedPageData = data;
        totalPages = data.total_pages;
        document.getElementById('pageInfo').textContent =
            `Page ${currentIndex + 1} of ${totalPages}: ${data.filename}`;
        renderPage(data);
    } catch (err) {
        if (token === loadToken) showMessage(`Error: ${err.message}`);
    }
}

function boxStyle(b, s) {
    return `left:${Math.floor(b.x * s)}px;top:${Math.floor(b.y * s)}px;` +
        `width:${Math.floor(b.width * s)}px;height:${Math.floor(b.height * s)}px;`;
}

function boxesHtml(items, cls, s) {
    let html = '';
    for (const item of items) {
        html += `<div class="${cls}" style="${boxStyle(item, s)}"></div>`;
    }
    return html;
}

function renderPage(data, restoreScroll = null) {
    const s = zoomLevel / 100;
    const width = Math.floor(data.display_width * s);
    const height = Math.floor(data.display_height * s);

    // Left panel: image with solid overlay boxes
    leftPanel.innerHTML = `
        <div class="canvas-container">
            <div class="loading" id="imageLoading">Image is rendering...</div>
            <img src="/api/image/${currentIndex}?zoom=${zoomLevel}" alt="Page image" style="display:none">
            <div class="left-overlay" style="width:${width}px;height:${height}px;">` +
        boxesHtml(data.composed_blocks, 'left-composed-block', s) +
        boxesHtml(data.illustrations, 'left-illustration', s) +
        boxesHtml(data.lines, 'left-text-line', s) +
        boxesHtml(data.boxes, 'left-string', s) +
        '</div></div>';

    const img = leftPanel.querySelector('img');
    img.onload = () => {
        document.getElementById('imageLoading').style.display = 'none';
        img.style.display = 'block';
        leftPanel.scrollTop = rightPanel.scrollTop;
        leftPanel.scrollLeft = rightPanel.scrollLeft;
    };

    // Right panel: dashed boxes, with the recognised text on top
    let textHtml = `<div class="text-overlay" style="width:${width}px;height:${height}px;">` +
        boxesHtml(data.composed_blocks, 'composed-block', s) +
        boxesHtml(data.illustrations, 'illustration', s) +
        boxesHtml(data.lines, 'text-line', s);
    for (const box of data.boxes) {
        const fontSize = Math.max(8, Math.floor(box.height * s * 0.7));
        textHtml += `<div class="text-box" style="${boxStyle(box, s)}font-size:${fontSize}px;">${escapeHtml(box.content)}</div>`;
    }
    rightPanel.innerHTML = textHtml + '</div>';

    if (restoreScroll) {
        requestAnimationFrame(() => {
            const maxScrollX = rightPanel.scrollWidth - rightPanel.clientWidth;
            const maxScrollY = rightPanel.scrollHeight - rightPanel.clientHeight;
            rightPanel.scrollLeft = restoreScroll.scrollXPercent * maxScrollX;
            rightPanel.scrollTop = restoreScroll.scrollYPercent * maxScrollY;
        });
    }
}

const HTML_ESCAPES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };

function escapeHtml(text) {
    return String(text).replace(/[&<>"']/g, c => HTML_ESCAPES[c]);
}

function navigate(delta) {
    const newIndex = currentIndex + delta;
    if (newIndex >= 0 && newIndex < totalPages) {
        loadPage(newIndex);
    }
}

// Initial load
updateOverlays();
fetch('/api/info').then(r => r.json()).then(data => {
    totalPages = data.total_pages;
    if (totalPages > 0) {
        loadPage(0);
    } else {
        document.getElementById('pageInfo').textContent = 'No OCR files found';
        showMessage('No OCR files found. Run unpack.py first.');
    }
});
