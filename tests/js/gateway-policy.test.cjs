const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const vm = require('node:vm');

const source = readFileSync(join(__dirname, '../../static/js/main.js'), 'utf8');

function restore(defaults, saved) {
    const context = vm.createContext({
        console, _policyDraft: { allow: ['*'], disallow: [] },
        _llmRouteGateway: '', _llmRouteGatewayAdded: false,
        LAST_SETTINGS_STORAGE_KEY: 'settings', LAST_SETTINGS_SESSION_STORAGE_KEY: 'fallback',
        localStorage: { getItem: () => saved ? JSON.stringify(saved) : null },
        sessionStorage: { getItem: () => null },
        document: { getElementById: id => id === 'cli-config-defaults' ? { textContent: JSON.stringify(defaults) } : null },
        providerSelect: { value: '', dataset: {} }, ollamaUrlInput: { value: '' },
        sslVerifyToggle: { checked: true },
        maxTurnsInput: null, toolTimeoutInput: null, kaliCommandType: null,
        toolsJsonArea: null, modelSelect: null, toolCheckboxes: [], policyEntryTypeInputs: [],
        normalizeProvider: value => value, normalizePolicy: value => value,
        updateShellSequenceDependency() {}, renderInlineToolGuideControls() {}, updatePolicyEntryEditor() {},
    });
    vm.runInContext(source.slice(source.indexOf('    function restoreLastSettings('),
        source.indexOf('    function updateShellSequenceDependency(')), context);
    vm.runInContext(source.slice(source.indexOf('    function ensureLlmGatewayExcluded('),
        source.indexOf('    policyEntryTypeInputs.forEach(input => {', source.indexOf('    function ensureLlmGatewayExcluded('))), context);
    assert.equal(context.restoreLastSettings(), true);
    return context;
}

test('First visit loads provisioned policy and remembers the managed gateway', () => {
    const context = restore({
        policyDraft: { allow: ['10.0.0.0/24'], disallow: ['192.168.80.2'] },
        llmRouteGateway: '192.168.80.2', llmRouteGatewayAdded: true,
    });
    assert.deepEqual(Array.from(context._policyDraft.disallow), ['192.168.80.2']);
    assert.equal(context._llmRouteGatewayAdded, true);
});

test('Desktop gateway changes replace managed browser exclusions and preserve custom targets', () => {
    const context = restore({ llmRouteGateway: '192.168.80.3' }, {
        policyDraft: { allow: ['10.0.0.0/24'], disallow: ['10.0.0.10', '192.168.80.2'] },
        llmRouteGateway: '192.168.80.2', llmRouteGatewayAdded: true,
    });
    assert.deepEqual(Array.from(context._policyDraft.allow), ['10.0.0.0/24']);
    assert.deepEqual(Array.from(context._policyDraft.disallow), ['10.0.0.10', '192.168.80.3']);
});

test('A gateway exclusion originally entered by the user survives a route change', () => {
    const context = restore({ llmRouteGateway: '192.168.80.3' }, {
        policyDraft: { allow: ['*'], disallow: ['192.168.80.2'] },
        llmRouteGateway: '192.168.80.2', llmRouteGatewayAdded: false,
    });
    assert.deepEqual(Array.from(context._policyDraft.disallow), ['192.168.80.2', '192.168.80.3']);
});

test('A desktop endpoint update replaces older browser connection settings', () => {
    const context = restore({
        configUpdatedAt: 200, provider: 'openai', url: 'https://new.example/v1',
        model: 'Ripple', sslVerify: true,
    }, {
        savedAt: 300, provider: 'openai', url: 'https://old.example/v1',
        model: 'Old', sslVerify: false,
    });
    assert.equal(context.ollamaUrlInput.value, 'https://new.example/v1');
    assert.equal(context.sslVerifyToggle.checked, true);
});

test('Recent browser connection settings remain selected', () => {
    const context = restore({
        configUpdatedAt: 200, provider: 'openai', url: 'https://new.example/v1',
        sslVerify: true,
    }, {
        configUpdatedAtApplied: 200, savedAt: 300, provider: 'openai', url: 'https://custom.example/v1',
        sslVerify: false,
    });
    assert.equal(context.ollamaUrlInput.value, 'https://custom.example/v1');
    assert.equal(context.sslVerifyToggle.checked, false);
});

test('Fetch reads a desktop route update in an already open tab', async () => {
    const defaultsElement = { textContent: JSON.stringify({ configUpdatedAt: 100 }) };
    const providerSelect = { value: 'openai', dataset: {} };
    const ollamaUrlInput = { value: 'https://old.example/v1' };
    const sslVerifyToggle = { checked: false };
    let providerUiUpdates = 0;
    const context = vm.createContext({
        fetch: async (path, options) => {
            assert.equal(path, '/api/config/cli-defaults');
            assert.equal(options.cache, 'no-store');
            return { ok: true, json: async () => ({
                configUpdatedAt: 200, provider: 'openai',
                url: 'https://new.example/v1', model: 'Ripple', sslVerify: true,
            }) };
        },
        document: { getElementById: () => defaultsElement },
        providerSelect, ollamaUrlInput, sslVerifyToggle,
        normalizeProvider: value => value,
        updateProviderUi: () => { providerUiUpdates += 1; },
    });
    vm.runInContext(source.slice(source.indexOf('    async function refreshCliEndpointBeforeFetch('),
        source.indexOf("    fetchBtn.addEventListener('click'", source.indexOf('    async function refreshCliEndpointBeforeFetch('))), context);
    assert.equal(await context.refreshCliEndpointBeforeFetch(), 'Ripple');
    assert.equal(ollamaUrlInput.value, 'https://new.example/v1');
    assert.equal(sslVerifyToggle.checked, true);
    assert.equal(providerUiUpdates, 1);
    assert.equal(await context.refreshCliEndpointBeforeFetch(), null);
});
