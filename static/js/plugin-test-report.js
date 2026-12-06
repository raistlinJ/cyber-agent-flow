document.addEventListener('DOMContentLoaded', () => {
    const dialog = document.getElementById('plugin-test-results-dialog');
    const title = document.getElementById('plugin-test-results-title');
    const summary = document.getElementById('plugin-test-summary');
    const message = document.getElementById('plugin-test-message');
    const cases = document.getElementById('plugin-test-cases');
    const metadata = document.getElementById('plugin-test-metadata');
    const history = document.getElementById('plugin-test-history');
    const deleteButton = document.getElementById('plugin-test-delete');
    document.getElementById('browse-test-reports').addEventListener('click', () => window.openPluginTestReport(null));
    document.addEventListener('caf-items-deleted', ({detail}) => {
        if (detail.includes('report') && dialog.open) window.openPluginTestReport(null);
    });
    let session = 0;
    let timer;

    function node(tag, text) {
        const element = document.createElement(tag);
        element.textContent = text;
        return element;
    }

    function field(list, label, value, block = false) {
        if (value === undefined || value === null) return;
        list.append(node('dt', label));
        const detail = document.createElement('dd');
        if (block) detail.append(node('pre', value));
        else detail.textContent = value;
        list.append(detail);
    }

    function showMessage(text) {
        message.textContent = text;
        message.hidden = !text;
    }

    function render(report) {
        const results = report.cases || [];
        const plan = new Map((report.case_plan || []).map(item => [item.name, item]));
        const actual = new Map(results.map(item => [item.name, item]));
        const passed = results.filter(item => item.status === 'passed').length;
        const failed = results.filter(item => item.status === 'failed').length;
        const state = { passed: 'Passed', failed: 'Failed', running: 'Running', blocked: 'Blocked',
            not_tested: 'Not tested', error: 'Test error', canceled: 'Canceled' }[report.status] || report.status;
        const counts = results.length ? [passed + ' passed', failed + ' failed'] : [];
        if (!results.length && plan.size) counts.push(plan.size + ' planned');
        summary.textContent = [state, ...counts, report.outdated && 'Tool files have changed since this run'].filter(Boolean).join(' · ');
        summary.dataset.status = report.status;
        showMessage(report.message || (report.status === 'running' && (report.phase || 'Preparing the test run…')) || '');

        const previous = new Map([...cases.children].map(item => [item.dataset.name, item.open]));
        cases.replaceChildren();
        for (const name of new Set([...plan.keys(), ...actual.keys()])) {
            const spec = plan.get(name);
            const result = actual.get(name);
            const details = document.createElement('details');
            details.dataset.name = name;
            details.open = result?.status === 'failed' || (previous.get(name) ?? (cases.childElementCount === 0));
            const heading = node('summary', name);
            const caseState = result?.status || (report.status === 'running' ? 'planned' : 'no result');
            const badge = node('span', caseState);
            badge.className = 'plugin-test-status';
            badge.dataset.status = caseState;
            heading.append(' ', badge);
            details.append(heading);
            const list = document.createElement('dl');
            if (spec) {
                field(list, 'Arguments', JSON.stringify(spec.args));
                field(list, 'Timeout', (spec.timeout_seconds ?? 10) + ' s');
                field(list, 'Expected exit code', spec.exit_code);
                for (const [key, label] of [['stdout_json', 'Expected JSON'], ['stdout_contains', 'Required stdout text'],
                    ['stderr_contains', 'Required stderr text'], ['output_files', 'Expected output files']]) {
                    if (Object.hasOwn(spec, key)) field(list, label, JSON.stringify(spec[key], null, 2), true);
                }
            }
            if (result) {
                field(list, 'Actual exit code', result.exit_code ?? 'Unavailable');
                field(list, 'Duration', result.duration_seconds == null ? undefined : result.duration_seconds + ' s');
                if (result.timed_out) field(list, 'Timeout reached', 'Yes');
                if (result.failures?.length) field(list, 'Failed checks', result.failures.join('\n'), true);
                field(list, 'Standard output', result.stdout || '(empty)', true);
                field(list, 'Standard error', result.stderr || '(empty)', true);
                if (result.output_truncated) field(list, 'Output limit', 'Captured output was truncated.');
            }
            details.append(list);
            cases.append(details);
        }
        const list = metadata.querySelector('dl');
        list.replaceChildren();
        for (const [label, value] of [['Run ID', report.test_id], ['Started', report.started_at], ['Finished', report.finished_at],
            ['Triggered by', report.trigger], ['Test environment', report.template], ['Docker image', report.image],
            ['Image ID', report.image_id], ['Artifact SHA-256', report.artifact_sha256]]) field(list, label, value);
        metadata.hidden = !list.childElementCount;
    }

    window.openPluginTestReport = async (folder, start = false, selectedId = null) => {
        const current = ++session;
        clearTimeout(timer);
        title.textContent = folder ? 'Test results · ' + folder : 'Saved test reports';
        document.getElementById('plugin-test-history-panel').open = !folder;
        deleteButton.hidden = true;
        deleteButton.disabled = false;
        summary.textContent = start ? 'Starting the test run…' : 'Loading test results…';
        delete summary.dataset.status;
        cases.replaceChildren();
        metadata.hidden = true;
        metadata.open = false;
        showMessage('');
        if (!dialog.open) dialog.showModal();
        const base = '/api/plugins/mcp-tools/' + encodeURIComponent(folder) + '/tests';
        let id = selectedId;
        let previousReport;
        const active = () => session === current && dialog.open;

        async function loadHistory() {
            try {
                const response = await fetch('/api/plugins/test-reports', {cache: 'no-store'});
                if (!response.ok) throw new Error('Could not load saved reports.');
                const {reports} = await response.json();
                if (!active()) return;
                history.replaceChildren(...reports.map(report => {
                    const row = document.createElement('div');
                    row.className = 'bulk-report-row';
                    row.innerHTML = window.bulkDeleteTitle(`${report.tool} · ${report.test_id}`, 'report', report.tool, report.test_id);
                    const view = node('button', 'View report');
                    view.type = 'button';
                    view.className = 'btn btn-secondary btn-compact';
                    view.onclick = () => window.openPluginTestReport(report.tool, false, report.test_id);
                    row.append(view);
                    return row;
                }));
                if (!folder) summary.textContent = reports.length ? 'Choose a saved report.' : 'No saved reports.';
            } catch (error) {
                if (active()) showMessage(error.message);
            }
        }

        deleteButton.onclick = async () => {
            if (!active() || !id || !confirm(`Delete report ${id} for ${folder}? An approval that depends on this report will be cleared.`)) return;
            deleteButton.disabled = true;
            try {
                const response = await fetch(base + '/' + encodeURIComponent(id), {method: 'DELETE'});
                if (!response.ok) throw new Error((await response.json()).error || 'Could not delete report.');
                document.dispatchEvent(new Event('plugin-artifact-updated'));
                if (active()) await window.openPluginTestReport(null);
            } catch (error) {
                if (active()) { showMessage(error.message); deleteButton.disabled = false; }
            }
        };

        async function load(create) {
            const url = id ? base + '?test_id=' + encodeURIComponent(id) : base;
            let retry = false;
            try {
                const response = await fetch(url, { method: create ? 'POST' : 'GET', cache: 'no-store' });
                const report = await response.json();
                if (!response.ok) {
                    retry = response.status >= 500;
                    throw new Error(report.error || 'Could not load the test run.');
                }
                if (create || (id && report.status !== 'running')) document.dispatchEvent(new Event('plugin-artifact-updated'));
                if (!active()) return;
                id = report.test_id;
                deleteButton.hidden = !id || report.status === 'running';
                const serialized = JSON.stringify(report);
                if (serialized !== previousReport) render(report);
                previousReport = serialized;
                if (report.status === 'running') timer = setTimeout(() => load(false), 1000);
            } catch (error) {
                if (!active()) return;
                if (id && !create && (retry || error instanceof TypeError)) {
                    previousReport = null;
                    showMessage('Connection interrupted. Retrying this run…');
                    timer = setTimeout(() => load(false), 2000);
                } else {
                    summary.textContent = create ? 'Could not confirm the test run started.' : 'Could not load the test results.';
                    showMessage(error.message);
                }
            }
        }
        if (folder) await load(start);
        if (active()) await loadHistory();
    };

    dialog.addEventListener('close', () => {
        if (!dialog.open) {
            session++;
            clearTimeout(timer);
        }
    });
});
