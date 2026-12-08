import { readFileSync } from 'node:fs';
import { stream as streamOpenAI } from '@earendil-works/pi-ai/api/openai-completions';
import { stream as streamAnthropic } from '@earendil-works/pi-ai/api/anthropic-messages';

if (process.argv[2] === '--check') process.exit(0);

// Pi can flatten a fetch failure to "Connection error." Keep only a known,
// credential-free diagnosis from the original Node error.
const transportErrors = new Map([
    ['UND_ERR_CONNECT_TIMEOUT', 'The connection to the model endpoint timed out. Check the server address, port, and network route.'],
    ['ECONNREFUSED', 'The model endpoint refused the connection. Check the server port and listener.'],
    ['ENOTFOUND', 'Could not resolve the model endpoint hostname.'],
    ['EAI_AGAIN', 'DNS lookup of the model endpoint temporarily failed.'],
    ['ENETUNREACH', 'There is no network route to the model endpoint.'],
    ['EHOSTUNREACH', 'The model endpoint host is unreachable.'],
]);

try {
    const request = JSON.parse(readFileSync(0, 'utf8'));
    const anthropic = request.provider === 'claude';
    const model = {
        id: request.model,
        name: request.model,
        api: anthropic ? 'anthropic-messages' : 'openai-completions',
        provider: request.provider,
        baseUrl: request.baseUrl,
        reasoning: false,
        input: ['text'],
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
        contextWindow: 32768,
        maxTokens: request.pythonSourceOnly ? 16384 : 8192,
        compat: anthropic ? undefined : {
            supportsDeveloperRole: false,
            supportsReasoningEffort: false,
            maxTokensField: new URL(request.baseUrl).hostname === 'api.openai.com' ? 'max_completion_tokens' : 'max_tokens',
        },
    };
    const stream = anthropic ? streamAnthropic : streamOpenAI;
    const context = {
        systemPrompt: request.systemPrompt,
        messages: [{ role: 'user', content: request.prompt, timestamp: Date.now() }],
    };
    const seen = new Set();
    let httpStatus;
    let transportError;
    async function complete(format) {
        httpStatus = undefined;
        transportError = undefined;
        const events = stream(model, context, {
            apiKey: request.apiKey || 'local-inference',
            maxTokens: model.maxTokens,
            maxRetries: 0,
            fetch: async (...args) => {
                try {
                    return await fetch(...args);
                } catch (error) {
                    const cause = error.cause;
                    transportError = [cause, ...(cause?.errors ?? [])]
                        .map(item => transportErrors.get(item?.code)).find(Boolean);
                    throw error;
                }
            },
            onResponse: response => { httpStatus = response.status; },
            ...(format && { onPayload: payload => ({ ...payload, response_format: format }) }),
        });
        for await (const event of events) {
            if (['thinking_start', 'text_start'].includes(event.type) && !seen.has(event.type)) {
                seen.add(event.type);
                process.stderr.write(event.type + '\n');
            }
        }
        return events.result();
    }
    const jsonObject = { type: 'json_object' };
    const formats = anthropic || request.pythonSourceOnly ? [null] : [jsonObject, null];
    if (request.localToolBundle && !anthropic) {
        const textFile = { type: 'string' };
        const strings = { type: 'array', items: textFile };
        const check = (fields, required) => ({
            type: 'array', minItems: 1, maxItems: 10,
            items: { type: 'object', additionalProperties: false,
                required: ['name', 'args', ...required],
                properties: { name: textFile, args: strings, ...fields } },
        });
        const errors = { type: 'array', minItems: 1, items: { type: 'string', minLength: 1 } };
        formats.unshift({ type: 'json_schema', json_schema: { name: 'local_tool_bundle', schema: {
            type: 'object', required: ['summary', 'files', 'fixtures', 'valid', 'invalid'], additionalProperties: false,
            properties: {
                summary: { type: 'string', minLength: 1 },
                files: { type: 'object', required: ['tool.py', 'README.md'], additionalProperties: false,
                    properties: { 'tool.py': textFile, 'README.md': textFile } },
                fixtures: { type: 'array', minItems: 1, items: { type: 'object',
                    required: ['name', 'lines', 'final_newline'], additionalProperties: false,
                    properties: { name: textFile, lines: strings, final_newline: { type: 'boolean' } } } },
                valid: check({ stdout_json: {} }, ['stdout_json']),
                invalid: check({ exit_code: { type: 'integer', minimum: 1, maximum: 255 },
                    stderr_contains: errors }, ['exit_code', 'stderr_contains']),
            },
        } } });
    }
    let response;
    for (const format of formats) {
        response = await complete(format);
        if (response.stopReason !== 'error' || !/response.format|json[._ ](?:object|schema|mode)/i.test(response.errorMessage || '')
            || ![400, 422].includes(httpStatus ?? Number(response.errorMessage?.match(/^\s*(400|422)\b/)?.[1]))) break;
    }
    if (response.stopReason === 'error' || response.stopReason === 'aborted') {
        if (transportError) throw new Error(transportError);
        const detail = response.errorMessage || '';
        const status = httpStatus >= 400 ? httpStatus : detail.match(/\b(400|401|403|404|429|500|502|503)\b/)?.[1];
        throw new Error(status ? `The model endpoint returned HTTP ${status}.` : 'Could not complete the request to the model endpoint.');
    }
    if (response.stopReason === 'length') throw new Error('The model reached its output limit while writing the document.');
    const text = response.content.filter(part => part.type === 'text').map(part => part.text).join('');
    process.stdout.write(JSON.stringify({ text }));
} catch (error) {
    const allowed = /^(The model endpoint returned HTTP \d+\.|Could not complete the request to the model endpoint\.|The model reached its output limit while writing the document\.)$/;
    const safe = allowed.test(error.message) || [...transportErrors.values()].includes(error.message);
    process.stdout.write(JSON.stringify({ error: safe ? error.message : 'Pi could not complete the model request.' }));
    process.exitCode = 1;
}
