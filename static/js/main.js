// --- Global Helper: Show Toast Message ---
function showToast(message, type = 'info') {
    console.log('Toast:', message, type);
    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    toast.style.position = 'fixed';
    toast.style.bottom = '20px';
    toast.style.right = '20px';
    toast.style.backgroundColor = type === 'error' ? '#EF4444' : '#10B981';
    toast.style.color = '#fff';
    toast.style.padding = '12px 24px';
    toast.style.borderRadius = '8px';
    toast.style.zIndex = '9999';
    toast.style.boxShadow = '0 4px 6px rgba(0,0,0,0.1)';
    toast.style.opacity = '0';
    toast.style.transition = 'opacity 0.3s ease';
    toast.textContent = message;
    document.body.appendChild(toast);

    // Trigger reflow for transition
    toast.offsetHeight;
    toast.style.opacity = '1';

    setTimeout(() => {
        toast.style.opacity = '0';
        setTimeout(() => toast.remove(), 300);
    }, 5000);
}
window.showToast = showToast;

document.addEventListener('DOMContentLoaded', () => {
    console.log('main.js loaded (v3.2)');
    // --- State Management ---
    let currentSessionId = null;
    let pollInterval = null;

    // --- Helper: Get Current Audit Type ---
    function getAuditType() {
        const path = window.location.pathname;
        if (path.includes('platform/dashboard') || path.includes('/platform/static')) return 'static';
        if (path.includes('platform/performance')) return 'performance';
        if (path.includes('platform/accessibility')) return 'accessibility';
        if (path.includes('phone-audit')) return 'phone';
        if (path.includes('h1-audit')) return 'h1';
        if (path.includes('scan/meta-tags')) return 'meta-tags';
        if (path.includes('scan/xml-sitemaps')) {
            console.log('Detected sitemap type from path:', path);
            return 'sitemap';
        }
        return 'static'; // Default
    }

    // --- File Upload Drag & Drop ---
    const dropZone = document.getElementById('drop-zone');
    if (dropZone) {
        ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(eventName => {
            dropZone.addEventListener(eventName, e => {
                e.preventDefault();
                e.stopPropagation();
            }, false);
        });

        ['dragenter', 'dragover'].forEach(eventName => {
            dropZone.addEventListener(eventName, () => {
                dropZone.style.borderColor = '#4F46E5';
                dropZone.style.backgroundColor = 'rgba(79, 70, 229, 0.05)';
            }, false);
        });

        ['dragleave', 'drop'].forEach(eventName => {
            dropZone.addEventListener(eventName, () => {
                dropZone.style.borderColor = '#2D3748';
                dropZone.style.backgroundColor = 'rgba(31, 41, 55, 0.4)';
            }, false);
        });

        dropZone.addEventListener('drop', e => {
            const files = e.dataTransfer.files;
            handleFiles(files);
        }, false);

        dropZone.addEventListener('click', () => {
            const input = document.createElement('input');
            input.type = 'file';
            input.accept = '.txt';
            input.onchange = e => handleFiles(e.target.files);
            input.click();
        });

        async function handleFiles(files) {
            if (files.length > 0) {
                const file = files[0];
                const text = await file.text();
                // Store file content in a hidden attribute or a global variable
                dropZone.dataset.fileContent = text;
                const uploadText = dropZone.querySelector('.upload-text');
                if (uploadText) {
                    uploadText.textContent = file.name;
                    uploadText.style.color = '#fff';
                }
            }
        }
    }

    // --- Custom Multiselect Initialization ---
    function initMultiselect(selector) {
        const multiselect = document.querySelector(selector);
        if (!multiselect) return;

        const display = multiselect.querySelector('.tags-input');
        const dropdown = multiselect.querySelector('.dropdown-menu');
        const placeholder = display.querySelector('.placeholder');

        // Toggle dropdown
        display.addEventListener('click', (e) => {
            e.stopPropagation();
            const isShown = dropdown.classList.toggle('show');
            if (isShown) {
                // Close other multiselects
                document.querySelectorAll('.dropdown-menu').forEach(d => {
                    if (d !== dropdown) d.classList.remove('show');
                });
            }
        });

        // Close dropdown when clicking outside
        document.addEventListener('click', () => {
            dropdown.classList.remove('show');
        });

        // Option selection
        dropdown.addEventListener('click', (e) => {
            e.stopPropagation();
            const option = e.target.closest('.dropdown-option');
            if (!option) return;

            const value = option.dataset.value;
            const text = option.textContent;

            if (value === 'all') {
                const isAllSelected = option.classList.contains('selected');
                const otherOptions = dropdown.querySelectorAll('.dropdown-option:not(.select-all-option)');

                if (isAllSelected) {
                    // Deselect All
                    option.classList.remove('selected');
                    otherOptions.forEach(opt => {
                        opt.classList.remove('selected');
                        removeTag(opt.dataset.value);
                    });
                } else {
                    // Select All
                    option.classList.add('selected');
                    otherOptions.forEach(opt => {
                        if (!opt.classList.contains('selected')) {
                            opt.classList.add('selected');
                            addTag(opt.dataset.value, opt.textContent);
                        }
                    });
                }
            } else {
                if (option.classList.toggle('selected')) {
                    addTag(value, text);
                } else {
                    removeTag(value);
                    const allOpt = dropdown.querySelector('.select-all-option');
                    if (allOpt) allOpt.classList.remove('selected');
                }
            }
            updatePlaceholder();
        });

        function addTag(value, text) {
            if (display.querySelector(`.tag[data-value="${value}"]`)) return;
            const tag = document.createElement('span');
            tag.className = 'tag';
            tag.dataset.value = value;
            tag.innerHTML = `${text}<span class="tag-remove">&times;</span>`;

            tag.querySelector('.tag-remove').addEventListener('click', (e) => {
                e.stopPropagation();
                removeTag(value);
                const opt = dropdown.querySelector(`.dropdown-option[data-value="${value}"]`);
                if (opt) opt.classList.remove('selected');
                const allOpt = dropdown.querySelector('.select-all-option');
                if (allOpt) allOpt.classList.remove('selected');
                updatePlaceholder();
            });

            display.appendChild(tag);
        }

        function removeTag(value) {
            const tag = display.querySelector(`.tag[data-value="${value}"]`);
            if (tag) tag.remove();
        }

        function updatePlaceholder() {
            const tags = display.querySelectorAll('.tag');
            if (tags.length > 0) {
                if (placeholder) placeholder.style.display = 'none';
            } else {
                if (placeholder) placeholder.style.display = 'block';
            }
        }
    }

    initMultiselect('#browser-multiselect');
    initMultiselect('#resolution-multiselect');

    // --- Start Audit Logic ---
    const startBtn = document.querySelector('.btn-primary');
    const auditModal = document.getElementById('audit-modal') || document.getElementById('progress-modal');

    // Modal Elements
    const stopBtn = document.querySelector('.stop-session-btn') || document.getElementById('stop-btn');
    const closeBtn = document.querySelector('.modal-close') || document.getElementById('close-modal');
    const viewReportBtn = document.querySelector('.view-report-btn') || document.getElementById('view-report-btn');
    const progressBar = document.querySelector('.audit-progress-bar') || document.getElementById('progress-bar');
    const progressContainer = document.querySelector('.audit-progress-container');
    const progressText = document.querySelector('.audit-progress-text') || document.getElementById('progress-text');
    const processedCount = document.getElementById('processed-url-count') || document.getElementById('progress-status');
    const subtitle = document.querySelector('.modal-subtitle');

    async function startAudit() {
        const type = getAuditType();
        console.log('Starting audit of type:', type);

        // Find project name more reliably
        const projectNameInput = document.querySelector('[name="session_name"]') || document.querySelector('.form-input');
        const projectName = projectNameInput ? projectNameInput.value.trim() : "";
        console.log('Project Name:', projectName);

        if (!projectName || projectName.toLowerCase() === 'select') {
            await window.showAlert('Project Name Required', 'Please enter a specific Project Name before starting the audit.');
            if (projectNameInput) {
                projectNameInput.focus();
                projectNameInput.style.borderColor = '#EF4444';
                // Add an input listener to clear the red border when user starts typing
                projectNameInput.addEventListener('input', () => {
                    projectNameInput.style.borderColor = '';
                }, { once: true });
            }
            return;
        }

        // Collect URLs
        const textarea = document.querySelector('[name="manual_urls"]') || document.querySelector('.form-textarea:not([name="target_numbers"])');
        const singleUrlInput = document.querySelector('[name="url"]') || document.querySelector('[name="sitemap_url"]');
        const liveInput = document.querySelector('[name="live_url"]');
        const stagingInput = document.querySelector('[name="staging_url"]');

        let urls = [];
        if (textarea) {
            urls = textarea.value.split('\n').filter(u => u.trim());
        } else if (singleUrlInput) {
            console.log('Found singleUrlInput:', singleUrlInput.name, singleUrlInput.value);
            urls = [singleUrlInput.value.trim()].filter(u => u);
        } else if (type === 'meta-tags') {
            if (liveInput && liveInput.value.trim()) urls.push(liveInput.value.trim());
            if (stagingInput && stagingInput.value.trim()) urls.push(stagingInput.value.trim());
        }
        console.log('URLs collected:', urls);

        if (urls.length === 0 && type !== 'sitemap') {
            await window.showAlert('URLs Required', 'Please provide at least one URL before starting the audit.');
            if (textarea) textarea.focus();
            else if (singleUrlInput) singleUrlInput.focus();
            return;
        }

        // Form Payload
        const formData = new FormData();
        formData.append('session_name', projectName);

        if (urls.length > 0) {
            formData.append('manual_urls', urls.join('\n'));
        }

        if (type === 'meta-tags' && liveInput && stagingInput) {
            formData.append('live_url', liveInput.value.trim());
            formData.append('staging_url', stagingInput.value.trim());
        }

        let endpoint = `/upload/${type}`;

        if (type === 'static') {
            const browserList = Array.from(document.querySelectorAll('#browser-multiselect .tag')).map(t => t.dataset.value);
            const resList = Array.from(document.querySelectorAll('#resolution-multiselect .tag')).map(t => t.dataset.value);
            formData.append('browsers', JSON.stringify(browserList.length ? browserList : ['chromium']));
            formData.append('resolutions', JSON.stringify(resList.length ? resList : ['1920x1080']));
        } else if (type === 'performance') {
            const activeEnv = document.querySelector('.env-option.active');
            formData.append('strategy', activeEnv ? activeEnv.dataset.env : 'desktop');
        } else if (type === 'dynamic') {
            const browserList = Array.from(document.querySelectorAll('#browser-multiselect .tag')).map(t => t.dataset.value);
            const resList = Array.from(document.querySelectorAll('#resolution-multiselect .tag')).map(t => t.dataset.value);
            formData.append('browsers', JSON.stringify(browserList.length ? browserList : ['Chrome']));
            formData.append('resolutions', JSON.stringify(resList.length ? resList : ['1920x1080']));
        } else if (type === 'phone') {
            formData.append('target_numbers', '');
            formData.append('options', JSON.stringify(['format', 'links', 'schema']));
        } else if (type === 'sitemap') {
            console.log('Special handling for sitemap. URL:', urls[0]);
            formData.append('sitemap_url', urls[0]);
            endpoint = '/upload/sitemaps';
        }
        console.log('Final Endpoint:', endpoint);

        try {
            const response = await fetch(endpoint, {
                method: 'POST',
                body: formData
            });

            if (!response.ok) {
                const errData = await response.json().catch(() => ({}));
                throw new Error(errData.detail || errData.error || 'Failed to start audit');
            }
            const data = await response.json();
            console.log('Audit started:', data);
            currentSessionId = data.session || data.session_id;

            if (auditModal) auditModal.style.display = 'flex';
            resetModalUI();
            startPolling(type, currentSessionId);
        } catch (err) {
            showToast(err.message, 'error');
        }
    }

    function resetModalUI() {
        if (progressBar) {
            progressBar.style.width = '0%';
            progressBar.classList.remove('success');
        }
        if (progressContainer) progressContainer.classList.remove('success');
        if (progressText) progressText.textContent = '0%';
        if (processedCount) processedCount.textContent = 'Preparing...';
        if (stopBtn) stopBtn.style.display = 'inline-flex';
        if (viewReportBtn) viewReportBtn.style.display = 'none';
        if (subtitle) subtitle.textContent = 'Audit is running in the background...';
    }

    function startPolling(type, sessionId) {
        if (pollInterval) clearInterval(pollInterval);
        pollInterval = setInterval(async () => {
            try {
                const response = await fetch(`/progress/${type}/${sessionId}`);
                if (!response.ok) return;
                const data = await response.json();

                const total = data.total || data.total_expected || 1;
                const percent = Math.min(100, Math.floor((data.completed / total) * 100)) || 0;

                if (progressBar) progressBar.style.width = `${percent}%`;
                if (progressText) progressText.textContent = `${percent}%`;

                const processedSpan = document.getElementById('processed-url-count');
                const totalSpan = document.getElementById('total-url-count');

                if (processedSpan && totalSpan) {
                    processedSpan.textContent = data.completed;
                    totalSpan.textContent = total;
                } else if (processedCount) {
                    processedCount.textContent = `Completed ${data.completed} of ${total}`;
                }

                if (data.status === 'completed' || percent >= 100) {
                    clearInterval(pollInterval);
                    onAuditComplete(type, sessionId);
                } else if (data.status === 'error') {
                    clearInterval(pollInterval);
                    showToast('An error occurred during the audit.', 'error');
                    if (auditModal) auditModal.style.display = 'none';
                }
            } catch (err) {
                console.error('Polling error:', err);
            }
        }, 2000);
    }

    function onAuditComplete(type, sessionId) {
        if (progressBar) progressBar.classList.add('success');
        if (progressContainer) progressContainer.classList.add('success');
        if (progressText) progressText.textContent = '100%';
        if (stopBtn) stopBtn.style.display = 'none';
        if (viewReportBtn) {
            viewReportBtn.style.display = 'inline-block';
            viewReportBtn.href = `/results/${type}/${sessionId}`;
        }
        if (subtitle) subtitle.textContent = 'Audit completed successfully!';
    }

    // --- Start Audit Buttons ---
    document.body.addEventListener('click', (e) => {
        const startBtn = e.target.closest('.start-audit-btn') || e.target.closest('.btn-primary');
        if (startBtn && (startBtn.classList.contains('start-audit-btn') || startBtn.textContent.includes('Start'))) {
            startAudit();
        }
    });

    // --- Confirmation Modals ---
    window.showConfirm = function (title, message) {
        return new Promise((resolve) => {
            const modal = document.getElementById('confirm-modal');
            const titleEl = document.getElementById('confirm-title');
            const msgEl = document.getElementById('confirm-message');
            const proceedBtn = document.getElementById('confirm-proceed');
            const cancelBtn = document.getElementById('confirm-cancel');

            if (!modal || !titleEl || !msgEl || !proceedBtn || !cancelBtn) {
                resolve(confirm(message));
                return;
            }

            titleEl.textContent = title;
            msgEl.textContent = message;
            modal.style.display = 'flex';

            const onConfirm = () => { cleanup(); resolve(true); };
            const onCancel = () => { cleanup(); resolve(false); };
            const cleanup = () => {
                proceedBtn.removeEventListener('click', onConfirm);
                cancelBtn.removeEventListener('click', onCancel);
                modal.style.display = 'none';
            };
            proceedBtn.addEventListener('click', onConfirm);
            cancelBtn.addEventListener('click', onCancel);
        });
    };

    window.showAlert = function (title, message) {
        return new Promise((resolve) => {
            const modal = document.getElementById('confirm-modal');
            const titleEl = document.getElementById('confirm-title');
            const msgEl = document.getElementById('confirm-message');
            const proceedBtn = document.getElementById('confirm-proceed');
            const cancelBtn = document.getElementById('confirm-cancel');

            if (!modal || !titleEl || !msgEl || !proceedBtn || !cancelBtn) {
                alert(message);
                resolve();
                return;
            }

            titleEl.textContent = title;
            msgEl.textContent = message;
            cancelBtn.style.display = 'none';
            modal.style.display = 'flex';

            const onConfirm = () => {
                cancelBtn.style.display = 'block';
                proceedBtn.removeEventListener('click', onConfirm);
                modal.style.display = 'none';
                resolve();
            };
            proceedBtn.addEventListener('click', onConfirm);
        });
    };

    // --- Device Lab Logic ---
    const deviceLabContainer = document.querySelector('.device-frames-container');
    if (deviceLabContainer) {
        const urlInput = document.querySelector('.url-input-wrapper input');
        const loadBtn = document.querySelector('.load-btn');
        const orientationBtns = document.querySelectorAll('.orientation-btn');
        const addSizeBtn = document.querySelector('.add-size-btn');
        const addAllToggle = document.querySelector('.device-lab-controls .toggle-switch input');
        const widthInput = document.querySelector('.dimension-input[placeholder="W"]');
        const heightInput = document.querySelector('.dimension-input[placeholder="H"]');

        const updateDeviceUrls = (url) => {
            if (!url) return;
            if (!url.startsWith('http')) url = 'https://' + url;
            const proxiedUrl = `/api/proxy?url=${encodeURIComponent(url)}`;
            console.log('Loading proxied URL:', proxiedUrl);
            document.querySelectorAll('.device-content').forEach(iframe => {
                iframe.src = proxiedUrl;
            });
        };

        if (loadBtn && urlInput) {
            loadBtn.addEventListener('click', () => updateDeviceUrls(urlInput.value));
            urlInput.addEventListener('keypress', (e) => {
                if (e.key === 'Enter') updateDeviceUrls(urlInput.value);
            });
        }

        orientationBtns.forEach(btn => {
            btn.addEventListener('click', () => {
                orientationBtns.forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                const isLandscape = btn.title === 'Landscape';

                document.querySelectorAll('.device-frame-wrapper').forEach(wrapper => {
                    const frame = wrapper.querySelector('.device-frame');
                    const span = wrapper.querySelector('.device-header span');

                    const match = span.textContent.match(/(\d+)\s*x\s*(\d+)/);
                    if (match) {
                        let w = parseInt(match[1]);
                        let h = parseInt(match[2]);

                        if (isLandscape && w < h) {
                            [w, h] = [h, w];
                        } else if (!isLandscape && w > h) {
                            [w, h] = [h, w];
                        }

                        frame.style.width = `${w}px`;
                        frame.style.height = `${h}px`;
                        span.textContent = span.textContent.replace(/\d+\s*x\s*\d+/, `${w} x ${h}`);
                    }
                });
            });
        });

        if (addSizeBtn) {
            addSizeBtn.addEventListener('click', () => {
                const w = widthInput.value || 375;
                const h = heightInput.value || 667;
                let url = urlInput.value || 'about:blank';
                if (url !== 'about:blank') {
                    if (!url.startsWith('http')) url = 'https://' + url;
                    url = `/api/proxy?url=${encodeURIComponent(url)}`;
                }

                const wrapper = document.createElement('div');
                wrapper.className = 'device-frame-wrapper';
                wrapper.innerHTML = `
                    <div class="device-header">
                        <img src="/static/svg/phone-icon.svg" width="18" height="18">
                        <span>Custom (${w} x ${h})</span>
                        <img src="/static/svg/close-red.svg" class="device-close" width="16" height="16">
                    </div>
                    <div class="device-frame" style="width: ${w}px; height: ${h}px;">
                        <iframe src="${url}" class="device-content"></iframe>
                    </div>
                `;
                deviceLabContainer.appendChild(wrapper);
            });
        }

        if (addAllToggle) {
            addAllToggle.addEventListener('change', () => {
                if (addAllToggle.checked) {
                    const presets = [
                        { name: 'iPhone SE', w: 375, h: 667, icon: 'phone-icon' },
                        { name: 'iPhone 14 Pro', w: 393, h: 852, icon: 'phone-icon' },
                        { name: 'Pixel 7', w: 412, h: 915, icon: 'phone-icon' },
                        { name: 'iPad Air', w: 820, h: 1180, icon: 'tablet-icon' },
                        { name: 'MacBook Air', w: 1280, h: 800, icon: 'tablet-icon' }
                    ];

                    presets.forEach(p => {
                        let url = urlInput.value || 'about:blank';
                        if (url !== 'about:blank') {
                            if (!url.startsWith('http')) url = 'https://' + url;
                            url = `/api/proxy?url=${encodeURIComponent(url)}`;
                        }

                        const wrapper = document.createElement('div');
                        wrapper.className = 'device-frame-wrapper';
                        wrapper.innerHTML = `
                            <div class="device-header">
                                <img src="/static/svg/${p.icon}.svg" width="18" height="18">
                                <span>${p.name} (${p.w} x ${p.h})</span>
                                <img src="/static/svg/close-red.svg" class="device-close" width="16" height="16">
                            </div>
                            <div class="device-frame" style="width: ${p.w}px; height: ${p.h}px;">
                                <iframe src="${url}" class="device-content"></iframe>
                            </div>
                        `;
                        deviceLabContainer.appendChild(wrapper);
                    });
                }
            });
        }

        deviceLabContainer.addEventListener('click', (e) => {
            if (e.target.classList.contains('device-close')) {
                e.target.closest('.device-frame-wrapper').remove();
            }
        });
    }

    // --- Logout & View History Buttons ---
    document.body.addEventListener('click', (e) => {
        // Handle Logout
        const navItem = e.target.closest('.nav-item');
        if (navItem && navItem.textContent.trim().includes('Logout')) {
            window.location.href = '/logout';
            return;
        }

        // Handle History
        const historyBtn = e.target.closest('.view-history-btn');
        if (historyBtn) {
            const type = historyBtn.dataset.type;
            if (type) {
                window.location.href = `/platform/history?type=${type}`;
            }
        }
    });
});
