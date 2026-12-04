import { readFileSync } from 'node:fs';
import { stream as streamOpenAI } from '@earendil-works/pi-ai/api/openai-completions';
import { stream as streamAnthropic } from '@earendil-works/pi-ai/api/anthropic-messages';

if (process.argv[2] === '--check') process.exit(0);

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
        maxTokens: 8192,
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
    async function complete(jsonMode) {
        httpStatus = undefined;
        const events = stream(model, context, {
            apiKey: request.apiKey || 'local-inference',
            maxTokens: model.maxTokens,
            maxRetries: 0,
            onResponse: response => { httpStatus = response.status; },
            ...(jsonMode && { onPayload: payload => ({ ...payload, response_format: { type: 'json_object' } }) }),
        });
        for await (const event of events) {
            if (['thinking_start', 'text_start'].includes(event.type) && !seen.has(event.type)) {
                seen.add(event.type);
                process.stderr.write(event.type + '\n');
            }
        }
        return events.result();
    }
    let response = await complete(!anthropic);
    if (!anthropic && response.stopReason === 'error' && [400, 422].includes(httpStatus)
        && /response.format|json.object|json mode/i.test(response.errorMessage || '')) {
        response = await complete(false);
    }
    if (response.stopReason === 'error' || response.stopReason === 'aborted') {
        const detail = response.errorMessage || '';
        const status = httpStatus >= 400 ? httpStatus : detail.match(/\b(400|401|403|404|429|500|502|503)\b/)?.[1];
        throw new Error(status ? `The model endpoint returned HTTP ${status}.` : 'Could not complete the request to the model endpoint.');
    }
    if (response.stopReason === 'length') throw new Error('The model reached its output limit while writing the document.');
    const text = response.content.filter(part => part.type === 'text').map(part => part.text).join('');
    process.stdout.write(JSON.stringify({ text }));
} catch (error) {
    const allowed = /^(The model endpoint returned HTTP \d+\.|Could not complete the request to the model endpoint\.|The model reached its output limit while writing the document\.)$/;
    process.stdout.write(JSON.stringify({ error: allowed.test(error.message) ? error.message : 'Pi could not complete the model request.' }));
    process.exitCode = 1;
}
