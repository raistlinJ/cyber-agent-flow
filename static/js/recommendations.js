(function () {
    'use strict';

    const $ = (id) => document.getElementById(id);
    const artifactTypes = JSON.parse($('artifact-type-catalog').textContent);
    const piDocumentKinds = new Set(JSON.parse($('pi-document-kinds').textContent));
    const analysisList = $('recommendations-list');
    const generationList = $('recommendations-generation-list');
    const tabs = [...$('recommendations-tabs').querySelectorAll('[role="tab"]')];
    let activeSuccessfulJobs = [];
    let refreshRequest;
    let generationRuns = new Map();
    let generationJobsByRun = new Map();
    let generationTrackingReady = false;
    let generationCardsDirty = false;
    let trackingRequest = 0;
    let trackingTimer;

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
    const generationStatusLabels = {
        pending: 'To generate', running: 'Generating', saved: 'Generated',
        failed: 'Failed', canceled: 'Canceled', interrupted: 'Interrupted', missing: 'Output missing',
    };

    function jobStatus(job) {
        if (!job) return 'pending';
        if (job.output) return 'saved';
        return job.status === 'success' ? 'missing' : job.status;
    }

    function renderTracking(job) {
        const state = jobStatus(job);
        const label = !job && !generationTrackingReady ? 'Status unavailable' : generationStatusLabels[state];
        const badge = `<span class="artifact-tracking-status" data-state="${escapeHtml(state)}">${escapeHtml(label)}</span>`;
        const detail = state === 'missing' ? 'The job completed, but its output is no longer in Artifacts.' : job?.detail;
        return `
            ${badge}
            ${detail ? `<span class="recommendation-hint">${escapeHtml(detail)}</span>` : ''}
            ${job?.output ? `<code class="artifact-output-path">${escapeHtml(job.output.path)}</code>` : ''}
        `;
    }

    function renderTrackingAction(job) {
        if (!job) return '';
        if (job.output) {
            return `<button type="button" class="btn btn-secondary recommendation-view-artifact"
                data-kind="${escapeHtml(job.output.kind)}" data-name="${escapeHtml(job.output.name)}">View artifact</button>`;
        }
        if (job.status === 'running') {
            return `<button type="button" class="btn btn-secondary recommendation-view-progress"
                data-job-id="${escapeHtml(job.job_id)}">View progress</button>`;
        }
        return '';
    }

    function supportsRecommendation(asset, kind = asset.kind || (/playbook/i.test(asset.meta?.type || '') ? 'playbook' : 'mcp_tool')) {
        if (!piDocumentKinds.has(kind)) return false;
        if (kind !== 'mcp_tool') return true;
        const text = String(asset.prompt_content || '').toLowerCase();
        return /\b(?:log|logs|evidence|file|files|json)\b/.test(text)
            && !/\b(?:nmap|subnet|discover\w*|scan\w*|enumerat\w*|exploit\w*|shell|execute|probe|port)\b/.test(text);
    }

    function renderAssetRow(asset, kind) {
        const { job } = asset;
        const supported = supportsRecommendation(asset, kind);
        const eligible = supported && generationTrackingReady && !job?.output && job?.status !== 'running';
        return `
            <div class="recommendation-details-top" style="border-top: 1px solid var(--panel-border); padding-top: 0.6rem; margin-top: 0.6rem;">
                <div class="recommendation-details-main">
                    <label class="recommendation-check">
                        <input type="checkbox" class="recommendation-asset-checkbox" value="${escapeHtml(asset.name)}" data-kind="${escapeHtml(kind)}" ${eligible ? '' : 'disabled'}>
                        <strong>${escapeHtml(asset.name)}</strong>
                    </label>
                    <div class="artifact-tracking-detail">${renderTracking(job)}</div>
                    ${!supported && !job?.output
                        ? '<span class="recommendation-hint">Pi cannot build this scan or discovery recommendation. It can create a separate local evidence reader for saved files.</span>' : ''}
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
                    ${renderTrackingAction(job)}
                    ${eligible ? `<button type="button" class="btn btn-secondary recommendation-review-btn"
                        aria-label="Review ${escapeHtml(asset.name)}">${job ? 'Review retry' : 'Review'}</button>` : ''}
                    ${kind === 'mcp_tool' && !supported && !job?.output
                        ? `<button type="button" class="btn btn-secondary recommendation-create-evidence-reader"
                            data-asset-name="${escapeHtml(asset.name)}">Create evidence reader</button>` : ''}
                </div>
            </div>
        `;
    }

    function renderAssetSection(kind, assets) {
        return `
            <section class="recommendation-section">
                <details class="config-collapse" data-artifact-group="${escapeHtml(kind)}" open>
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
        const tracked = generationJobsByRun.get(runId) || [];
        const assetsWithJobs = assets?.map(asset => {
            const jobs = tracked.filter(job => !job.custom && job.asset_name === asset.name);
            const job = jobs.find(job => job.status === 'running') || jobs.find(job => job.output) || jobs[0];
            return { ...asset, job };
        });
        const surfaced = new Set(assetsWithJobs?.map(asset => asset.job) || []);
        const otherJobs = tracked.filter(job => !surfaced.has(job) && (job.custom || job.output || job.status === 'running'));
        // Keep the current job for each custom destination and any additional saved outputs.
        const seenOutputs = new Set();
        const otherArtifacts = otherJobs.filter(job => {
            const key = JSON.stringify([job.kind, job.name]);
            if (seenOutputs.has(key) && !job.output) return false;
            seenOutputs.add(key);
            return true;
        });
        const saved = assetsWithJobs?.filter(asset => asset.job?.output).length || 0;
        const running = assetsWithJobs?.filter(asset => asset.job?.status === 'running').length || 0;
        const remaining = assetsWithJobs?.filter(asset => supportsRecommendation(asset)
            && !asset.job?.output && asset.job?.status !== 'running').length || 0;
        const unavailable = (assets?.length || 0) - saved - running - remaining;
        const assetSections = assets?.length
            ? Object.entries(splitAssetsByKind(assetsWithJobs))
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
                            <span class="recommendation-summary-count">${generationTrackingReady
                                ? `${saved} of ${assets.length} generated · ${running} running · ${remaining} remaining${unavailable ? ` · ${unavailable} unavailable` : ''}`
                                : 'Artifact status unavailable. Use Refresh to try again.'}</span>
                        </div>
                        <div class="recommendation-toolbar">
                            <label class="recommendation-check">
                                <input type="checkbox" class="recommendation-select-all">
                                Select all remaining
                            </label>
                            <span class="recommendation-selection-status" role="status">0 selected</span>
                            <button type="button" class="btn btn-primary recommendation-review-selected" disabled>Review selected</button>
                        </div>` : ''}
                    ${assetSections}
                    ${otherArtifacts.length ? `<section class="recommendation-section">
                        <h3>Other artifact jobs</h3>
                        ${otherArtifacts.map(job => `<div class="recommendation-details-top artifact-tracking-row">
                            <div class="recommendation-details-main">
                                <strong>${escapeHtml(job.asset_name)} · ${escapeHtml(artifactTypes[job.kind].label)}</strong>
                                <div class="artifact-tracking-detail">${renderTracking(job)}</div>
                            </div>
                            <div class="recommendation-action-row">${renderTrackingAction(job)}</div>
                        </div>`).join('')}
                    </section>` : ''}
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

        const tracked = generationJobsByRun.get(runId) || [];
        for (const button of card.querySelectorAll('.recommendation-view-artifact')) {
            button.addEventListener('click', () => window.openArtifactInLibrary(button.dataset.kind, button.dataset.name));
        }
        for (const button of card.querySelectorAll('.recommendation-view-progress')) {
            button.addEventListener('click', () => {
                const job = tracked.find(entry => entry.job_id === button.dataset.jobId);
                if (job) window.openArtifactGenerationProgress(job.job_id, runId, job.asset_name, job.kind, job.model);
            });
        }
        for (const button of card.querySelectorAll('.recommendation-create-evidence-reader')) {
            button.addEventListener('click', () => {
                const source = card.querySelector('.recommendation-source-select');
                const analysisJobId = source?.value || openCustom.dataset.jobId;
                window.openAssetConfigModal(`${button.dataset.assetName}_evidence_reader`, runId, {
                    kind: 'mcp_tool', analysisJobId,
                    problem: 'Review saved local evidence related to this recommendation.',
                    gain: 'Create a separate read-only MCP tool for line counts or JSON keys.',
                });
            });
        }

        const selectAll = card.querySelector('.recommendation-select-all');
        if (!selectAll) return;

        const rows = [...card.querySelectorAll('.recommendation-asset-checkbox:not(:disabled)')];
        const reviewSelected = card.querySelector('.recommendation-review-selected');
        const selectionStatus = card.querySelector('.recommendation-selection-status');
        const assetsByName = new Map(assets.map(asset => [asset.name, asset]));

        function syncSelection() {
            const count = rows.filter(row => row.checked).length;
            selectAll.disabled = rows.length === 0;
            selectAll.checked = count > 0 && count === rows.length;
            selectAll.indeterminate = count > 0 && !selectAll.checked;
            selectionStatus.textContent = `${count} selected`;
            reviewSelected.disabled = count === 0;
        }

        function review(row) {
            const asset = assetsByName.get(row.value);
            const notes = activeSuccessfulJobs.find(job => job.run_id === runId)?.analyst_notes;
            window.openAssetConfigModal(row.value, runId, {
                ...parseAssetMeta(asset.prompt_content), kind: row.dataset.kind, notes,
            });
        }

        for (const row of rows) {
            row.addEventListener('change', syncSelection);
            row.closest('.recommendation-details-top').querySelector('.recommendation-review-btn')
                .addEventListener('click', () => review(row));
        }

        selectAll.addEventListener('change', () => {
            for (const row of rows) row.checked = selectAll.checked;
            syncSelection();
        });

        reviewSelected.addEventListener('click', () => {
            const next = rows.find(row => row.checked);
            if (next) review(next);
        });

        syncSelection();
    }

    function renderGenerationCards() {
        generationCardsDirty = false;
        const previousCards = new Map([...generationList.children].map(card => [card.dataset.runId, card]));
        generationList.innerHTML = [...generationRuns.entries()].map(([runId, { jobs, assets }], index) => {
            const open = previousCards.get(runId)?.open ?? index === 0;
            return renderGenerationCard(runId, jobs, assets, open);
        }).join('');
        if (activeSuccessfulJobs.length && !generationRuns.size) {
            generationList.innerHTML = '<p class="empty-state">No sessions are available for artifact generation.</p>';
        }
        for (const card of generationList.querySelectorAll('[data-run-id]')) {
            const previous = previousCards.get(card.dataset.runId);
            if (previous) {
                const groups = new Map([...previous.querySelectorAll('[data-artifact-group]')]
                    .map(group => [group.dataset.artifactGroup, group.open]));
                for (const group of card.querySelectorAll('[data-artifact-group]')) {
                    group.open = groups.get(group.dataset.artifactGroup) ?? true;
                }
                const selected = new Set([...previous.querySelectorAll('.recommendation-asset-checkbox:checked')]
                    .map(row => row.value));
                for (const row of card.querySelectorAll('.recommendation-asset-checkbox:not(:disabled)')) {
                    row.checked = selected.has(row.value);
                }
                const source = card.querySelector('.recommendation-source-select');
                const previousSource = previous.querySelector('.recommendation-source-select')?.value;
                if (source && [...source.options].some(option => option.value === previousSource)) {
                    source.value = previousSource;
                }
            }
            bindGenerationCard(card, generationRuns.get(card.dataset.runId).assets);
        }
    }

    async function refreshArtifactTracking(forceRender = false) {
        generationCardsDirty ||= forceRender;
        clearTimeout(trackingTimer);
        const request = ++trackingRequest;
        const wasReady = generationTrackingReady;
        let hasRunningJob = false;
        try {
            const response = await fetch('/api/plugins/generation-summary', { cache: 'no-store' });
            if (!response.ok) throw new Error('Could not load artifact status.');
            const { jobs } = await response.json();
            if (request !== trackingRequest) return;
            const grouped = new Map();
            for (const job of jobs) {
                if (!grouped.has(job.run_id)) grouped.set(job.run_id, []);
                grouped.get(job.run_id).push(job);
            }
            hasRunningJob = jobs.some(job => job.status === 'running' && generationRuns.has(job.run_id));
            const changed = [...generationRuns.keys()].some(runId =>
                JSON.stringify(grouped.get(runId)) !== JSON.stringify(generationJobsByRun.get(runId)));
            generationJobsByRun = grouped;
            generationTrackingReady = true;
            if (generationCardsDirty || changed || !wasReady) renderGenerationCards();
        } catch (err) {
            if (request !== trackingRequest) return;
            console.error(err);
            generationTrackingReady = false;
            if (generationCardsDirty || wasReady) renderGenerationCards();
            hasRunningJob = [...generationJobsByRun.values()].flat().some(job => job.status === 'running');
        } finally {
            if (request === trackingRequest && hasRunningJob) {
                trackingTimer = setTimeout(refreshArtifactTracking, 3000);
            }
        }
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

            activeSuccessfulJobs = jobs;
            analysisList.innerHTML = jobs.map(renderRecommendationCard).join('');
            bindNotesControls();
            generationRuns = new Map([...jobsByRun].map(([runId, runJobs]) =>
                [runId, { jobs: runJobs, assets: assetsByRun.get(runId) }]));
            await refreshArtifactTracking(true);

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
    document.addEventListener('artifact-generation-changed', () => void refreshArtifactTracking());
    window.refreshRecommendationsView = refreshRecommendationsView;
    refreshRecommendationsView();
})();
