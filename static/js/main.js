/**
 * AÇIK NOT HAVUZU
 * Üniversite Ders Notu ve Kaynak Dayanışma Platformu - Frontend Modülü
 */

document.addEventListener('DOMContentLoaded', () => {
    initPendingToast();
    initThemeToggle();
    initVoteButtons();
    initBookmarkButtons();
    initWantRequestButtons();
    initReportModal();
    initPreviewModal();
    initAdminEditModal();
    initAdminRejectModal();
    initAdminResetPasswordModal();
    initAdminUserRoleModal();
    initUserContentEditModals();
    initCourseSuggestionForm();
    initUploadDropzone();
    initFilterLiveSync();
    initFormSubmitGuards();
    initAdminHashTab();
});

function initPendingToast() {
    try {
        const raw = sessionStorage.getItem('suk_pending_toast');
        if (!raw) return;
        sessionStorage.removeItem('suk_pending_toast');
        const payload = JSON.parse(raw);
        if (payload && payload.message) {
            showToast(payload.message, payload.type || 'success', payload.duration || 6000);
        }
    } catch (e) {}
}

function getCsrfToken() {
    return document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
}

function trFoldJs(text) {
    if (!text) return '';
    return String(text)
        .replace(/İ/g, 'i')
        .replace(/I/g, 'i')
        .replace(/ı/g, 'i')
        .replace(/Ş/g, 's')
        .replace(/ş/g, 's')
        .replace(/Ğ/g, 'g')
        .replace(/ğ/g, 'g')
        .replace(/Ü/g, 'u')
        .replace(/ü/g, 'u')
        .replace(/Ö/g, 'o')
        .replace(/ö/g, 'o')
        .replace(/Ç/g, 'c')
        .replace(/ç/g, 'c')
        .toLowerCase()
        .trim();
}

/* ==========================================================================
   KARANLIK / AYDINLIK TEMA GEÇİŞİ
   ========================================================================== */
function initThemeToggle() {
    const btn = document.getElementById('themeToggleBtn');
    const icon = document.getElementById('themeToggleIcon');
    if (!btn || !icon) return;

    const applyTheme = (theme) => {
        document.documentElement.setAttribute('data-theme', theme);
        document.documentElement.setAttribute('data-bs-theme', theme);
        try {
            localStorage.setItem('suk_theme', theme);
        } catch (e) {}
        if (theme === 'dark') {
            icon.className = 'fa-solid fa-sun text-warning';
            btn.title = 'Aydınlık Temaya Geç';
        } else {
            icon.className = 'fa-solid fa-moon';
            btn.title = 'Karanlık Temaya Geç';
        }
    };

    const current = document.documentElement.getAttribute('data-theme') || 'light';
    applyTheme(current);

    btn.addEventListener('click', () => {
        const active = document.documentElement.getAttribute('data-theme') || 'light';
        applyTheme(active === 'dark' ? 'light' : 'dark');
    });
}

/* ==========================================================================
   TOAST BİLDİRİM YARDIMCISI (XSS Güvenli)
   ========================================================================== */
function showToast(message, type = 'info', durationMs = 4500) {
    let container = document.getElementById('toast-container');
    if (!container) {
        container = document.createElement('div');
        container.id = 'toast-container';
        container.className = 'toast-container';
        document.body.appendChild(container);
    }

    const toast = document.createElement('div');
    toast.className = 'custom-toast';

    let iconClass = 'fa-circle-info';
    let iconColor = '#38bdf8';
    if (type === 'success') {
        iconClass = 'fa-circle-check';
        iconColor = '#34d399';
    } else if (type === 'error' || type === 'danger') {
        iconClass = 'fa-circle-exclamation';
        iconColor = '#f87171';
    }

    const iconEl = document.createElement('i');
    iconEl.className = `fa-solid ${iconClass}`;
    iconEl.style.color = iconColor;
    iconEl.style.fontSize = '1.15rem';

    const spanEl = document.createElement('span');
    spanEl.textContent = String(message || '');

    toast.appendChild(iconEl);
    toast.appendChild(spanEl);
    container.appendChild(toast);

    setTimeout(() => {
        toast.style.transition = 'opacity 0.3s ease, transform 0.3s ease';
        toast.style.opacity = '0';
        toast.style.transform = 'translateY(10px)';
        setTimeout(() => toast.remove(), 300);
    }, durationMs);
}

/* ==========================================================================
   OY VERME (FAYDALI / YETERSİZ) - SUNUCU TABANLI TEKİLLEŞTİRME
   ========================================================================== */
function initVoteButtons() {
    const syncVoteUI = (noteId, activeVote, upvotes, downvotes, score) => {
        document.querySelectorAll(`.btn-vote[data-note-id="${noteId}"]`).forEach(btn => {
            const type = btn.dataset.voteType;
            btn.classList.remove('voted-up', 'voted-down');
            if (activeVote && type === activeVote) {
                btn.classList.add(type === 'up' ? 'voted-up' : 'voted-down');
            }
            const countEl = btn.querySelector('.vote-count');
            if (countEl && typeof upvotes === 'number' && typeof downvotes === 'number') {
                countEl.textContent = type === 'up' ? upvotes : downvotes;
            }
        });

        const netScoreVal = document.getElementById('detailNetScoreVal');
        const netScoreBox = document.getElementById('detailNetScore');
        if (netScoreVal && typeof score === 'number') {
            netScoreVal.textContent = score;
            if (netScoreBox) {
                netScoreBox.classList.remove('text-success', 'text-danger', 'text-muted');
                netScoreBox.classList.add(score > 0 ? 'text-success' : (score < 0 ? 'text-danger' : 'text-muted'));
            }
        }
    };

    document.addEventListener('click', async (e) => {
        const btn = e.target.closest('.btn-vote');
        if (!btn || btn.disabled) return;
        e.preventDefault();

        const noteId = btn.dataset.noteId;
        const voteType = btn.dataset.voteType;
        if (!noteId || !voteType) return;

        const isAlreadyActive = btn.classList.contains(voteType === 'up' ? 'voted-up' : 'voted-down');
        const action = isAlreadyActive ? 'remove' : 'set';
        btn.disabled = true;

        try {
            const response = await fetch(`/api/vote/${noteId}`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Requested-With': 'XMLHttpRequest',
                    'X-CSRF-Token': getCsrfToken()
                },
                body: JSON.stringify({
                    vote_type: voteType,
                    action: action
                })
            });

            const result = await response.json();

            if (response.status === 401 && result.redirect_url) {
                showToast(result.message || 'Oy vermek için giriş yapmalısınız.', 'error');
                setTimeout(() => { window.location.href = result.redirect_url; }, 900);
                return;
            }

            if (response.ok && result.success) {
                syncVoteUI(noteId, result.active_vote || null, result.upvotes, result.downvotes, result.score);
                showToast(
                    action === 'remove'
                        ? 'Oyunuz geri alındı.'
                        : (voteType === 'up'
                            ? 'Faydalı oyu kaydedildi! Dayanışmaya katkınız için teşekkürler.'
                            : 'Geri bildiriminiz kaydedildi.'),
                    'success'
                );
            } else {
                showToast(result.message || 'Oy kaydedilemedi.', 'error');
            }
        } catch (err) {
            console.error('Vote error:', err);
            showToast('Bir bağlantı hatası oluştu.', 'error');
        } finally {
            btn.disabled = false;
        }
    });
}

/* ==========================================================================
   NOT İSTEĞİ PANOSU - "BEN DE ARIYORUM" BUTONU (SUNUCU TABANLI TEKİLLEŞTİRME)
   ========================================================================== */
function initWantRequestButtons() {
    document.addEventListener('click', async (e) => {
        const btn = e.target.closest('.btn-want-request');
        if (!btn || btn.disabled) return;

        const reqId = btn.dataset.requestId;
        if (!reqId) return;

        const isAlready = btn.classList.contains('active');
        const action = isAlready ? 'remove' : 'add';
        btn.disabled = true;

        try {
            const resp = await fetch(`/api/requests/${reqId}/want`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Requested-With': 'XMLHttpRequest',
                    'X-CSRF-Token': getCsrfToken()
                },
                body: JSON.stringify({ action })
            });
            const data = await resp.json();

            if (resp.status === 401 && data.redirect_url) {
                showToast(data.message || 'Destek vermek için giriş yapmalısınız.', 'error');
                setTimeout(() => { window.location.href = data.redirect_url; }, 900);
                return;
            }

            if (resp.ok && data.success) {
                const countBadge = btn.querySelector('.want-count');
                if (countBadge) countBadge.textContent = data.want_count;
                btn.classList.toggle('active', Boolean(data.wanted));
                showToast(data.wanted ? 'İsteğe destek eklendi!' : 'İstek desteğiniz geri çekildi.', 'success');
            } else {
                showToast(data.message || 'İşlem başarısız.', 'error');
            }
        } catch (err) {
            showToast('Bağlantı hatası oluştu.', 'error');
        } finally {
            btn.disabled = false;
        }
    });
}

/* ==========================================================================
   HATALI İÇERİK BİLDİRİMİ (REPORT MODAL)
   ========================================================================== */
let activeReportNoteId = null;

function initReportModal() {
    const modalEl = document.getElementById('reportModal');
    const submitBtn = document.getElementById('btnSubmitReport');
    const noteTitleSpan = document.getElementById('reportNoteTitle');
    const reasonSelect = document.getElementById('reportReason');
    const otherDetails = document.getElementById('reportOtherDetails');

    if (!modalEl || !submitBtn) return;

    const bsModal = new bootstrap.Modal(modalEl);

    document.addEventListener('click', (e) => {
        const btn = e.target.closest('.btn-report');
        if (!btn) return;
        activeReportNoteId = btn.dataset.noteId;
        const title = btn.dataset.noteTitle || 'Bu Not';
        if (noteTitleSpan) noteTitleSpan.textContent = title;
        if (otherDetails) otherDetails.value = '';
        bsModal.show();
    });

    submitBtn.addEventListener('click', async () => {
        if (!activeReportNoteId) return;

        const reason = reasonSelect ? reasonSelect.value : 'Belirtilmedi';
        const details = otherDetails ? otherDetails.value.trim() : '';

        submitBtn.disabled = true;
        submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>İletiliyor...';

        try {
            const response = await fetch(`/api/report/${activeReportNoteId}`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Requested-With': 'XMLHttpRequest',
                    'X-CSRF-Token': getCsrfToken()
                },
                body: JSON.stringify({ reason, details })
            });

            const result = await response.json();

            if (response.status === 401 && result.redirect_url) {
                bsModal.hide();
                showToast(result.message || 'Bildirim göndermek için giriş yapmalısınız.', 'error');
                setTimeout(() => { window.location.href = result.redirect_url; }, 900);
                return;
            }

            if (response.ok && result.success) {
                bsModal.hide();
                showToast(result.message, 'success');
            } else {
                showToast(result.message || 'Bildirim iletilemedi.', 'error');
            }
        } catch (err) {
            console.error('Report error:', err);
            showToast('Bağlantı hatası oluştu.', 'error');
        } finally {
            submitBtn.disabled = false;
            submitBtn.innerHTML = '<i class="fa-solid fa-paper-plane me-1"></i> Bildirimi Gönder';
        }
    });
}

/* ==========================================================================
   PDF.JS TAM ÇOK SAYFALI PDF OKUYUCU & ÖNİZLEME MODALI
   ========================================================================== */
let activePdfAbortController = null;

async function renderPdfIntoContainer(containerEl, pdfUrl, bundleFiles = null) {
    if (!containerEl) return;

    if (activePdfAbortController) {
        activePdfAbortController.abort();
    }
    activePdfAbortController = new AbortController();
    const signal = activePdfAbortController.signal;

    containerEl.innerHTML = `
        <div class="d-flex flex-column align-items-center justify-content-center h-100 text-light p-4">
            <div class="spinner-border text-info mb-3" role="status"></div>
            <div class="small">PDF belgesi yükleniyor, lütfen bekleyiniz...</div>
        </div>
    `;

    // Çoklu PDF varsa üstte PDF seçici çubuğunu hazırla
    const hasBundle = Array.isArray(bundleFiles) && bundleFiles.length > 1;
    let activeUrl = pdfUrl;
    if (hasBundle) {
        const matched = bundleFiles.find(f => f.preview_url === pdfUrl);
        if (!matched) activeUrl = bundleFiles[0].preview_url;
    }

    const mountIframeFallback = () => {
        const iframe = document.createElement('iframe');
        iframe.src = `${activeUrl}#toolbar=1`;
        iframe.className = 'preview-iframe';
        iframe.title = 'PDF Önizleme';
        containerEl.innerHTML = '';
        containerEl.appendChild(iframe);
    };

    // PDF.js kütüphanesi yoksa doğrudan iframe yedeğine geç
    if (typeof window.pdfjsLib === 'undefined') {
        mountIframeFallback();
        return;
    }

    try {
        window.pdfjsLib.GlobalWorkerOptions.workerSrc =
            'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js';

        const resp = await fetch(activeUrl, { signal, credentials: 'same-origin' });
        if (resp.status === 401 || resp.status === 403) {
            let errPayload = {};
            try {
                errPayload = await resp.json();
            } catch (e) {}
            const isLogin = resp.status === 401 || errPayload.reason === 'login_required';
            const gateBox = document.createElement('div');
            gateBox.className = 'd-flex flex-column align-items-center justify-content-center h-100 text-center p-4 text-light';

            const iconWrap = document.createElement('div');
            iconWrap.className = 'rounded-circle bg-warning bg-opacity-25 text-warning d-inline-flex align-items-center justify-content-center mb-3';
            iconWrap.style.width = '56px';
            iconWrap.style.height = '56px';
            iconWrap.innerHTML = '<i class="fa-solid fa-lock fs-4"></i>';

            const heading = document.createElement('h5');
            heading.className = 'fw-bold mb-2';
            heading.textContent = isLogin
                ? 'Önizleme ve İndirme İçin Giriş Gerekli'
                : 'İndirme Hakkınız Bulunmuyor';

            const msg = document.createElement('p');
            msg.className = 'small text-light opacity-75 mb-3';
            msg.style.maxWidth = '420px';
            msg.textContent = errPayload.message || (
                isLogin
                    ? 'Bu notu tam önizlemek ve indirmek için giriş yapın veya ücretsiz hesap açın.'
                    : 'Ders notu paylaşarak +5 hak veya notları değerlendirerek +1 hak kazanabilirsiniz.'
            );

            const btnRow = document.createElement('div');
            btnRow.className = 'd-flex gap-2 flex-wrap justify-content-center';

            const primaryLink = document.createElement('a');
            primaryLink.className = 'btn btn-primary-action px-4';
            primaryLink.href = errPayload.redirect_url || (isLogin ? '/giris' : '/not-yukle');
            primaryLink.innerHTML = isLogin
                ? '<i class="fa-solid fa-right-to-bracket me-1"></i> Giriş Yap'
                : '<i class="fa-solid fa-cloud-arrow-up me-1"></i> Not Paylaş (+5 Hak)';
            btnRow.appendChild(primaryLink);

            if (isLogin) {
                const regLink = document.createElement('a');
                regLink.className = 'btn btn-outline-light px-4';
                regLink.href = '/kayit';
                regLink.innerHTML = '<i class="fa-solid fa-user-plus me-1"></i> Kayıt Ol';
                btnRow.appendChild(regLink);
            }

            gateBox.appendChild(iconWrap);
            gateBox.appendChild(heading);
            gateBox.appendChild(msg);
            gateBox.appendChild(btnRow);

            containerEl.innerHTML = '';
            containerEl.appendChild(gateBox);
            return;
        }
        if (!resp.ok) {
            throw new Error(`HTTP ${resp.status}`);
        }
        const arrayBuffer = await resp.arrayBuffer();
        if (signal.aborted) return;

        const loadingTask = window.pdfjsLib.getDocument({ data: arrayBuffer });
        const pdfDoc = await loadingTask.promise;
        if (signal.aborted) {
            pdfDoc.destroy();
            return;
        }

        const totalPages = pdfDoc.numPages;
        let fitMode = 'page'; // 'page' (sayfanın tamamı sığsın) | 'width' (genişliğe sığdır)
        let zoomFactor = 1.0;

        containerEl.innerHTML = '';

        const toolbar = document.createElement('div');
        toolbar.className = 'pdf-reader-toolbar';

        const leftGroup = document.createElement('div');
        leftGroup.className = 'd-flex align-items-center gap-2 flex-wrap';

        if (hasBundle) {
            const fileSelect = document.createElement('select');
            fileSelect.className = 'form-select form-select-sm bg-dark text-light border-secondary';
            fileSelect.style.maxWidth = '280px';
            bundleFiles.forEach((f, idx) => {
                const opt = document.createElement('option');
                opt.value = f.preview_url;
                opt.textContent = `${idx + 1}/${bundleFiles.length}: ${f.original_name} (${f.page_count}s)`;
                if (f.preview_url === activeUrl) opt.selected = true;
                fileSelect.appendChild(opt);
            });
            fileSelect.addEventListener('change', () => {
                renderPdfIntoContainer(containerEl, fileSelect.value, bundleFiles);
            });
            leftGroup.appendChild(fileSelect);
        }

        const pageInfo = document.createElement('span');
        pageInfo.className = 'fw-semibold';
        pageInfo.textContent = `${totalPages} Sayfa`;
        leftGroup.appendChild(pageInfo);

        const zoomControls = document.createElement('div');
        zoomControls.className = 'd-flex align-items-center gap-1 flex-wrap';

        const btnFitToggle = document.createElement('button');
        btnFitToggle.type = 'button';
        btnFitToggle.className = 'btn btn-sm btn-outline-info py-0 px-2 me-1';
        btnFitToggle.textContent = 'Genişliğe Sığdır';
        btnFitToggle.title = 'Sayfayı Tam Sığdır / Genişliğe Sığdır';

        const btnZoomOut = document.createElement('button');
        btnZoomOut.type = 'button';
        btnZoomOut.className = 'btn btn-sm btn-outline-light py-0 px-2';
        btnZoomOut.title = 'Uzaklaştır';
        btnZoomOut.innerHTML = '<i class="fa-solid fa-magnifying-glass-minus"></i>';

        const zoomLabel = document.createElement('span');
        zoomLabel.className = 'px-2 font-monospace';
        zoomLabel.textContent = '100%';

        const btnZoomIn = document.createElement('button');
        btnZoomIn.type = 'button';
        btnZoomIn.className = 'btn btn-sm btn-outline-light py-0 px-2';
        btnZoomIn.title = 'Yakınlaştır';
        btnZoomIn.innerHTML = '<i class="fa-solid fa-magnifying-glass-plus"></i>';

        zoomControls.appendChild(btnFitToggle);
        zoomControls.appendChild(btnZoomOut);
        zoomControls.appendChild(zoomLabel);
        zoomControls.appendChild(btnZoomIn);
        toolbar.appendChild(leftGroup);
        toolbar.appendChild(zoomControls);

        const scrollArea = document.createElement('div');
        scrollArea.className = 'pdf-reader-scroll';

        containerEl.appendChild(toolbar);
        containerEl.appendChild(scrollArea);

        const pageWrappers = [];
        for (let p = 1; p <= totalPages; p++) {
            const wrapper = document.createElement('div');
            wrapper.className = 'pdf-page-wrapper is-loading';
            wrapper.dataset.pageNum = String(p);
            wrapper.dataset.renderKey = '';

            const badge = document.createElement('span');
            badge.className = 'pdf-page-badge';
            badge.textContent = `${p} / ${totalPages}`;

            const placeholder = document.createElement('div');
            placeholder.className = 'text-muted small p-4';
            placeholder.textContent = `Sayfa ${p} hazırlanıyor...`;

            wrapper.appendChild(badge);
            wrapper.appendChild(placeholder);
            scrollArea.appendChild(wrapper);
            pageWrappers.push(wrapper);
        }

        const renderPage = async (wrapper) => {
            const pageNum = Number(wrapper.dataset.pageNum);
            const targetKey = `${fitMode}:${zoomFactor}`;
            if (wrapper.dataset.renderKey === targetKey) return;
            wrapper.dataset.renderKey = targetKey;

            try {
                const page = await pdfDoc.getPage(pageNum);
                if (signal.aborted) return;

                const availWidth = Math.max(280, scrollArea.clientWidth - 40);
                const availHeight = Math.max(320, scrollArea.clientHeight - 36);
                const baseViewport = page.getViewport({ scale: 1 });

                let baseScale = availWidth / baseViewport.width;
                if (fitMode === 'page') {
                    baseScale = Math.min(availWidth / baseViewport.width, availHeight / baseViewport.height);
                }
                const finalScale = Math.max(0.35, Math.min(2.6, baseScale * zoomFactor));
                const viewport = page.getViewport({ scale: finalScale });

                const canvas = document.createElement('canvas');
                const ctx = canvas.getContext('2d');
                const outputScale = window.devicePixelRatio || 1;
                canvas.width = Math.floor(viewport.width * outputScale);
                canvas.height = Math.floor(viewport.height * outputScale);
                canvas.style.width = `${Math.floor(viewport.width)}px`;
                canvas.style.height = `${Math.floor(viewport.height)}px`;

                const renderContext = {
                    canvasContext: ctx,
                    transform: outputScale !== 1 ? [outputScale, 0, 0, outputScale, 0, 0] : null,
                    viewport: viewport
                };

                await page.render(renderContext).promise;
                if (signal.aborted) return;

                const badge = wrapper.querySelector('.pdf-page-badge');
                wrapper.classList.remove('is-loading');
                wrapper.innerHTML = '';
                wrapper.appendChild(canvas);
                if (badge) wrapper.appendChild(badge);
            } catch (err) {
                wrapper.dataset.renderKey = '';
            }
        };

        const observer = new IntersectionObserver((entries) => {
            entries.forEach(entry => {
                if (entry.isIntersecting) {
                    renderPage(entry.target);
                }
            });
        }, { root: scrollArea, rootMargin: '450px 0px' });

        pageWrappers.forEach(w => observer.observe(w));
        if (pageWrappers[0]) renderPage(pageWrappers[0]);
        if (pageWrappers[1]) renderPage(pageWrappers[1]);

        const triggerRerenderVisible = () => {
            zoomLabel.textContent = `${Math.round(zoomFactor * 100)}%`;
            pageWrappers.forEach(w => {
                w.dataset.renderKey = '';
            });
            const scrollTop = scrollArea.scrollTop;
            const scrollBottom = scrollTop + scrollArea.clientHeight + 450;
            pageWrappers.forEach(w => {
                if (w.offsetTop + w.offsetHeight >= scrollTop - 450 && w.offsetTop <= scrollBottom) {
                    renderPage(w);
                }
            });
        };

        btnFitToggle.addEventListener('click', () => {
            fitMode = fitMode === 'page' ? 'width' : 'page';
            zoomFactor = 1.0;
            btnFitToggle.textContent = fitMode === 'page' ? 'Genişliğe Sığdır' : 'Tam Sayfa Sığdır';
            triggerRerenderVisible();
        });

        btnZoomIn.addEventListener('click', () => {
            zoomFactor = Math.min(2.2, +(zoomFactor + 0.2).toFixed(2));
            triggerRerenderVisible();
        });

        btnZoomOut.addEventListener('click', () => {
            zoomFactor = Math.max(0.6, +(zoomFactor - 0.2).toFixed(2));
            triggerRerenderVisible();
        });
    } catch (err) {
        if (signal.aborted) return;
        // PDF.js açılamazsa iframe fallback
        mountIframeFallback();
    }
}

function initPreviewModal() {
    const modalEl = document.getElementById('previewModal');
    const titleTextEl = document.getElementById('previewModalTitleText');
    const detailLink = document.getElementById('previewModalDetailBtn');
    const downloadDirectLink = document.getElementById('previewModalDownloadBtn');
    const bodyEl = document.getElementById('previewModalContent');
    const adminFooter = document.getElementById('previewModalAdminFooter');
    const approveForm = document.getElementById('previewModalApproveForm');
    const rejectBtn = document.getElementById('previewModalRejectBtn');
    const adminEditBtn = document.getElementById('previewModalAdminEditBtn');

    if (!modalEl || !bodyEl) return;

    const bsModal = new bootstrap.Modal(modalEl);

    document.addEventListener('click', (e) => {
        const btn = e.target.closest('.btn-preview');
        if (!btn) return;

        e.preventDefault();
        const noteId = btn.dataset.noteId;
        if (!noteId) return;

        const title = btn.dataset.noteTitle || 'Belge Önizleme';
        const previewUrl = `/preview/${noteId}`;
        const downloadUrl = `/download/${noteId}`;
        const detailUrl = `/not/${noteId}`;

        if (titleTextEl) titleTextEl.textContent = title;
        if (downloadDirectLink) downloadDirectLink.href = downloadUrl;
        if (detailLink) detailLink.href = detailUrl;

        // Admin hızlı onay/düzenle/sil çubuğu
        if (adminFooter) {
            const isAdminMode = btn.dataset.adminMode === '1';
            const isApproved = btn.dataset.isApproved === '1';
            if (isAdminMode) {
                adminFooter.classList.remove('d-none');
                adminFooter.classList.add('d-flex');
                if (approveForm) {
                    approveForm.action = `/admin/notes/${noteId}/approve`;
                    approveForm.classList.toggle('d-none', isApproved);
                }
                if (rejectBtn) {
                    rejectBtn.onclick = () => {
                        const onHidden = () => {
                            modalEl.removeEventListener('hidden.bs.modal', onHidden);
                            if (typeof window.openAdminRejectModal === 'function') {
                                window.openAdminRejectModal(noteId, title);
                            }
                        };
                        modalEl.addEventListener('hidden.bs.modal', onHidden);
                        bsModal.hide();
                    };
                }
                if (adminEditBtn) {
                    const payloadStr = btn.dataset.notePayload || '';
                    adminEditBtn.classList.toggle('d-none', !payloadStr);
                    adminEditBtn.onclick = () => {
                        if (payloadStr) {
                            const parsed = JSON.parse(payloadStr);
                            const onHidden = () => {
                                modalEl.removeEventListener('hidden.bs.modal', onHidden);
                                openAdminEditModal(parsed);
                            };
                            modalEl.addEventListener('hidden.bs.modal', onHidden);
                            bsModal.hide();
                        }
                    };
                }
            } else {
                adminFooter.classList.add('d-none');
                adminFooter.classList.remove('d-flex');
            }
        }

        const openPreviewReader = async () => {
            let bundleFiles = null;
            const fileCount = Number(btn.dataset.fileCount || 1);
            if (fileCount > 1) {
                try {
                    const filesResp = await fetch(`/api/notes/${noteId}/files`, { credentials: 'same-origin' });
                    if (filesResp.ok) {
                        const filesJson = await filesResp.json();
                        if (filesJson.success && Array.isArray(filesJson.files) && filesJson.files.length > 1) {
                            bundleFiles = filesJson.files;
                        }
                    }
                } catch (err) {}
            }
            const initialUrl = bundleFiles ? bundleFiles[0].preview_url : previewUrl;
            renderPdfIntoContainer(bodyEl, initialUrl, bundleFiles);
        };

        if (downloadDirectLink) {
            const fileCount = Number(btn.dataset.fileCount || 1);
            downloadDirectLink.innerHTML = fileCount > 1
                ? '<i class="fa-solid fa-download"></i> ZIP İndir'
                : '<i class="fa-solid fa-download"></i> İndir';
        }

        bsModal.show();
        if (modalEl.classList.contains('show') && bodyEl.clientHeight > 100) {
            openPreviewReader();
        } else {
            const onShown = () => {
                modalEl.removeEventListener('shown.bs.modal', onShown);
                openPreviewReader();
            };
            modalEl.addEventListener('shown.bs.modal', onShown);
        }
    });

    modalEl.addEventListener('hidden.bs.modal', () => {
        if (activePdfAbortController) {
            activePdfAbortController.abort();
            activePdfAbortController = null;
        }
        bodyEl.innerHTML = '';
    });
}

/* ==========================================================================
   ADMIN NOT DÜZENLEME MODALI
   ========================================================================== */
let adminEditModalInstance = null;

function openAdminEditModal(payload) {
    const modalEl = document.getElementById('adminEditNoteModal');
    const formEl = document.getElementById('adminEditNoteForm');
    if (!modalEl || !formEl || !payload) return;

    if (!adminEditModalInstance) {
        adminEditModalInstance = new bootstrap.Modal(modalEl);
    }

    formEl.action = `/admin/notes/${payload.id}/edit`;
    if (
        Array.isArray(window.ADMIN_ACADEMIC_CATALOG) &&
        document.getElementById('editUniversity') &&
        document.getElementById('editFaculty')
    ) {
        initAcademicCascade({
            catalog: window.ADMIN_ACADEMIC_CATALOG,
            uniSelectId: 'editUniversity',
            facSelectId: 'editFaculty',
            deptSelectId: 'editDepartment',
            allowAllOption: false,
            initialUniversity: payload.university || 'Selçuk Üniversitesi',
            initialFaculty: payload.faculty || 'Teknoloji Fakültesi',
            initialDepartment: payload.department || 'Bilgisayar Mühendisliği',
        });
    } else {
        document.getElementById('editDepartment').value = payload.department || 'Bilgisayar Mühendisliği';
    }
    document.getElementById('editCourseCode').value = payload.course_code || '';
    document.getElementById('editCourseName').value = payload.course_name || '';
    document.getElementById('editClassLevel').value = String(payload.class_level || 1);
    document.getElementById('editExamType').value = payload.exam_type || 'Vize';
    document.getElementById('editTitle').value = payload.title || '';
    document.getElementById('editDescription').value = payload.description || '';
    document.getElementById('editApproveOnSave').value = '0';

    const saveApproveBtn = document.getElementById('btnEditSaveAndApprove');
    if (saveApproveBtn) {
        saveApproveBtn.classList.toggle('d-none', Boolean(payload.is_approved));
    }

    adminEditModalInstance.show();
}

function initAdminEditModal() {
    document.querySelectorAll('.btn-admin-edit').forEach(btn => {
        btn.addEventListener('click', () => {
            try {
                const payload = JSON.parse(btn.dataset.notePayload || '{}');
                openAdminEditModal(payload);
            } catch (e) {}
        });
    });

    const saveOnlyBtn = document.getElementById('btnEditSaveOnly');
    const saveApproveBtn = document.getElementById('btnEditSaveAndApprove');
    const approveFlag = document.getElementById('editApproveOnSave');

    if (saveOnlyBtn && approveFlag) {
        saveOnlyBtn.addEventListener('click', () => { approveFlag.value = '0'; });
    }
    if (saveApproveBtn && approveFlag) {
        saveApproveBtn.addEventListener('click', () => { approveFlag.value = '1'; });
    }
}

/* ==========================================================================
   ARANABİLİR DERS SEÇİCİ (UPLOAD & NOT İSTEĞİ FORMU İÇİN ORTAK)
   ========================================================================== */
function initSearchableCoursePicker(cfg) {
    const deptSelect = document.getElementById(cfg.deptSelectId);
    const searchInput = document.getElementById(cfg.searchInputId);
    const toggleBtn = document.getElementById(cfg.toggleBtnId);
    const dropdown = document.getElementById(cfg.dropdownId);
    const autoInfo = document.getElementById(cfg.autoInfoId);
    const displayCode = document.getElementById(cfg.displayCodeId);
    const displayName = document.getElementById(cfg.displayNameId);
    const hiddenCode = document.getElementById(cfg.hiddenCodeId);
    const hiddenName = document.getElementById(cfg.hiddenNameId);
    const classLevelSelect = document.getElementById(cfg.classLevelSelectId);
    const manualFields = document.getElementById(cfg.manualFieldsId);
    const manualCode = document.getElementById(cfg.manualCodeId);
    const manualName = document.getElementById(cfg.manualNameId);

    if (!deptSelect || !searchInput || !dropdown) return;

    let currentCourses = [];

    const clearCourseSelection = () => {
        if (hiddenCode) hiddenCode.value = '';
        if (hiddenName) hiddenName.value = '';
        if (autoInfo) autoInfo.style.display = 'none';
        if (manualFields) manualFields.style.display = 'none';
        if (manualName) manualName.required = false;
    };

    const selectOfficialCourse = (course) => {
        if (manualFields) manualFields.style.display = 'none';
        if (manualName) manualName.required = false;
        if (displayCode) displayCode.textContent = course.code;
        if (displayName) displayName.textContent = course.name;
        if (hiddenCode) hiddenCode.value = course.code;
        if (hiddenName) hiddenName.value = course.name;
        if (classLevelSelect && course.class_level) {
            classLevelSelect.value = String(course.class_level);
        }
        searchInput.value = `${course.name} (${course.code})`;
        if (autoInfo) autoInfo.style.display = 'block';
        dropdown.classList.remove('show');
    };

    const selectCustomCourse = () => {
        if (autoInfo) autoInfo.style.display = 'none';
        if (manualFields) manualFields.style.display = 'block';
        if (manualName) manualName.required = true;
        if (hiddenCode) hiddenCode.value = (manualCode?.value || '').trim().toUpperCase() || 'GENEL';
        if (hiddenName) hiddenName.value = (manualName?.value || '').trim();
        searchInput.value = '+ Özel Ders Girişi';
        dropdown.classList.remove('show');
        manualName?.focus();
    };

    if (manualCode) {
        manualCode.addEventListener('input', () => {
            if (hiddenCode) hiddenCode.value = manualCode.value.trim().toUpperCase() || 'GENEL';
        });
    }
    if (manualName) {
        manualName.addEventListener('input', () => {
            if (hiddenName) hiddenName.value = manualName.value.trim();
        });
    }

    const renderDropdown = (filterText = '') => {
        dropdown.innerHTML = '';
        const foldedFilter = trFoldJs(filterText);

        const filtered = currentCourses.filter(c => {
            if (!foldedFilter) return true;
            return trFoldJs(c.name).includes(foldedFilter) || trFoldJs(c.code).includes(foldedFilter);
        });

        const groups = { 1: [], 2: [], 3: [], 4: [], 5: [], 6: [] };
        filtered.forEach(c => {
            if (groups[c.class_level]) groups[c.class_level].push(c);
        });

        let addedCount = 0;
        for (let lvl = 1; lvl <= 6; lvl++) {
            if (groups[lvl].length === 0) continue;
            const hdr = document.createElement('div');
            hdr.className = 'course-picker-group-hdr';
            hdr.textContent = `${lvl}. Sınıf Dersleri (${groups[lvl].length})`;
            dropdown.appendChild(hdr);

            groups[lvl].forEach(c => {
                const item = document.createElement('button');
                item.type = 'button';
                item.className = 'course-picker-item';

                const nameSpan = document.createElement('span');
                nameSpan.textContent = c.name;

                const codeBadge = document.createElement('span');
                codeBadge.className = 'badge bg-light text-dark border font-monospace';
                codeBadge.textContent = c.code;

                item.appendChild(nameSpan);
                item.appendChild(codeBadge);
                item.addEventListener('click', () => selectOfficialCourse(c));
                dropdown.appendChild(item);
                addedCount++;
            });
        }

        if (addedCount === 0) {
            const emptyMsg = document.createElement('div');
            emptyMsg.className = 'p-3 small text-muted text-center';
            emptyMsg.textContent = 'Aramanızla eşleşen Bologna dersi bulunamadı.';
            dropdown.appendChild(emptyMsg);
        }

        const customItem = document.createElement('button');
        customItem.type = 'button';
        customItem.className = 'course-picker-item course-picker-item-custom';
        customItem.textContent = '+ Listede Olmayan Özel Bir Ders Gir...';
        customItem.addEventListener('click', selectCustomCourse);
        dropdown.appendChild(customItem);

        dropdown.classList.add('show');
    };

    const loadDepartmentCourses = async (deptName, preserveManual = false) => {
        currentCourses = [];
        if (!preserveManual) {
            clearCourseSelection();
            searchInput.value = '';
        }

        if (!deptName) {
            searchInput.disabled = true;
            if (toggleBtn) toggleBtn.disabled = true;
            dropdown.classList.remove('show');
            return;
        }

        const uniVal = cfg.uniSelectId ? (document.getElementById(cfg.uniSelectId)?.value || '') : '';
        const facVal = cfg.facSelectId ? (document.getElementById(cfg.facSelectId)?.value || '') : '';

        try {
            const params = new URLSearchParams({ department: deptName });
            if (uniVal) params.set('university', uniVal);
            if (facVal) params.set('faculty', facVal);
            const resp = await fetch(`/api/courses?${params.toString()}`, { credentials: 'same-origin' });
            if (resp.ok) {
                const json = await resp.json();
                if (json.success && Array.isArray(json.courses)) {
                    currentCourses = [...json.courses].sort((a, b) => (a.semester || 1) - (b.semester || 1) || a.code.localeCompare(b.code));
                }
            }
        } catch (e) {}

        if (currentCourses.length === 0) {
            for (const data of Object.values(cfg.facultyCourses || {})) {
                if (data.department_name === deptName && Array.isArray(data.courses)) {
                    if ((!uniVal || uniVal === 'Selçuk Üniversitesi') && (!facVal || facVal === 'Teknoloji Fakültesi')) {
                        currentCourses = [...data.courses].sort((a, b) => a.semester - b.semester || a.code.localeCompare(b.code));
                    }
                    break;
                }
            }
        }

        searchInput.disabled = false;
        if (toggleBtn) toggleBtn.disabled = false;

        if (currentCourses.length === 0) {
            searchInput.placeholder = 'Bu bölüm için ders adını aşağıya manuel giriniz...';
            if (!preserveManual) {
                if (autoInfo) autoInfo.style.display = 'none';
                if (manualFields) manualFields.style.display = 'block';
                if (manualName) manualName.required = true;
                if (hiddenCode && !hiddenCode.value) {
                    hiddenCode.value = (manualCode?.value || '').trim().toUpperCase() || 'GENEL';
                }
                if (hiddenName && manualName?.value) {
                    hiddenName.value = manualName.value.trim();
                }
                searchInput.value = '+ Özel Ders Girişi';
            }
        } else {
            searchInput.placeholder = `${currentCourses.length} ders içinde ara (kod veya ad)...`;
        }
    };

    deptSelect.addEventListener('change', () => {
        loadDepartmentCourses(deptSelect.value);
    });

    document.addEventListener('suk:reload-courses', () => {
        if (deptSelect.value) {
            loadDepartmentCourses(deptSelect.value, true);
        }
    });

    searchInput.addEventListener('focus', () => {
        if (!searchInput.disabled) renderDropdown('');
    });

    searchInput.addEventListener('input', () => {
        if (hiddenCode) hiddenCode.value = '';
        if (hiddenName) hiddenName.value = '';
        if (autoInfo) autoInfo.style.display = 'none';
        renderDropdown(searchInput.value);
    });

    toggleBtn?.addEventListener('click', () => {
        if (dropdown.classList.contains('show')) {
            dropdown.classList.remove('show');
        } else {
            renderDropdown('');
            searchInput.focus();
        }
    });

    document.addEventListener('click', (e) => {
        if (!dropdown.contains(e.target) && e.target !== searchInput && !toggleBtn?.contains(e.target)) {
            dropdown.classList.remove('show');
        }
    });

    // İstek üzerinden yönlendirme veya kullanıcı profili ile bölüm ön-seçiliyse dersleri yükle
    if (cfg.initialCourse && cfg.initialCourse.department) {
        deptSelect.value = cfg.initialCourse.department;
        (async () => {
            await loadDepartmentCourses(cfg.initialCourse.department, true);
            const initCode = (cfg.initialCourse.code || '').trim().toUpperCase();
            const initNameFold = trFoldJs(cfg.initialCourse.name || '');
            const found = currentCourses.find(c =>
                (initCode && initCode !== 'GENEL' && c.code.toUpperCase() === initCode) ||
                (initNameFold && trFoldJs(c.name) === initNameFold)
            );
            if (found) {
                selectOfficialCourse(found);
            } else if (cfg.initialCourse.name) {
                if (manualCode) manualCode.value = (initCode && initCode !== 'GENEL') ? initCode : '';
                if (manualName) manualName.value = cfg.initialCourse.name || '';
                selectCustomCourse();
            }
        })();
    } else if (deptSelect.value) {
        loadDepartmentCourses(deptSelect.value);
    }
}

/* ==========================================================================
   ÜNİVERSİTE -> FAKÜLTE -> BÖLÜM ZİNCİRLİ SEÇİCİ
   ========================================================================== */
function initAcademicCascade(cfg) {
    const uniSelect = document.getElementById(cfg.uniSelectId);
    const facSelect = document.getElementById(cfg.facSelectId);
    const deptSelect = document.getElementById(cfg.deptSelectId);
    const catalog = Array.isArray(cfg.catalog) ? cfg.catalog : [];
    if (!uniSelect || !facSelect || !deptSelect) return;

    const allowAll = Boolean(cfg.allowAllOption);
    const allowAllUni = cfg.allowAllUni !== undefined ? Boolean(cfg.allowAllUni) : allowAll;
    const allowAllFac = cfg.allowAllFac !== undefined ? Boolean(cfg.allowAllFac) : allowAll;
    const allowAllDept = cfg.allowAllDept !== undefined ? Boolean(cfg.allowAllDept) : allowAll;

    const addOption = (sel, value, label, selected = false, disabled = false) => {
        const opt = document.createElement('option');
        opt.value = value;
        opt.textContent = label;
        opt.selected = selected;
        opt.disabled = disabled;
        sel.appendChild(opt);
    };

    const uniqueSorted = (arr) => Array.from(new Set(arr.filter(Boolean)))
        .sort((a, b) => trFoldJs(a).localeCompare(trFoldJs(b)));

    const populateDepartments = (uniName, facName, targetDept = '') => {
        deptSelect.innerHTML = '';
        if (allowAllDept) {
            addOption(deptSelect, '', cfg.allDeptLabel || 'Tüm Bölümler', !targetDept);
        } else {
            addOption(deptSelect, '', 'Bölüm Seçiniz', !targetDept, true);
        }

        let deptNames = [];
        const matchedUni = catalog.find(u => u.name === uniName);
        if (matchedUni) {
            if (facName) {
                const matchedFac = (matchedUni.faculties || []).find(f => f.name === facName);
                if (matchedFac) {
                    deptNames = (matchedFac.departments || []).map(d => d.name);
                }
            } else if (allowAll) {
                (matchedUni.faculties || []).forEach(f => {
                    (f.departments || []).forEach(d => deptNames.push(d.name));
                });
            }
        } else if (allowAll) {
            catalog.forEach(u => {
                (u.faculties || []).forEach(f => {
                    if (!facName || f.name === facName) {
                        (f.departments || []).forEach(d => deptNames.push(d.name));
                    }
                });
            });
        }

        const finalDepts = uniqueSorted(deptNames);
        finalDepts.forEach(name => {
            addOption(deptSelect, name, name, name === targetDept);
        });

        if (targetDept && !finalDepts.includes(targetDept)) {
            addOption(deptSelect, targetDept, targetDept, true);
        }
    };

    const populateFaculties = (uniName, targetFac = '', targetDept = '') => {
        facSelect.innerHTML = '';
        if (allowAllFac) {
            addOption(facSelect, '', cfg.allFacLabel || 'Tüm Fakülteler', !targetFac);
        } else {
            addOption(facSelect, '', 'Fakülte Seçiniz', !targetFac, true);
        }

        let facNames = [];
        const matchedUni = catalog.find(u => u.name === uniName);
        if (matchedUni) {
            facNames = (matchedUni.faculties || []).map(f => f.name);
        } else if (allowAllFac) {
            catalog.forEach(u => {
                (u.faculties || []).forEach(f => facNames.push(f.name));
            });
        }

        const finalFacs = uniqueSorted(facNames);
        finalFacs.forEach(name => {
            addOption(facSelect, name, name, name === targetFac);
        });

        if (targetFac && !finalFacs.includes(targetFac)) {
            addOption(facSelect, targetFac, targetFac, true);
        }

        populateDepartments(uniName, facSelect.value, targetDept);
    };

    const populateUniversities = (targetUni = '', targetFac = '', targetDept = '') => {
        uniSelect.innerHTML = '';
        if (allowAllUni) {
            addOption(uniSelect, '', cfg.allUniLabel || 'Tüm Üniversiteler', !targetUni);
        } else {
            addOption(uniSelect, '', 'Üniversite Seçiniz', !targetUni, true);
        }

        const uniNames = uniqueSorted(catalog.map(u => u.name));
        uniNames.forEach(name => {
            addOption(uniSelect, name, name, name === targetUni);
        });

        if (targetUni && !uniNames.includes(targetUni)) {
            addOption(uniSelect, targetUni, targetUni, true);
        }

        populateFaculties(uniSelect.value, targetFac, targetDept);
    };

    uniSelect.onchange = () => {
        populateFaculties(uniSelect.value, '', '');
        deptSelect.dispatchEvent(new Event('change'));
    };

    facSelect.onchange = () => {
        populateDepartments(uniSelect.value, facSelect.value, '');
        deptSelect.dispatchEvent(new Event('change'));
    };

    populateUniversities(
        cfg.initialUniversity || '',
        cfg.initialFaculty || '',
        cfg.initialDepartment || ''
    );
    uniSelect._cascadeReset = () => populateUniversities('', '', '');
}

/* ==========================================================================
   SÜRÜKLE-BIRAK ÇOKLU PDF YÜKLEME (YALNIZCA PDF, EN FAZLA 20 ADET)
   ========================================================================== */
function initUploadDropzone() {
    const dropzone = document.getElementById('uploadDropzone');
    const fileInput = document.getElementById('noteFileInput');
    const multiPdfPreview = document.getElementById('multiPdfPreview');
    const multiPdfSummary = document.getElementById('multiPdfSummary');
    const pdfFileList = document.getElementById('pdfFileList');
    const btnAddMorePdfs = document.getElementById('btnAddMorePdfs');
    const btnClearPdfs = document.getElementById('btnClearPdfs');
    const uploadForm = document.getElementById('noteUploadForm');

    if (!dropzone || !fileInput) return;

    const MAX_PDF_FILES = 20;
    const MAX_SINGLE_BYTES = 25 * 1024 * 1024;
    const MAX_TOTAL_BYTES = 25 * 1024 * 1024;

    let selectedFiles = [];

    const getExt = (name) => (name.split('.').pop() || '').toLowerCase();

    const syncInputFiles = () => {
        const dt = new DataTransfer();
        selectedFiles.forEach(f => dt.items.add(f));
        fileInput.files = dt.files;
    };

    const resetSelection = () => {
        selectedFiles = [];
        fileInput.value = '';
        if (multiPdfPreview) multiPdfPreview.style.display = 'none';
        if (pdfFileList) pdfFileList.innerHTML = '';
        dropzone.querySelector('.dropzone-prompt')?.classList.remove('d-none');
    };

    const renderSelectionUI = () => {
        syncInputFiles();
        const promptEl = dropzone.querySelector('.dropzone-prompt');

        if (selectedFiles.length === 0) {
            resetSelection();
            return;
        }

        promptEl?.classList.add('d-none');
        if (multiPdfPreview) multiPdfPreview.style.display = 'block';

        const totalMb = (selectedFiles.reduce((acc, f) => acc + f.size, 0) / (1024 * 1024)).toFixed(2);
        if (multiPdfSummary) {
            multiPdfSummary.textContent = `${selectedFiles.length} PDF seçildi (${totalMb} MB)`;
        }

        if (pdfFileList) {
            pdfFileList.innerHTML = '';
            selectedFiles.forEach((file, idx) => {
                const row = document.createElement('div');
                row.className = 'pdf-file-row';

                const infoWrap = document.createElement('div');
                infoWrap.className = 'd-flex align-items-center gap-2 min-w-0';

                const idxBadge = document.createElement('span');
                idxBadge.className = 'badge bg-light text-dark border font-monospace flex-shrink-0';
                idxBadge.textContent = `#${idx + 1}`;

                const pdfIcon = document.createElement('i');
                pdfIcon.className = 'fa-solid fa-file-pdf text-danger fs-5 flex-shrink-0';

                const nameSpan = document.createElement('span');
                nameSpan.className = 'fw-semibold text-dark small text-truncate';
                nameSpan.title = file.name;
                nameSpan.textContent = file.name;

                const sizeSpan = document.createElement('span');
                sizeSpan.className = 'text-muted small flex-shrink-0';
                sizeSpan.textContent = `(${(file.size / (1024 * 1024)).toFixed(2)} MB)`;

                infoWrap.appendChild(idxBadge);
                infoWrap.appendChild(pdfIcon);
                infoWrap.appendChild(nameSpan);
                infoWrap.appendChild(sizeSpan);

                const btnGroup = document.createElement('div');
                btnGroup.className = 'd-flex gap-1 flex-shrink-0';

                const btnUp = document.createElement('button');
                btnUp.type = 'button';
                btnUp.className = 'btn btn-sm btn-outline-secondary py-0 px-2';
                btnUp.title = 'Yukarı Taşı';
                btnUp.disabled = idx === 0;
                btnUp.innerHTML = '<i class="fa-solid fa-arrow-up" style="font-size: 0.72rem;"></i>';
                btnUp.addEventListener('click', (ev) => {
                    ev.stopPropagation();
                    if (idx > 0) {
                        [selectedFiles[idx - 1], selectedFiles[idx]] = [selectedFiles[idx], selectedFiles[idx - 1]];
                        renderSelectionUI();
                    }
                });

                const btnDown = document.createElement('button');
                btnDown.type = 'button';
                btnDown.className = 'btn btn-sm btn-outline-secondary py-0 px-2';
                btnDown.title = 'Aşağı Taşı';
                btnDown.disabled = idx === selectedFiles.length - 1;
                btnDown.innerHTML = '<i class="fa-solid fa-arrow-down" style="font-size: 0.72rem;"></i>';
                btnDown.addEventListener('click', (ev) => {
                    ev.stopPropagation();
                    if (idx < selectedFiles.length - 1) {
                        [selectedFiles[idx + 1], selectedFiles[idx]] = [selectedFiles[idx], selectedFiles[idx + 1]];
                        renderSelectionUI();
                    }
                });

                const btnDel = document.createElement('button');
                btnDel.type = 'button';
                btnDel.className = 'btn btn-sm btn-outline-danger py-0 px-2';
                btnDel.title = 'Kaldır';
                btnDel.innerHTML = '<i class="fa-solid fa-xmark" style="font-size: 0.75rem;"></i>';
                btnDel.addEventListener('click', (ev) => {
                    ev.stopPropagation();
                    selectedFiles.splice(idx, 1);
                    renderSelectionUI();
                });

                btnGroup.appendChild(btnUp);
                btnGroup.appendChild(btnDown);
                btnGroup.appendChild(btnDel);

                row.appendChild(infoWrap);
                row.appendChild(btnGroup);
                pdfFileList.appendChild(row);
            });
        }
    };

    const handleIncomingFiles = (fileList, appendMode = false) => {
        const incoming = Array.from(fileList || []);
        if (incoming.length === 0) return;

        for (const f of incoming) {
            if (getExt(f.name) !== 'pdf') {
                showToast('Sadece PDF (.pdf) dosyası yüklenebilir.', 'error');
                return;
            }
            if (f.size > MAX_SINGLE_BYTES) {
                showToast(`"${f.name}" dosya boyutu 25 MB sınırını aşıyor.`, 'error');
                return;
            }
        }

        const nextList = appendMode ? [...selectedFiles, ...incoming] : [...incoming];

        if (nextList.length > MAX_PDF_FILES) {
            showToast(`Tek seferde en fazla ${MAX_PDF_FILES} adet PDF yükleyebilirsiniz.`, 'error');
            return;
        }

        const totalSize = nextList.reduce((acc, f) => acc + f.size, 0);
        if (totalSize > MAX_TOTAL_BYTES) {
            showToast('Toplam dosya boyutu 25 MB sınırını aşıyor.', 'error');
            return;
        }

        selectedFiles = nextList;
        renderSelectionUI();
    };

    dropzone.addEventListener('click', (e) => {
        if (
            e.target === btnClearPdfs || btnClearPdfs?.contains(e.target) ||
            e.target === btnAddMorePdfs || btnAddMorePdfs?.contains(e.target) ||
            pdfFileList?.contains(e.target)
        ) {
            return;
        }
        fileInput.dataset.appendMode = selectedFiles.length > 0 ? '1' : '0';
        fileInput.click();
    });

    btnAddMorePdfs?.addEventListener('click', (e) => {
        e.stopPropagation();
        fileInput.dataset.appendMode = '1';
        fileInput.click();
    });

    btnClearPdfs?.addEventListener('click', (e) => {
        e.stopPropagation();
        resetSelection();
    });

    ['dragenter', 'dragover'].forEach(eventName => {
        dropzone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropzone.classList.add('dragover');
        });
    });

    ['dragleave', 'drop'].forEach(eventName => {
        dropzone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropzone.classList.remove('dragover');
        });
    });

    dropzone.addEventListener('drop', (e) => {
        const files = e.dataTransfer?.files;
        if (files && files.length > 0) {
            handleIncomingFiles(files, selectedFiles.length > 0);
        }
    });

    fileInput.addEventListener('change', () => {
        if (fileInput.files && fileInput.files.length > 0) {
            const append = fileInput.dataset.appendMode === '1';
            handleIncomingFiles(fileInput.files, append);
        }
    });

    if (uploadForm) {
        uploadForm.addEventListener('submit', async (e) => {
            e.preventDefault();

            if (!selectedFiles.length) {
                showToast('Lütfen yüklenecek en az bir PDF dosyası seçiniz.', 'error');
                return;
            }

            const hiddenCourseName = document.getElementById('course_name');
            if (!hiddenCourseName || !hiddenCourseName.value.trim()) {
                showToast('Lütfen listeden bir ders seçiniz veya özel ders adını yazınız.', 'error');
                return;
            }

            const submitBtn = document.getElementById('btnSubmitUpload');
            const originalBtnHtml = submitBtn ? submitBtn.innerHTML : '';
            if (submitBtn) {
                submitBtn.disabled = true;
                submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Yükleniyor...';
            }

            syncInputFiles();
            const formData = new FormData(uploadForm);

            try {
                const response = await fetch('/api/upload', {
                    method: 'POST',
                    headers: {
                        'X-Requested-With': 'XMLHttpRequest',
                        'X-CSRF-Token': getCsrfToken()
                    },
                    body: formData
                });

                const result = await response.json();

                if (response.ok && result.success) {
                    try {
                        sessionStorage.setItem('suk_pending_toast', JSON.stringify({
                            message: result.message,
                            type: 'success',
                            duration: 6000
                        }));
                        window.location.href = '/';
                    } catch (err) {
                        showToast(result.message, 'success', 6000);
                        setTimeout(() => {
                            window.location.href = '/';
                        }, 1000);
                    }
                } else {
                    showToast(result.message || 'Yükleme sırasında bir hata oluştu.', 'error');
                    if (submitBtn) {
                        submitBtn.disabled = false;
                        submitBtn.innerHTML = originalBtnHtml;
                    }
                }
            } catch (err) {
                console.error('Upload error:', err);
                showToast('Yükleme sırasında sunucu veya ağ hatası oluştu.', 'error');
                if (submitBtn) {
                    submitBtn.disabled = false;
                    submitBtn.innerHTML = originalBtnHtml;
                }
            }
        });
    }
}

/* ==========================================================================
   SAYFA YENİLEMESİZ (AJAX) CANLI FİLTRELEME MOTORU
   ========================================================================== */
function initAjaxFilter(cfg) {
    const form = document.getElementById(cfg.formId);
    if (!form) return;

    const swapIds = Array.isArray(cfg.swapIds) ? cfg.swapIds : [];
    let abortCtrl = null;
    let debounceTimer = null;

    const buildFormUrl = () => {
        const actionUrl = new URL(form.getAttribute('action') || window.location.pathname, window.location.origin);
        const params = new URLSearchParams();
        const fd = new FormData(form);
        for (const [key, val] of fd.entries()) {
            const strVal = String(val || '').trim();
            if (strVal !== '') {
                params.set(key, strVal);
            }
        }
        const qs = params.toString();
        return actionUrl.pathname + (qs ? `?${qs}` : '');
    };

    const setLoadingState = (active) => {
        swapIds.forEach(id => {
            const el = document.getElementById(id);
            if (el) el.classList.toggle('is-filtering', active);
        });
    };

    const fetchAndSwap = async (targetUrl, options = {}) => {
        if (abortCtrl) abortCtrl.abort();
        abortCtrl = new AbortController();
        const signal = abortCtrl.signal;

        let activeTabTarget = null;
        if (cfg.preserveTabContainerId) {
            const activeBtn = document.querySelector(`#${cfg.preserveTabContainerId} .nav-link.active`);
            activeTabTarget = activeBtn ? activeBtn.getAttribute('data-bs-target') : null;
        }

        setLoadingState(true);

        try {
            const resp = await fetch(targetUrl, {
                signal,
                credentials: 'same-origin',
                headers: { 'X-Requested-With': 'XMLHttpRequest' },
            });
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
            const html = await resp.text();
            if (signal.aborted) return;

            const doc = new DOMParser().parseFromString(html, 'text/html');
            swapIds.forEach(id => {
                const currentEl = document.getElementById(id);
                const nextEl = doc.getElementById(id);
                if (currentEl && nextEl) {
                    currentEl.innerHTML = nextEl.innerHTML;
                }
            });

            window.history.replaceState({}, '', targetUrl);

            if (activeTabTarget && typeof bootstrap !== 'undefined') {
                const tabTrigger = document.querySelector(`#${cfg.preserveTabContainerId} button[data-bs-target="${activeTabTarget}"]`);
                if (tabTrigger) {
                    bootstrap.Tab.getOrCreateInstance(tabTrigger).show();
                }
            }

            if (options.scrollToTop && cfg.scrollTargetId) {
                document.getElementById(cfg.scrollTargetId)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
        } catch (err) {
            if (err.name !== 'AbortError') {
                window.location.href = targetUrl;
            }
        } finally {
            if (!signal.aborted) {
                setLoadingState(false);
            }
        }
    };

    const scheduleFetch = (delayMs = 20) => {
        if (debounceTimer) clearTimeout(debounceTimer);
        debounceTimer = setTimeout(() => {
            fetchAndSwap(buildFormUrl());
        }, delayMs);
    };

    form.addEventListener('submit', (e) => {
        e.preventDefault();
        if (debounceTimer) clearTimeout(debounceTimer);
        fetchAndSwap(buildFormUrl());
    });

    form.querySelectorAll('select').forEach(select => {
        select.addEventListener('change', () => scheduleFetch(20));
    });

    const searchInput = form.querySelector('input[name="q"]');
    if (searchInput) {
        searchInput.addEventListener('input', () => scheduleFetch(300));
    }

    document.addEventListener('click', (e) => {
        const resetLink = e.target.closest('[data-ajax-reset="1"]');
        if (resetLink) {
            e.preventDefault();
            if (debounceTimer) clearTimeout(debounceTimer);
            const uniSel = form.querySelector('select[name="university"]');
            if (uniSel && typeof uniSel._cascadeReset === 'function') {
                uniSel._cascadeReset();
            }
            form.querySelectorAll('select').forEach(sel => {
                if (sel.name === 'university' || sel.name === 'faculty' || sel.name === 'department') return;
                if (sel.name === 'sort') {
                    sel.value = sel.dataset.defaultValue || (sel.querySelector('option[value="newest"]') ? 'newest' : (sel.options[0]?.value || ''));
                } else if (sel.name === 'status') {
                    sel.value = 'open';
                } else {
                    sel.value = '';
                }
            });
            const qInput = form.querySelector('input[name="q"]');
            if (qInput) qInput.value = '';
            const courseCodeHidden = form.querySelector('input[name="course_code"]');
            if (courseCodeHidden) courseCodeHidden.remove();

            fetchAndSwap(resetLink.getAttribute('href') || buildFormUrl());
            return;
        }

        const navLink = e.target.closest('[data-ajax-nav="1"]');
        if (navLink) {
            const href = navLink.getAttribute('href');
            if (!href || href === '#') return;
            e.preventDefault();
            if (debounceTimer) clearTimeout(debounceTimer);
            const newView = navLink.dataset.ajaxView;
            if (newView) {
                const viewHidden = form.querySelector('input[name="view"]');
                if (viewHidden) viewHidden.value = newView;
            }
            fetchAndSwap(href, { scrollToTop: navLink.dataset.ajaxPage === '1' });
        }
    });
}

function initFilterLiveSync() {
    initAjaxFilter({
        formId: 'filterForm',
        swapIds: ['indexActiveFilters', 'indexNotesResults'],
        scrollTargetId: 'exploreNotes',
    });
}

/* ==========================================================================
   FORM ÇİFT GÖNDERİM ENGELİ & İSTEK FORMU DOĞRULAMA
   ========================================================================== */
function initFormSubmitGuards() {
    const bindGuard = (formId, loadingHtml, validator) => {
        const form = document.getElementById(formId);
        if (!form) return;
        form.addEventListener('submit', (e) => {
            if (typeof validator === 'function' && !validator()) {
                e.preventDefault();
                return;
            }
            const btn = form.querySelector('button[type="submit"]');
            if (btn?.disabled) {
                e.preventDefault();
                return;
            }
            if (btn) {
                if (!btn.dataset.originalHtml) {
                    btn.dataset.originalHtml = btn.innerHTML;
                }
                btn.disabled = true;
                btn.innerHTML = loadingHtml;
            }
        });
    };

    bindGuard('commentForm', '<span class="spinner-border spinner-border-sm me-1"></span>Gönderiliyor...');
    bindGuard('createRequestForm', '<span class="spinner-border spinner-border-sm me-1"></span>Yayınlanıyor...', () => {
        const hiddenCourseName = document.getElementById('req_course_name');
        if (!hiddenCourseName || !hiddenCourseName.value.trim()) {
            showToast('Lütfen listeden bir ders seçiniz veya özel ders adını yazınız.', 'error');
            return false;
        }
        return true;
    });

    window.addEventListener('pageshow', (ev) => {
        if (!ev.persisted) return;
        document.querySelectorAll('button[type="submit"][data-original-html]').forEach(btn => {
            btn.disabled = false;
            btn.innerHTML = btn.dataset.originalHtml;
        });
    });
}

/* ==========================================================================
   ADMIN PANELİ HASH İLE SEKME AÇMA (#tab-comments, #tab-requests vb.)
   ========================================================================== */
function initAdminHashTab() {
    if (!window.location.hash || typeof bootstrap === 'undefined') return;
    const trigger = document.querySelector(`#adminTabs button[data-bs-target="${window.location.hash}"]`);
    if (trigger) {
        bootstrap.Tab.getOrCreateInstance(trigger).show();
    }
}

/* ==========================================================================
   FAVORİ / KAYDET BUTONLARI
   ========================================================================== */
function initBookmarkButtons() {
    document.addEventListener('click', async (e) => {
        const btn = e.target.closest('.btn-bookmark');
        if (!btn || btn.disabled) return;
        e.preventDefault();
        const noteId = btn.dataset.noteId;
        if (!noteId) return;
        btn.disabled = true;
        try {
            const resp = await fetch(`/api/bookmarks/${noteId}`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Requested-With': 'XMLHttpRequest',
                    'X-CSRF-Token': getCsrfToken()
                }
            });
            const data = await resp.json();
            if (resp.status === 401 && data.redirect_url) {
                showToast(data.message || 'Bu işlem için giriş yapmalısınız.', 'error');
                setTimeout(() => { window.location.href = data.redirect_url; }, 900);
                return;
            }
            if (resp.ok && data.success) {
                const isBookmarked = Boolean(data.bookmarked);
                document.querySelectorAll(`.btn-bookmark[data-note-id="${noteId}"]`).forEach(targetBtn => {
                    const icon = targetBtn.querySelector('i');
                    const countEl = targetBtn.querySelector('.bookmark-count');
                    if (countEl && typeof data.bookmark_count === 'number') {
                        countEl.textContent = String(data.bookmark_count);
                    }

                    const isCompact = targetBtn.dataset.compactBookmark === '1'
                        || targetBtn.classList.contains('btn-bookmark-compact');

                    if (isCompact) {
                        targetBtn.classList.toggle('bookmarked', isBookmarked);
                        targetBtn.title = isBookmarked ? 'Kaydedilenlerden Çıkar' : 'Notu Kaydet';
                        if (icon) {
                            icon.className = isBookmarked ? 'fa-solid fa-bookmark' : 'fa-regular fa-bookmark';
                        }
                        return;
                    }

                    const label = targetBtn.querySelector('.bookmark-label');
                    if (isBookmarked) {
                        targetBtn.classList.remove('btn-outline-action');
                        targetBtn.classList.add('btn-warning', 'text-dark', 'fw-semibold');
                        if (icon) icon.className = 'fa-solid fa-bookmark me-1';
                        if (label) label.textContent = 'Kaydedildi (Favori)';
                    } else if (targetBtn.dataset.removeCard === '1') {
                        const cardCol = targetBtn.closest('.saved-note-col');
                        if (cardCol) cardCol.remove();
                        const remaining = document.querySelectorAll('#savedNotesGrid .saved-note-col').length;
                        const countBadge = document.getElementById('savedNotesCountBadge');
                        if (countBadge) {
                            const prevTotal = Number(countBadge.dataset.totalSaved);
                            const nextTotal = Number.isFinite(prevTotal) ? Math.max(0, prevTotal - 1) : remaining;
                            countBadge.dataset.totalSaved = String(nextTotal);
                            countBadge.textContent = `${nextTotal} Kayıtlı Not`;
                        }
                        if (remaining === 0) {
                            const grid = document.getElementById('savedNotesGrid');
                            const emptyState = document.getElementById('savedNotesEmptyState');
                            if (grid) grid.classList.add('d-none');
                            if (emptyState) emptyState.classList.remove('d-none');
                        }
                    } else {
                        targetBtn.classList.remove('btn-warning', 'text-dark', 'fw-semibold');
                        targetBtn.classList.add('btn-outline-action');
                        if (icon) icon.className = 'fa-regular fa-bookmark me-1';
                        if (label) label.textContent = 'Notu Kaydet (Favorile)';
                    }
                });
                showToast(data.message, 'success');
            } else {
                showToast(data.message || 'İşlem başarısız.', 'error');
            }
        } catch (err) {
            showToast('Bağlantı hatası oluştu.', 'error');
        } finally {
            btn.disabled = false;
        }
    });
}

/* ==========================================================================
   ADMIN ALT MODERATÖR YETKİ MODALI
   ========================================================================== */
function initAdminUserRoleModal() {
    const modalEl = document.getElementById('adminUserRoleModal');
    const formEl = document.getElementById('adminUserRoleForm');
    const roleSelect = document.getElementById('roleSelect');
    const scopeBox = document.getElementById('modScopeFields');
    const userLabel = document.getElementById('roleModalUserLabel');
    if (!modalEl || !formEl || !roleSelect) return;

    const bsModal = new bootstrap.Modal(modalEl);

    const toggleScope = () => {
        if (!scopeBox) return;
        scopeBox.style.display = roleSelect.value === 'moderator' ? 'block' : 'none';
    };
    roleSelect.addEventListener('change', toggleScope);

    document.querySelectorAll('.btn-admin-role').forEach(btn => {
        btn.addEventListener('click', () => {
            try {
                const payload = JSON.parse(btn.dataset.userPayload || '{}');
                formEl.action = `/admin/users/${payload.id}/role`;
                if (userLabel) userLabel.textContent = `${payload.full_name} (@${payload.username})`;
                roleSelect.value = payload.role || 'student';
                toggleScope();

                if (Array.isArray(window.ADMIN_ACADEMIC_CATALOG) && typeof initAcademicCascade === 'function') {
                    initAcademicCascade({
                        catalog: window.ADMIN_ACADEMIC_CATALOG,
                        uniSelectId: 'modUniversity',
                        facSelectId: 'modFaculty',
                        deptSelectId: 'modDepartment',
                        allowAllOption: false,
                        allowAllUni: false,
                        allowAllFac: false,
                        allowAllDept: true,
                        allDeptLabel: 'Tüm Bölümler (Fakülte Geneli)',
                        initialUniversity: payload.mod_university || 'Selçuk Üniversitesi',
                        initialFaculty: payload.mod_faculty || 'Teknoloji Fakültesi',
                        initialDepartment: payload.mod_department || '',
                    });
                }
                bsModal.show();
            } catch (e) {}
        });
    });
}

/* ==========================================================================
   ÖĞRENCİ DERS ÖNERME MODALI
   ========================================================================== */
function initCourseSuggestionForm() {
    const form = document.getElementById('suggestCourseForm');
    const modalEl = document.getElementById('suggestCourseModal');
    if (!form) return;

    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const uniVal = document.getElementById('uploadUniversitySelect')?.value || 'Selçuk Üniversitesi';
        const facVal = document.getElementById('uploadFacultySelect')?.value || 'Teknoloji Fakültesi';
        const deptVal = document.getElementById('departmentSelect')?.value || '';
        const codeVal = document.getElementById('suggestCourseCode')?.value.trim() || '';
        const nameVal = document.getElementById('suggestCourseName')?.value.trim() || '';
        const classVal = document.getElementById('suggestCourseClass')?.value || '1';

        if (!deptVal) {
            showToast('Lütfen önce yukarıdan üniversite, fakülte ve bölümü seçiniz.', 'error');
            return;
        }
        if (!nameVal) {
            showToast('Lütfen ders adını yazınız.', 'error');
            return;
        }

        const btn = document.getElementById('btnSubmitCourseSuggestion');
        if (btn) btn.disabled = true;

        try {
            const resp = await fetch('/api/courses/suggest', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Requested-With': 'XMLHttpRequest',
                    'X-CSRF-Token': getCsrfToken()
                },
                body: JSON.stringify({
                    university: uniVal,
                    faculty: facVal,
                    department: deptVal,
                    code: codeVal,
                    name: nameVal,
                    class_level: classVal,
                })
            });
            const data = await resp.json();
            if (resp.ok && data.success) {
                showToast(data.message, 'success', 6000);
                form.reset();
                if (modalEl) bootstrap.Modal.getInstance(modalEl)?.hide();
                if (data.approved) {
                    document.dispatchEvent(new CustomEvent('suk:reload-courses'));
                }
            } else {
                showToast(data.message || 'Ders önerisi gönderilemedi.', 'error');
            }
        } catch (err) {
            showToast('Bağlantı hatası oluştu.', 'error');
        } finally {
            if (btn) btn.disabled = false;
        }
    });
}

/* ==========================================================================
   YÖNETİCİ / MODERATÖR NOT REDDETME GEREKÇE MODALI
   ========================================================================== */
function initAdminRejectModal() {
    const modalEl = document.getElementById('adminRejectNoteModal');
    const formEl = document.getElementById('adminRejectNoteForm');
    const titleEl = document.getElementById('adminRejectNoteTitle');
    const presetEl = document.getElementById('adminRejectPreset');
    const detailsEl = document.getElementById('adminRejectDetails');
    const hiddenReasonEl = document.getElementById('adminRejectReasonHidden');
    if (!modalEl || !formEl) return;

    const bsModal = new bootstrap.Modal(modalEl);

    window.openAdminRejectModal = (noteId, noteTitle) => {
        if (!noteId) return;
        formEl.action = `/admin/notes/${noteId}/reject`;
        if (titleEl) titleEl.textContent = noteTitle || `Not #${noteId}`;
        if (presetEl) presetEl.selectedIndex = 0;
        if (detailsEl) detailsEl.value = '';
        if (hiddenReasonEl) hiddenReasonEl.value = '';
        bsModal.show();
    };

    document.addEventListener('click', (e) => {
        const btn = e.target.closest('.btn-admin-reject');
        if (!btn) return;
        e.preventDefault();
        window.openAdminRejectModal(btn.dataset.noteId, btn.dataset.noteTitle);
    });

    formEl.addEventListener('submit', () => {
        const preset = presetEl ? presetEl.value.trim() : '';
        const details = detailsEl ? detailsEl.value.trim() : '';
        if (hiddenReasonEl) {
            hiddenReasonEl.value = details ? `${preset} — ${details}` : preset;
        }
    });
}

/* ==========================================================================
   SÜPER YÖNETİCİ ŞİFRE SIFIRLAMA MODALI
   ========================================================================== */
function initAdminResetPasswordModal() {
    const modalEl = document.getElementById('adminResetPasswordModal');
    const formEl = document.getElementById('adminResetPasswordForm');
    const usernameLabel = document.getElementById('resetPwUsernameLabel');
    const pwInput = document.getElementById('adminResetNewPassword');
    const genBtn = document.getElementById('btnGenerateTempPassword');
    if (!modalEl || !formEl) return;

    const bsModal = new bootstrap.Modal(modalEl);

    document.addEventListener('click', (e) => {
        const btn = e.target.closest('.btn-admin-reset-pw');
        if (!btn) return;
        const userId = btn.dataset.userId;
        const username = btn.dataset.username || '';
        formEl.action = `/admin/users/${userId}/reset-password`;
        if (usernameLabel) usernameLabel.textContent = `@${username}`;
        if (pwInput) pwInput.value = '';
        bsModal.show();
    });

    genBtn?.addEventListener('click', () => {
        const alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789';
        const length = 10;
        let pwd = '';
        if (window.crypto && typeof window.crypto.getRandomValues === 'function') {
            const arr = new Uint32Array(length);
            window.crypto.getRandomValues(arr);
            for (let i = 0; i < length; i++) {
                pwd += alphabet[arr[i] % alphabet.length];
            }
        } else {
            for (let i = 0; i < length; i++) {
                pwd += alphabet[Math.floor(Math.random() * alphabet.length)];
            }
        }
        if (pwInput) {
            pwInput.value = pwd;
            pwInput.focus();
            pwInput.select();
        }
    });
}

/* ==========================================================================
   KULLANICININ KENDİ NOT / YORUM / İSTEK DÜZENLEME MODALLARI
   ========================================================================== */
function initUserContentEditModals() {
    // 1. Kendi notunu düzenle (/profil)
    const noteModalEl = document.getElementById('editMyNoteModal');
    const noteFormEl = document.getElementById('editMyNoteForm');
    if (noteModalEl && noteFormEl) {
        const noteModal = new bootstrap.Modal(noteModalEl);
        document.addEventListener('click', (e) => {
            const btn = e.target.closest('.btn-edit-own-note');
            if (!btn) return;
            noteFormEl.action = `/profil/notlar/${btn.dataset.noteId}/duzenle`;
            const titleEl = document.getElementById('myNoteEditTitle');
            const examEl = document.getElementById('myNoteEditExam');
            const descEl = document.getElementById('myNoteEditDesc');
            if (titleEl) titleEl.value = btn.dataset.noteTitle || '';
            if (examEl) examEl.value = btn.dataset.noteExam || 'Vize';
            if (descEl) descEl.value = btn.dataset.noteDesc || '';
            noteModal.show();
        });
    }

    // 2. Kendi yorumunu düzenle (/not/<id>)
    const commentModalEl = document.getElementById('editCommentModal');
    const commentFormEl = document.getElementById('editCommentForm');
    if (commentModalEl && commentFormEl) {
        const commentModal = new bootstrap.Modal(commentModalEl);
        document.addEventListener('click', (e) => {
            const btn = e.target.closest('.btn-edit-own-comment');
            if (!btn) return;
            commentFormEl.action = `/yorumlar/${btn.dataset.commentId}/duzenle`;
            const contentEl = document.getElementById('editCommentContent');
            if (contentEl) contentEl.value = btn.dataset.commentContent || '';
            commentModal.show();
        });
    }

    // 3. Kendi not isteğini düzenle (/not-istekleri)
    const reqModalEl = document.getElementById('editRequestModal');
    const reqFormEl = document.getElementById('editRequestForm');
    if (reqModalEl && reqFormEl) {
        const reqModal = new bootstrap.Modal(reqModalEl);
        document.addEventListener('click', (e) => {
            const btn = e.target.closest('.btn-edit-own-request');
            if (!btn) return;
            reqFormEl.action = `/not-istekleri/${btn.dataset.requestId}/duzenle`;
            const titleEl = document.getElementById('editReqTitle');
            const examEl = document.getElementById('editReqExam');
            const descEl = document.getElementById('editReqDesc');
            if (titleEl) titleEl.value = btn.dataset.requestTitle || '';
            if (examEl) examEl.value = btn.dataset.requestExam || 'Genel';
            if (descEl) descEl.value = btn.dataset.requestDesc || '';
            reqModal.show();
        });
    }
}
