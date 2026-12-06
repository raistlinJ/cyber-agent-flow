(() => {
    'use strict';

    const names = {analysis: 'analysis', recommendation: 'recommendation', tracking: 'tracking entry',
        artifact: 'artifact', report: 'report'};
    const enc = encodeURIComponent;
    const esc = text => String(text).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');

    function describe([type, a, b, c]) {
        switch (type) {
            case 'recommendation': return `Recommendation ${c} · ${b || a}`;
            case 'tracking': return `Generation tracking entry ${b} · ${a}`;
            case 'artifact': return `Artifact ${b} · ${a}`;
            case 'report': return `Test report ${b} · ${a}`;
            default: return `Analysis ${a}`;
        }
    }

    function checkbox(...item) {
        return `<input type="checkbox" data-bulk-item="${enc(JSON.stringify(item))}"
            aria-label="Select for deletion: ${esc(describe(item))}">`;
    }
    window.bulkDeleteCheckbox = checkbox;

    function choice(type, ...parts) {
        const label = type === 'report' ? parts.join(' · ') : 'Select ' + names[type];
        return `<label class="bulk-choice">${checkbox(type, ...parts)} ${esc(label)}</label>`;
    }
    window.bulkDeleteChoice = choice;

    async function request(url, options) {
        const res = await fetch(url, options);
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || `Request failed (HTTP ${res.status}).`);
        return result;
    }

    async function prepare([type, a, b, c, digest], signal) {
        switch (type) {
            case 'analysis': return {url: '/api/analysis/jobs/' + enc(a)};
            case 'recommendation': return {url: `/api/sessions/${enc(a)}/scaffolding/${enc(c)}` +
                (b ? '?analysis_job_id=' + enc(b) : ''), headers: {'If-Match': '"' + digest + '"'}};
            case 'tracking': return {url: `/api/sessions/${enc(a)}/artifact-generation/${enc(b)}/tracking`};
            case 'report': return {url: `/api/plugins/mcp-tools/${enc(a)}/tests/${enc(b)}`};
            case 'artifact': {
                const url = `/api/artifacts/${enc(a)}/${enc(b)}`;
                const detail = await request(a === 'mcp_tool' ? `/api/plugins/mcp-tools/${enc(b)}/files` : url, {cache: 'no-store', signal});
                if (!detail.artifact_sha256) throw new Error('Could not verify this artifact revision.');
                return {url, headers: {'If-Match': '"' + detail.artifact_sha256 + '"'}};
            }
            default: throw new Error('Unknown item type.');
        }
    }

    const effects = {
        analysis: 'Deleting an analysis also removes its checklist.',
        recommendation: 'Deleting a recommendation removes its brief from that checklist.',
        tracking: 'Removing a tracking entry keeps its generation record and files.',
        artifact: 'Deleting an artifact removes its library files and current approval or validation.',
        report: 'Deleting a report clears any tool approval that depends on it.',
    };

    const dialog = document.getElementById('bulk-delete-confirm');
    const confirmButton = dialog.querySelector('[value="delete"]');

    async function confirmSelection(entries) {
        dialog.returnValue = '';
        const list = dialog.querySelector('ul');
        list.replaceChildren(...entries.map(({item}) => {
            const li = document.createElement('li');
            li.textContent = describe(item);
            return li;
        }));
        dialog.querySelector('p').textContent = [...new Set(entries.map(e => effects[e.item[0]]))].join(' ');
        confirmButton.disabled = true;
        dialog.showModal();
        const controller = new AbortController();
        const closed = new Promise(resolve => dialog.addEventListener('close', () => {
            controller.abort();
            resolve(dialog.returnValue === 'delete');
        }, {once: true}));
        // Pin the displayed artifact revisions before allowing confirmation.
        for (const entry of entries) {
            if (!dialog.open) break;
            try { entry.request = await prepare(entry.item, controller.signal); }
            catch (error) { entry.error = error.message; }
        }
        confirmButton.disabled = false;
        return closed;
    }

    let operationActive = false;
    for (const bar of document.querySelectorAll('[data-delete-toolbar]')) {
        const root = document.getElementById(bar.dataset.deleteToolbar);
        const selectAll = bar.querySelector('input');
        const remove = bar.querySelector('button');
        const result = bar.querySelector('[role="status"]');
        const selected = new Set();
        let busy = false;

        function sync() {
            const available = new Set();
            for (const box of root.querySelectorAll('[data-bulk-item]')) {
                available.add(box.dataset.bulkItem);
                box.checked = selected.has(box.dataset.bulkItem);
                box.disabled = busy;
            }
            for (const key of selected) if (!available.has(key)) selected.delete(key);
            selectAll.checked = selected.size > 0 && selected.size === available.size;
            selectAll.indeterminate = selected.size > 0 && !selectAll.checked;
            selectAll.disabled = busy || !available.size;
            remove.disabled = busy || !selected.size;
            const label = selected.size ? `Delete selected (${selected.size})` : 'Delete selected';
            if (remove.textContent !== label) remove.textContent = label;
        }

        root.addEventListener('change', event => {
            const key = event.target.dataset.bulkItem;
            if (!key) return;
            if (event.target.checked) selected.add(key);
            else selected.delete(key);
            sync();
        });
        selectAll.addEventListener('change', () => {
            selected.clear();
            if (selectAll.checked) {
                for (const box of root.querySelectorAll('[data-bulk-item]')) selected.add(box.dataset.bulkItem);
            }
            sync();
        });
        new MutationObserver(sync).observe(root, {childList: true, subtree: true});
        sync();

        remove.addEventListener('click', async () => {
            if (!selected.size || operationActive) return;
            const entries = [...selected].map(key => ({key, item: JSON.parse(decodeURIComponent(key))}));
            entries.sort((a, b) => Number(a.item[0] === 'analysis') - Number(b.item[0] === 'analysis'));
            operationActive = busy = true;
            sync();
            try {
                if (!await confirmSelection(entries)) return;
                const failures = [];
                const changed = new Set();
                const failedChildren = new Set();
                let count = 0;
                for (const entry of entries) {
                    const [type, id, parent] = entry.item;
                    try {
                        if (entry.error) throw new Error(entry.error);
                        if (type === 'analysis' && failedChildren.has(id)) throw new Error('A selected recommendation could not be deleted.');
                        const {url, headers} = entry.request;
                        await request(url, {method: 'DELETE', headers});
                        selected.delete(entry.key);
                        changed.add(type);
                        count++;
                    } catch (error) {
                        failures.push(describe(entry.item) + ' — ' + error.message);
                        if (type === 'recommendation') failedChildren.add(parent);
                    }
                }
                result.textContent = [`Removed ${count} of ${entries.length} selected items.`, ...failures].join('\n');
                if (changed.size) document.dispatchEvent(new CustomEvent('caf-items-deleted', {detail: [...changed]}));
            } finally {
                operationActive = busy = false;
                sync();
            }
        });
    }
})();
