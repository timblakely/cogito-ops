import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const pluginRoot = process.env.LEAD_DEFAULTS_ROOT;
assert.ok(pluginRoot, 'Set LEAD_DEFAULTS_ROOT to the lead-defaults plugin directory');
const agentRoot = process.env.PASEO_AGENT_ROOT;
assert.ok(agentRoot, 'Set PASEO_AGENT_ROOT to the installed Paseo server agent directory');
const serverDir = path.dirname(agentRoot);

const { compileDirectoryPlugin } = await import(pathToFileURL(
  path.join(serverDir, 'plugins/compiler-build.js'),
));
const lifecycle = await import(pathToFileURL(path.join(serverDir, 'plugins/lifecycle/index.js')));

const daemonVersion = JSON.parse(
  await readFile(path.join(path.resolve(agentRoot, '../../../..'), 'package.json'), 'utf8'),
).version;

const PERSONA = 'You are the Lead. Delegate routine work with create_agent.';
const PROFILES = [
  {
    id: 'lead',
    name: 'Lead',
    provider: 'opencode',
    model: 'cogito-sub/gpt-6.1-sol',
    modeId: 'build',
    thinkingOptionId: 'high',
    options: { auto_accept: true },
    systemPrompt: PERSONA,
  },
  {
    id: 'worker',
    name: 'Worker',
    provider: 'opencode-worker',
    model: 'cogito/flashnext-deleuze',
    thinkingOptionId: 'xhigh',
    systemPrompt: '',
  },
];
const PROVIDERS = {
  opencode: { enabled: true },
  'opencode-worker': { extends: 'opencode', enabled: true },
};

function paseoWith(profiles) {
  return {
    config: {
      get: async () => ({
        requestId: 'r',
        config: { agentProfiles: profiles, providers: PROVIDERS },
      }),
    },
  };
}

function evaluateBundle(bundle) {
  const factory = new Function(`return ${bundle};`)();
  return factory((specifier) => {
    throw new Error(`compiled plugin required an unexpected module: ${specifier}`);
  });
}

async function registerPlugin(bundle) {
  const contributed = [];
  const server = {
    addHook(name, handler) {
      const entry = { name, handler };
      contributed.push(entry);
      return () => {
        const index = contributed.indexOf(entry);
        if (index >= 0) contributed.splice(index, 1);
      };
    },
  };
  const cleanup = evaluateBundle(bundle).default(server);
  assert.equal(typeof cleanup, 'function', 'the contribution returns a cleanup');
  return contributed;
}

function hookOf(contributed, name) {
  const registered = contributed.filter((entry) => entry.name === name);
  assert.equal(registered.length, 1, `expected exactly one ${name} hook`);
  return registered[0].handler;
}

const compiled = await compileDirectoryPlugin(pluginRoot, daemonVersion);

test('the daemon compiler builds a server-only bundle for this plugin', () => {
  assert.equal(compiled.manifest.id, 'lead-defaults');
  assert.equal(compiled.clientBundle, null);
  assert.ok(compiled.serverBundle.includes('agent.create.before'));
});

test('the compiled plugin registers the creation hook', async () => {
  const contributed = await registerPlugin(compiled.serverBundle);
  assert.deepEqual(contributed.map((entry) => entry.name), ['agent.create.before']);
});

test('the compiled plugin fills a fresh lead launch', async () => {
  const hook = hookOf(await registerPlugin(compiled.serverBundle), 'agent.create.before');
  const request = { config: { provider: 'opencode', cwd: '/workspace/cogito' }, metadata: {} };
  const result = await hook(
    { request: structuredClone(request) },
    { paseo: paseoWith(PROFILES), signal: new AbortController().signal },
  );
  assert.equal(result.config.systemPrompt, PERSONA);
  assert.equal(result.config.model, 'cogito-sub/gpt-6.1-sol');
  assert.equal(result.config.thinkingOptionId, 'high');
  assert.deepEqual(result.config.providerOptions, { auto_accept: true });
  assert.deepEqual(result.metadata, {});
  lifecycle.validateBeforeRequest('agent.create.before', result);
});

test('the compiled plugin leaves a worker launch alone', async () => {
  const hook = hookOf(await registerPlugin(compiled.serverBundle), 'agent.create.before');
  const request = { config: { provider: 'opencode-worker', cwd: '/workspace/cogito' }, metadata: {} };
  const result = await hook(
    { request: structuredClone(request) },
    { paseo: paseoWith(PROFILES), signal: new AbortController().signal },
  );
  assert.equal(result, undefined);
  assert.ok(!JSON.stringify(request).includes(PERSONA));
});

test('the compiled plugin leaves an explicitly selected profile alone', async () => {
  const hook = hookOf(await registerPlugin(compiled.serverBundle), 'agent.create.before');
  const selected = {
    provider: 'opencode',
    cwd: '/workspace/cogito',
    model: 'cogito-sub/gpt-6.1-sol',
    modeId: 'build',
    thinkingOptionId: 'high',
    providerOptions: { auto_accept: true },
    systemPrompt: PERSONA,
  };
  const request = { config: structuredClone(selected), metadata: {} };
  const result = await hook(
    { request },
    { paseo: paseoWith(PROFILES), signal: new AbortController().signal },
  );
  assert.equal(result, undefined);
  assert.deepEqual(request.config, selected);
});

test('the compiled plugin leaves an explicit non-Lead model and GenUI context alone', async () => {
  const hook = hookOf(await registerPlugin(compiled.serverBundle), 'agent.create.before');
  const prompt = '[paseo-plugin-genui]\n\n# Inline UI reference';
  const request = {
    config: {
      provider: 'opencode',
      cwd: '/workspace/cogito',
      model: 'cogito/mistral-5-nano-deleuze',
      systemPrompt: prompt,
    },
    metadata: {},
  };
  const result = await hook(
    { request: structuredClone(request) },
    { paseo: paseoWith(PROFILES), signal: new AbortController().signal },
  );
  assert.equal(result, undefined);
  assert.equal(request.config.systemPrompt, prompt);
  assert.ok(!request.config.systemPrompt.includes(PERSONA));
});

test('the compiled plugin cannot fail a launch when the config read fails', async () => {
  const hook = hookOf(await registerPlugin(compiled.serverBundle), 'agent.create.before');
  const request = { config: { provider: 'opencode', cwd: '/workspace/cogito' }, metadata: {} };
  const failing = { config: { get: async () => { throw new Error('config unavailable'); } } };
  const result = await hook(
    { request: structuredClone(request) },
    { paseo: failing, signal: new AbortController().signal },
  );
  assert.equal(result, undefined);
});

const genuiRoot = process.env.GENUI_PACKAGE_ROOT;
assert.ok(genuiRoot, 'Set GENUI_PACKAGE_ROOT to the installed paseo-plugin-genui directory');
const genuiSource = await readFile(path.join(genuiRoot, 'index.server.ts'), 'utf8');
const genuiHookStart = genuiSource.indexOf('  server.before("agent.create",');
const genuiHookTail = genuiSource.slice(genuiHookStart + 1);
const genuiHookEnd = genuiHookTail.search(/\n  server\./);
assert.ok(genuiHookStart > 0 && genuiHookEnd > 0,
  'the installed GenUI plugin no longer shapes create requests as this chain test models');
const genuiHookSource = genuiHookTail.slice(1, genuiHookEnd);

const persistence = await import(pathToFileURL(path.join(serverDir, 'persistence-hooks.js')));

const GENUI_MARKER = '[paseo-plugin-genui]';
const GENUI_BLOCK = `${GENUI_MARKER}\n\n# Inline UI reference\nWrite `+ '```ui' + ` blocks in your reply.`;
const CWD = '/workspace/cogito';

function installedGenuiCreateHook() {
  let callback;
  const server = {
    before: (_, handler) => {
      callback = handler;
    },
  };
  const settings = {
    read: async () => ({
      status: 'ready',
      values: { autoInstructions: true, webLookups: false, extraFolders: '' },
    }),
  };
  new Function(
    'server', 'settings', 'GENUI_MARKER', 'buildFullInstructions', 'parseFolders',
    genuiHookSource,
  )(server, settings, GENUI_MARKER, () => GENUI_BLOCK, () => []);
  assert.equal(typeof callback, 'function', 'the installed GenUI create hook was not built');
  return callback;
}

async function runCreateChain(order, config) {
  const handlers = new lifecycle.PluginHookHandlers(() => {}, null);
  const ours = hookOf(await registerPlugin(compiled.serverBundle), 'agent.create.before');
  const genui = installedGenuiCreateHook();
  const entries = order === 'lead-defaults first'
    ? [[ours, 'agent.create.before'], [genui, 'agent.create']]
    : [[genui, 'agent.create'], [ours, 'agent.create.before']];
  for (const [handler, name] of entries) {
    if (name === 'agent.create') handlers.before(name, handler);
    else handlers.addHook(name, handler);
  }
  const logs = [];
  const original = console.log;
  console.log = (...args) => { logs.push(args.join(' ')); };
  try {
    const composed = await handlers.invoke('chain-test', 'agent.create.before', {
      config: { provider: 'opencode', cwd: CWD, model: 'cogito-sub/gpt-6.1-sol', ...config },
      metadata: {},
    }, paseoWith(PROFILES));
    return { composed, logs };
  } finally {
    console.log = original;
  }
}

for (const order of ['genui first', 'lead-defaults first']) {
  test(`the installed GenUI hook and this plugin leave one Lead prompt (${order})`, async () => {
    const { composed } = await runCreateChain(order, {});
    assert.equal(composed.config.systemPrompt, `${PERSONA}\n\n${GENUI_BLOCK}`);
    assert.equal(composed.config.systemPrompt.split(PERSONA).length - 1, 1);
    assert.equal(composed.config.systemPrompt.split(GENUI_BLOCK).length - 1, 1);
    assert.equal(composed.config.model, 'cogito-sub/gpt-6.1-sol');
    assert.equal(composed.config.thinkingOptionId, 'high');
    assert.deepEqual(composed.config.providerOptions, { auto_accept: true });
  });
}

test('the plugin reports the prompt decision without printing prompt text', async () => {
  const { composed, logs } = await runCreateChain('genui first', {});
  assert.ok(composed.config.systemPrompt.startsWith(PERSONA));
  const line = logs.find((entry) => entry.includes('[lead-defaults]'));
  assert.ok(line, 'the plugin logged no decision for a lead launch');
  assert.match(line, /prompt=prepended-to-appended-context/);
  assert.ok(!line.includes(PERSONA), 'the audit line printed the Lead prompt');
  assert.ok(!line.includes(GENUI_BLOCK), 'the audit line printed the appended context');
  assert.match(line, new RegExp(`promptLength=${composed.config.systemPrompt.length}`));
});

test('the daemon record and a reopened lane keep exactly one Lead prompt', async () => {
  const { composed } = await runCreateChain('genui first', {});
  const launched = persistence.buildSessionConfig(
    { provider: 'opencode', cwd: CWD, config: composed.config },
    { validProviders: ['opencode'] },
  );
  assert.equal(launched.systemPrompt, composed.config.systemPrompt);
  const reopened = await runCreateChain('genui first', { systemPrompt: launched.systemPrompt });
  assert.equal(reopened.composed.config.systemPrompt, launched.systemPrompt);
  assert.equal(reopened.composed.config.systemPrompt.split(PERSONA).length - 1, 1);
});

test('a caller prompt survives the installed plugin chain', async () => {
  const custom = 'Only edit files under docs/.';
  const { composed, logs } = await runCreateChain('genui first', { systemPrompt: custom });
  assert.equal(composed.config.systemPrompt, `${custom}\n\n${GENUI_BLOCK}`);
  assert.ok(!composed.config.systemPrompt.includes(PERSONA));
  const line = logs.find((entry) => entry.includes('[lead-defaults]'));
  assert.ok(line, 'the plugin logged no decision for a lead launch');
  assert.match(line, /prompt=kept-explicit-prompt/);
  assert.ok(!line.includes(custom), 'the audit line printed the caller prompt');
});

test('the worker provider never receives the Lead prompt through the chain', async () => {
  const handlers = new lifecycle.PluginHookHandlers(() => {}, null);
  handlers.before('agent.create', installedGenuiCreateHook());
  handlers.addHook('agent.create.before',
    hookOf(await registerPlugin(compiled.serverBundle), 'agent.create.before'));
  const composed = await handlers.invoke('chain-test', 'agent.create.before', {
    config: { provider: 'opencode-worker', cwd: CWD, model: 'cogito/flashnext-deleuze' },
    metadata: {},
  }, paseoWith(PROFILES));
  assert.equal(composed.config.systemPrompt, GENUI_BLOCK);
  assert.ok(!composed.config.systemPrompt.includes(PERSONA));
});
