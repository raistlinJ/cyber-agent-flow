(function () {
    'use strict';

    const $ = (id) => document.getElementById(id);
    const artifactTypes = JSON.parse($('artifact-type-catalog').textContent);
    const analysisList = $('recommendations-list');
    const generationList = $('recommendations-generation-list');
    const tabs = [...$('recommendations-tabs').querySelectorAll('[role="tab"]')];
    let activeSuccessfulJobs = [];
    let refreshRequest;

    function escapeHtml(value) {
        return String(value || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function getResponseSource(job) {
        return String(
            job.response
            || job.result
            || job.raw_response?.message?.content
            || ''
        ).trim();
    }

    function renderAnalysisSummary(job) {
        const responseSource = getResponseSource(job);
        if (!responseSource) {
            return '<div class="empty-state">No analysis response captured yet.</div>';
        }

        return `<div class="markdown-body analysis-markdown">${window.renderSafeAnalysisMarkdown(responseSource)}</div>`;
    }

    // ---------------------------------------------------------------
    // Scaffolding asset fetch + parsing
    // ---------------------------------------------------------------
    async function fetchScaffoldingForRunId(runId) {
        try {
            const res = await fetch(`/api/sessions/${encodeURIComponent(runId)}/scaffolding`);
            if (!res.ok) throw new Error(`Failed to load assets (${res.status})`);
            const data = await res.json();
            return Array.isArray(data.assets) ? data.assets : [];
        } catch (err) {
            console.error('Failed to load scaffolding for', runId, err);
            return null;
        }
    }

    function parseAssetMeta(promptContent) {
        const text = String(promptContent || '');
        const typeMatch = text.match(/\*\*Type\*\*:\s*(.+)/);
        const problemMatch = text.match(/\*\*Problem addressed\*\*:\s*(.+)/);
        const gainMatch = text.match(/\*\*Expected Gain\*\*:\s*(.+)/);
        const buildMatch = text.match(/\*\*Build Recommendation\*\*:\s*(.+)/);
        const testMatch = text.match(/\*\*Test Recommendation\*\*:\s*(.+)/);

        return {
            type: typeMatch ? typeMatch[1].trim() : 'Unknown',
            problem: problemMatch ? problemMatch[1].trim() : 'Not specified.',
            gain: gainMatch ? gainMatch[1].trim() : 'Not specified.',
            build: buildMatch ? buildMatch[1].trim() : '',
            test: testMatch ? testMatch[1].trim() : '',
        };
    }

    function splitAssetsByKind(assets) {
        const groups = Object.fromEntries(Object.keys(artifactTypes).map(kind => [kind, []]));
        for (const asset of assets) {
            const meta = parseAssetMeta(asset.prompt_content);
            const kind = asset.kind || (/playbook/i.test(meta.type) ? 'playbook' : 'mcp_tool');
            (groups[kind] || groups.mcp_tool).push({ ...asset, meta });
        }
        return groups;
    }

    // ---------------------------------------------------------------
    // Rendering
    // ---------------------------------------------------------------
    function renderAssetRow(asset, kind) {
        return `
            <div class="recommendation-details-top" style="border-top: 1px solid var(--panel-border); padding-top: 0.6rem; margin-top: 0.6rem;">
                <div class="recommendation-details-main">
                    <label class="recommendation-check">
                        <input type="checkbox" class="recommendation-asset-checkbox" value="${escapeHtml(asset.name)}" data-kind="${escapeHtml(kind)}">
                        <strong>${escapeHtml(asset.name)}</strong>
                    </label>
                    <div class="recommendation-detail-row">
                        <strong>Problem:</strong> ${escapeHtml(asset.meta.problem)}
                    </div>
                    <div class="recommendation-detail-row">
                        <strong>Expected Gain:</strong> ${escapeHtml(asset.meta.gain)}
                    </div>
                    ${asset.meta.build ? `<div class="recommendation-detail-row"><strong>Build Recommendation:</strong> ${escapeHtml(asset.meta.build)}</div>` : ''}
                    ${asset.meta.test ? `<div class="recommendation-detail-row"><strong>Test Recommendation:</strong> ${escapeHtml(asset.meta.test)}</div>` : ''}
                    ${kind === 'mcp_tool' && !asset.meta.build && !asset.meta.test
                        ? '<div class="recommendation-hint">Build and test guidance was not captured for this older analysis. Rerun analysis with Recommended Tooling Assets selected.</div>'
                        : ''}
                </div>
                <div class="recommendation-action-row">
                    <button type="button" class="btn btn-secondary recommendation-review-btn"
                        aria-label="Review ${escapeHtml(asset.name)}">Review</button>
                </div>
            </div>
        `;
    }

    function renderAssetSection(kind, assets) {
        return `
            <section class="recommendation-section">
                <details class="config-collapse" open>
                    <summary>
                        <span>${escapeHtml(artifactTypes[kind].label)}</span>
                        <i class="ph ph-caret-down collapse-caret"></i>
                    </summary>
                    <div class="recommendation-details-body">
                        ${assets.map(asset => renderAssetRow(asset, kind)).join('')}
                    </div>
                </details>
            </section>
        `;
    }

    function renderGenerationCard(runId, jobs, assets, open) {
        const assetSections = assets?.length
            ? Object.entries(splitAssetsByKind(assets))
                .filter(([, group]) => group.length)
                .map(([kind, group]) => renderAssetSection(kind, group))
                .join('')
            : `<p class="recommendation-hint">${assets ? 'No suggested artifacts for this session.' : 'Could not load suggested artifacts. Use Refresh to try again.'}</p>`;
        const analysisPicker = jobs.length > 1 ? `
            <label class="recommendation-source">
                Source analysis
                <select class="recommendation-source-select">
                    ${jobs.map(job => {
                        const date = job.start_time ? new Date(job.start_time).toLocaleString() : job.job_id;
                        return `<option value="${escapeHtml(job.job_id)}">${escapeHtml(date)}</option>`;
                    }).join('')}
                </select>
            </label>` : '';
        return `
            <details class="recommendation-session-card" data-run-id="${escapeHtml(runId)}" ${open ? 'open' : ''}>
                <summary class="recommendation-session-summary">
                    <span class="session-run-id">${escapeHtml(runId)}</span>
                    <i class="ph ph-caret-down recommendation-session-chevron" aria-hidden="true"></i>
                </summary>
                <div class="recommendation-session-body">
                    ${assets?.length ? `
                        <div class="recommendation-toolbar">
                            <label class="recommendation-check">
                                <input type="checkbox" class="recommendation-select-all">
                                Select all
                            </label>
                            <span class="recommendation-selection-status" role="status">0 selected</span>
                            <button type="button" class="btn btn-primary recommendation-review-selected" disabled>Review selected</button>
                        </div>` : ''}
                    ${assetSections}
                    <div class="recommendation-toolbar recommendation-custom-actions">
                        ${analysisPicker}
                        <button type="button" class="btn btn-secondary recommendation-create-custom" data-job-id="${escapeHtml(jobs[0].job_id)}">Create custom artifact</button>
                    </div>
                </div>
            </details>
        `;
    }

    function renderRecommendationCard(job) {
        const runLabel = job.run_id || job.session_id || job.job_id;
        const statusLabel = String(job.status || 'unknown').toUpperCase();
        const notesValue = job.analyst_notes || '';

        return `
            <details class="recommendation-session-card" data-job-id="${escapeHtml(job.job_id)}">
                <summary class="recommendation-session-summary">
                    <div class="session-card-left">
                        <div class="session-run-id">(${escapeHtml(runLabel)})</div>
                        <div class="session-meta">
                            <span class="job-status-badge status-success">${escapeHtml(statusLabel)}</span>
                            ${job.start_time ? `<time datetime="${escapeHtml(job.start_time)}">${escapeHtml(new Date(job.start_time).toLocaleString())}</time>` : ''}
                        </div>
                    </div>
                    <div class="recommendation-session-chevron">
                        <i class="ph ph-caret-down"></i>
                    </div>
                </summary>

                <div class="recommendation-session-body">
                    <div class="recommendation-top-row">
                        <div class="recommendation-summary-col">
                            <div class="recommendation-section-header">
                                <h3>Analysis Summary</h3>
                            </div>
                            ${renderAnalysisSummary(job)}
                        </div>

                        <div class="recommendation-notes-col">
                            <div class="recommendation-section-header">
                                <h3>Analyst Notes</h3>
                                <div class="recommendation-notes-actions">
                                    <button type="button" class="btn btn-secondary btn-compact recommendation-notes-edit-btn" data-run-id="${escapeHtml(job.run_id)}">
                                        <i class="ph ph-pencil-simple"></i> Edit
                                    </button>
                                    <button type="button" class="btn btn-secondary btn-compact recommendation-notes-save-btn" data-run-id="${escapeHtml(job.run_id)}" style="display:none;">
                                        <i class="ph ph-floppy-disk"></i> Save
                                    </button>
                                    <button type="button" class="btn btn-secondary btn-compact recommendation-notes-delete-btn" data-run-id="${escapeHtml(job.run_id)}">
                                        <i class="ph ph-trash"></i>
                                    </button>
                                </div>
                            </div>
                            <textarea class="recommendation-notes" rows="6" disabled
                                data-recommendation-notes-for="${escapeHtml(job.run_id)}"
                                placeholder="Write analyst notes here...">${escapeHtml(notesValue)}</textarea>
                        </div>
                    </div>

                    <div class="recommendation-toolbar">
                        <button type="button" class="btn btn-secondary recommendation-open-generation"
                            data-job-id="${escapeHtml(job.job_id)}" data-run-id="${escapeHtml(job.run_id)}">Open Artifact Generation</button>
                    </div>
                </div>
            </details>
        `;
    }

    function bindNotesControls() {
        function updateNotes(runId, notes) {
            for (const job of activeSuccessfulJobs) {
                if (job.run_id === runId) job.analyst_notes = notes;
            }
            for (const textarea of analysisList.querySelectorAll('.recommendation-notes:disabled')) {
                if (textarea.dataset.recommendationNotesFor === runId) textarea.value = notes;
            }
        }

        document.querySelectorAll('.recommendation-notes-edit-btn').forEach(button => {
            button.addEventListener('click', () => {
                const card = button.closest('.recommendation-session-card');
                const textarea = card.querySelector('.recommendation-notes');
                const saveBtn = card.querySelector('.recommendation-notes-save-btn');
                if (!textarea) return;
                textarea.disabled = false;
                textarea.focus();
                button.style.display = 'none';
                if (saveBtn) saveBtn.style.display = '';
            });
        });

        document.querySelectorAll('.recommendation-notes-save-btn').forEach(button => {
            button.addEventListener('click', async () => {
                const runId = button.dataset.runId;
                const card = button.closest('.recommendation-session-card');
                const textarea = card.querySelector('.recommendation-notes');
                const editBtn = card.querySelector('.recommendation-notes-edit-btn');
                if (!textarea) return;

                try {
                    const notes = textarea.value;
                    const res = await fetch(`/api/sessions/${encodeURIComponent(runId)}/notes`, {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ notes })
                    });
                    if (!res.ok) throw new Error(`Failed to save notes (${res.status})`);
                    textarea.disabled = true;
                    updateNotes(runId, notes);
                    button.style.display = 'none';
                    if (editBtn) editBtn.style.display = '';
                } catch (err) {
                    console.error(err);
                    if (typeof window.showAlert === 'function') {
                        window.showAlert('Failed to save analyst notes: ' + err.message, 'error');
                    }
                }
            });
        });

        document.querySelectorAll('.recommendation-notes-delete-btn').forEach(button => {
            button.addEventListener('click', async () => {
                const runId = button.dataset.runId;
                const card = button.closest('.recommendation-session-card');
                const textarea = card.querySelector('.recommendation-notes');
                const editBtn = card.querySelector('.recommendation-notes-edit-btn');
                const saveBtn = card.querySelector('.recommendation-notes-save-btn');

                try {
                    const res = await fetch(`/api/sessions/${encodeURIComponent(runId)}/notes`, { method: 'DELETE' });
                    if (!res.ok) throw new Error(`Failed to delete notes (${res.status})`);
                    if (textarea) {
                        textarea.disabled = true;
                    }
                    updateNotes(runId, '');
                    if (saveBtn) saveBtn.style.display = 'none';
                    if (editBtn) editBtn.style.display = '';
                } catch (err) {
                    console.error(err);
                    if (typeof window.showAlert === 'function') {
                        window.showAlert('Failed to delete analyst notes: ' + err.message, 'error');
                    }
                }
            });
        });
    }

    function selectTab(selectedTab) {
        for (const tab of tabs) {
            const selected = tab === selectedTab;
            tab.setAttribute('aria-selected', String(selected));
            tab.tabIndex = selected ? 0 : -1;
            tab.classList.toggle('active', selected);
            $(tab.getAttribute('aria-controls')).hidden = !selected;
        }
    }

    function bindGenerationCard(card, assets) {
        const runId = card.dataset.runId;
        const openCustom = card.querySelector('.recommendation-create-custom');
        openCustom.addEventListener('click', () => {
            const source = card.querySelector('.recommendation-source-select');
            const analysisJobId = source?.value || openCustom.dataset.jobId;
            window.openAssetConfigModal('', runId, {
                kind: 'markdown', analysisJobId,
                problem: 'Create a reusable artifact from the selected analysis.',
                gain: 'Choose its format and describe what you need.',
            });
        });

        const selectAll = card.querySelector('.recommendation-select-all');
        if (!selectAll) return;

        const rows = [...card.querySelectorAll('.recommendation-asset-checkbox')];
        const reviewSelected = card.querySelector('.recommendation-review-selected');
        const selectionStatus = card.querySelector('.recommendation-selection-status');
        const assetsByName = new Map(assets.map(asset => [asset.name, asset]));
        let remaining = [];

        function syncSelection() {
            const count = rows.filter(row => row.checked).length;
            selectAll.checked = count === rows.length;
            selectAll.indeterminate = count > 0 && !selectAll.checked;
            selectionStatus.textContent = `${count} selected`;
            reviewSelected.disabled = count === 0;
            reviewSelected.textContent = remaining.length
                ? `Review next (${remaining.length} left)`
                : 'Review selected';
        }

        function review(row) {
            remaining = remaining.filter(item => item !== row);
            syncSelection();
            const asset = assetsByName.get(row.value);
            const notes = activeSuccessfulJobs.find(job => job.run_id === runId)?.analyst_notes;
            window.openAssetConfigModal(row.value, runId, {
                ...parseAssetMeta(asset.prompt_content), kind: row.dataset.kind, notes,
            });
        }

        for (const row of rows) {
            row.addEventListener('change', () => {
                remaining = [];
                syncSelection();
            });
            row.closest('.recommendation-details-top').querySelector('.recommendation-review-btn')
                .addEventListener('click', () => review(row));
        }

        selectAll.addEventListener('change', () => {
            for (const row of rows) row.checked = selectAll.checked;
            remaining = [];
            syncSelection();
        });

        reviewSelected.addEventListener('click', () => {
            if (!remaining.length) remaining = rows.filter(row => row.checked);
            if (remaining.length) review(remaining[0]);
        });

        syncSelection();
    }

    async function loadRecommendations() {
        const status = $('recommendations-empty-state');
        if (!analysisList.children.length) {
            status.textContent = 'Loading recommendations…';
            status.hidden = false;
        }

        try {
            const response = await fetch('/api/analysis/jobs');
            if (!response.ok) throw new Error(`Failed to load analysis jobs (${response.status})`);
            const data = await response.json();
            const jobs = (Array.isArray(data.jobs) ? data.jobs : [])
                .filter(job => String(job.status || '').toLowerCase() === 'success');
            const jobsByRun = new Map();
            for (const job of jobs) {
                if (!job.run_id) continue;
                if (!jobsByRun.has(job.run_id)) jobsByRun.set(job.run_id, []);
                jobsByRun.get(job.run_id).push(job);
            }
            const assetsByRun = new Map(await Promise.all(
                [...jobsByRun.keys()].map(async runId => [runId, await fetchScaffoldingForRunId(runId)])
            ));

            const previousCards = new Map(
                [...generationList.children].map(card => [card.dataset.runId, card])
            );
            activeSuccessfulJobs = jobs;
            analysisList.innerHTML = jobs.map(renderRecommendationCard).join('');
            generationList.innerHTML = [...jobsByRun.entries()].map(([runId, runJobs], index) => {
                const open = previousCards.get(runId)?.open ?? index === 0;
                return renderGenerationCard(runId, runJobs, assetsByRun.get(runId), open);
            }).join('');
            if (jobs.length && !jobsByRun.size) {
                generationList.innerHTML = '<p class="empty-state">No sessions are available for artifact generation.</p>';
            }
            for (const card of generationList.querySelectorAll('[data-run-id]')) {
                const previous = previousCards.get(card.dataset.runId);
                if (previous) {
                    const selected = new Set([...previous.querySelectorAll('.recommendation-asset-checkbox:checked')]
                        .map(row => row.value));
                    for (const row of card.querySelectorAll('.recommendation-asset-checkbox')) {
                        row.checked = selected.has(row.value);
                    }
                    const source = card.querySelector('.recommendation-source-select');
                    const previousSource = previous.querySelector('.recommendation-source-select')?.value;
                    if (source && [...source.options].some(option => option.value === previousSource)) {
                        source.value = previousSource;
                    }
                }
                bindGenerationCard(card, assetsByRun.get(card.dataset.runId));
            }
            bindNotesControls();

            status.textContent = 'No completed analyses yet. Run an analysis from Past Sessions.';
            status.hidden = jobs.length > 0;
        } catch (err) {
            console.error(err);
            status.textContent = 'Failed to load recommendations. Use Refresh to try again.';
            status.hidden = false;
        }
    }

    function refreshRecommendationsView() {
        if (!refreshRequest) {
            refreshRequest = loadRecommendations().finally(() => { refreshRequest = null; });
        }
        return refreshRequest;
    }

    for (const tab of tabs) {
        tab.addEventListener('click', () => selectTab(tab));
        tab.addEventListener('keydown', event => {
            const index = tabs.indexOf(tab);
            const nextIndex = {
                ArrowLeft: (index + tabs.length - 1) % tabs.length,
                ArrowRight: (index + 1) % tabs.length,
                Home: 0,
                End: tabs.length - 1,
            }[event.key];
            if (nextIndex === undefined) return;
            event.preventDefault();
            selectTab(tabs[nextIndex]);
            tabs[nextIndex].focus();
        });
    }

    analysisList.addEventListener('click', event => {
        const button = event.target.closest('.recommendation-open-generation');
        if (!button) return;
        const card = [...generationList.children].find(item => item.dataset.runId === button.dataset.runId);
        if (!card) return;
        card.open = true;
        const source = card.querySelector('.recommendation-source-select');
        if (source) source.value = button.dataset.jobId;
        selectTab($('recommendations-generation-tab'));
        card.querySelector('summary').focus();
    });

    $('recommendations-refresh-btn').addEventListener('click', refreshRecommendationsView);
    $('nav-recommendations-btn').addEventListener('click', refreshRecommendationsView);
    window.refreshRecommendationsView = refreshRecommendationsView;
    refreshRecommendationsView();
})();
