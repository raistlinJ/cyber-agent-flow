const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

function element(props = {}) {
    return {dataset: {}, listeners: {}, textContent: '',
        addEventListener(name, fn) { this.listeners[name] = fn; },
        trigger(name) { return this.listeners[name]({target: this}); },
        ...props};
}

function harness(items, fetch) {
    const boxes = items.map(item => element({dataset: {bulkItem: encodeURIComponent(JSON.stringify(item))}}));
    const all = element(), remove = element(), result = element(), accept = element();
    const root = element({querySelectorAll: () => boxes});
    const bar = element({dataset: {deleteToolbar: 'list'}, querySelector: s => ({
        input: all, button: remove, '[role="status"]': result,
    })[s]});
    let preview;
    const dialog = element({showModal() { this.open = true; }, querySelector: s => ({
        '[value="delete"]': accept, ul: {replaceChildren(...items) { preview = items.map(i => i.textContent); }}, p: {},
    })[s]});
    const document = {querySelectorAll: () => [bar], getElementById: id => id === 'list' ? root : dialog,
        createElement: () => element(), dispatchEvent() {}};
    vm.runInNewContext(readFileSync(join(__dirname, '../../static/js/bulk-delete.js'), 'utf8'), {
        document, window: {}, fetch, AbortController, CustomEvent: class {}, MutationObserver: class {observe() {}},
    });
    async function apply(answer) {
        all.checked = true;
        all.trigger('change');
        const pending = remove.trigger('click');
        await new Promise(resolve => setImmediate(resolve));
        assert.ok(dialog.open && !accept.disabled);
        dialog.returnValue = answer;
        dialog.open = false;
        dialog.trigger('close');
        await pending;
    }
    return {apply, result, boxes, preview: () => preview};
}

const json = (body, status = 200) => ({ok: status < 400, status, json: async () => body});

test('cancel sends no DELETE and duplicate library rows share one fingerprint-checked operation', async () => {
    const calls = [];
    const book = ['artifact', 'playbook', 'sample'];
    const ui = harness([book, book], async (url, options) => {
        calls.push({url, ...options});
        return json({artifact_sha256: 'revision'});
    });
    await ui.apply('cancel');
    assert.equal(calls.filter(c => c.method === 'DELETE').length, 0);
    assert.deepEqual(ui.preview(), ['Artifact sample · playbook']);
    assert.ok(ui.boxes.every(box => box.checked));
    await ui.apply('delete');
    const deletes = calls.filter(c => c.method === 'DELETE');
    assert.equal(deletes.length, 1);
    assert.equal(deletes[0].url, '/api/artifacts/playbook/sample');
    assert.equal(deletes[0].headers['If-Match'], '"revision"');
    assert.ok(ui.boxes.every(box => !box.checked));
});

test('failed brief stays selected and its parent analysis is spared while independent items complete', async () => {
    const calls = [];
    const ui = harness([['analysis', 'first'], ['recommendation', 'run', 'first', 'brief', 'old'], ['analysis', 'second']],
        async (url, options) => {
            calls.push({url, ...options});
            return url.includes('scaffolding') ? json({error: 'Brief changed.'}, 412) : json({});
        });
    await ui.apply('delete');
    assert.deepEqual(calls.map(c => c.url), ['/api/sessions/run/scaffolding/brief?analysis_job_id=first', '/api/analysis/jobs/second']);
    assert.equal(calls[0].headers['If-Match'], '"old"');
    assert.deepEqual(ui.boxes.map(box => box.checked), [true, true, false]);
    assert.match(ui.result.textContent, /Removed 1 of 3/);
    assert.match(ui.result.textContent, /Brief changed/);
});
