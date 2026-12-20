import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const pluginRoot = process.env.LEAD_DEFAULTS_ROOT;
assert.ok(pluginRoot, 'Set LEAD_DEFAULTS_ROOT to the lead-defaults plugin directory');
const agentRoot = process.env.PASEO_AGENT_ROOT;
assert.ok(agentRoot, 'Set PASEO_AGENT_ROOT to the installed Paseo server agent directory');
const serverRoot = path.resolve(agentRoot, '../../../..');

const logic = await import(pathToFileURL(path.join(pluginRoot, 'shared/lead-defaults.js')));
const compose = await import(pathToFileURL(path.join(agentRoot, 'system-prompt.js')));
const configurationValidator = await import(pathToFileURL(
  path.join(agentRoot, 'agent-configuration-validator.js'),
));
const controls = await import(pathToFileURL(path.join(agentRoot, 'option-controls.js')));
const lifecycle = await import(pathToFileURL(
  path.join(path.dirname(agentRoot), 'plugins/lifecycle/index.js'),
));
const { readPluginManifest } = await import(pathToFileURL(
  path.join(path.dirname(agentRoot), 'plugins/manifest.js'),
));
const { assertPluginCompatibility } = await import(pathToFileURL(path.join(
  path.dirname(serverRoot), 'protocol/dist/plugin-requirements.js',
)));
const daemonVersion = JSON.parse(
  await readFile(path.join(serverRoot, 'package.json'), 'utf8'),
).version;

const PERSONA = 'You are the Lead. Delegate routine work with create_agent.';
const APPENDED_CONTEXT = [
  '[paseo-plugin-genui]',
  '',
  '# Inline UI reference',
  'Render charts, plans and forms inline.',
].join('\n');
const CWD = '/workspace/cogito';
const PROVIDERS = {
  opencode: { enabled: true },
  'opencode-worker': { extends: 'opencode', enabled: true },
};

const LEAD_PROFILE = {
  id: 'lead',
  name: 'Lead',
  provider: 'opencode',
  model: 'cogito-sub/gpt-6.1-sol',
  modeId: 'build',
  thinkingOptionId: 'high',
  options: { auto_accept: true },
  notes: 'Orchestration guidance.',
  systemPrompt: PERSONA,
};

const WORKER_PROFILE = {
  id: 'worker',
  name: 'Worker',
  provider: 'opencode-worker',
  model: 'cogito/flashnext-deleuze',
  modeId: 'build',
  thinkingOptionId: 'xhigh',
  options: { auto_accept: true },
  notes: 'Gateway guidance.',
  systemPrompt: '',
};

const PROFILES = [LEAD_PROFILE, WORKER_PROFILE];

const CATALOGUE = {
  modes: [{ id: 'build' }],
  models: [
    {
      id: 'cogito-sub/gpt-6.1-sol',
      isDefault: true,
      thinkingOptions: [
        { id: 'low' },
        { id: 'medium' },
        { id: 'high', isDefault: true },
        { id: 'xhigh' },
        { id: 'max' },
      ],
    },
    {
      id: 'cogito/flashnext-deleuze',
      thinkingOptions: [{ id: 'minimal' }, { id: 'low' }, { id: 'medium' }, { id: 'xhigh' }],
    },
    {
      id: 'cogito/glimmer-1.5-iggy',
      thinkingOptions: [
        { id: 'none' },
        { id: 'minimal' },
        { id: 'low' },
        { id: 'medium' },
        { id: 'high' },
        { id: 'xhigh' },
      ],
    },
    { id: 'cogito/heretic-deleuze' },
  ],
};

function daemonIssues(config) {
  return configurationValidator.validateAgentConfigurationAgainstProvider({
    input: config,
    provider: CATALOGUE,
  });
}

function paseoWith(profiles, providers = PROVIDERS) {
  const wire = profiles === undefined ? {} : { agentProfiles: profiles };
  const config = providers === undefined ? wire : { ...wire, providers };
  return { config: { get: async () => ({ requestId: 'r', config }) } };
}

function requestWith(config, provider = 'opencode') {
  return { config: controls.exposeFeatureValuesToHook({ provider, cwd: CWD, ...config }), metadata: {} };
}

async function apply(config, paseo = paseoWith(PROFILES), requestOptions = {}, provider) {
  const request = requestWith(config, provider);
  return { outcome: await logic.applyLeadProfileToRequest(request, paseo, requestOptions), request };
}

function fold(returned, sent) {
  return controls.foldHookFeatureValues({ returned, sent, convert: (values) => values });
}

test('a fresh session on the lead provider starts from the saved Lead profile', async () => {
  const { outcome, request } = await apply({});
  assert.deepEqual(outcome.applied,
    ['model', 'modeId', 'thinkingOptionId', 'providerOptions', 'systemPrompt']);
  assert.equal(outcome.profileId, 'lead');
  assert.deepEqual(outcome.request.config, {
    provider: 'opencode',
    cwd: CWD,
    model: 'cogito-sub/gpt-6.1-sol',
    modeId: 'build',
    thinkingOptionId: 'high',
    providerOptions: { auto_accept: true },
    systemPrompt: PERSONA,
  });
  assert.deepEqual(request.config.systemPrompt, undefined, 'the caller request is not mutated');
});

test('an explicitly selected Lead profile is applied once', async () => {
  const { outcome } = await apply({
    model: LEAD_PROFILE.model,
    modeId: LEAD_PROFILE.modeId,
    thinkingOptionId: LEAD_PROFILE.thinkingOptionId,
    providerOptions: { auto_accept: true },
    systemPrompt: PERSONA,
  });
  assert.deepEqual(outcome.applied, []);
  assert.equal(outcome.request.config.systemPrompt.split(PERSONA).length, 2);
});

test('a caller-supplied prompt is preserved byte for byte', async () => {
  const custom = '  Custom prompt\nwith\ttabs and a trailing space   ';
  const { outcome } = await apply({ systemPrompt: custom, model: LEAD_PROFILE.model });
  assert.equal(outcome.request.config.systemPrompt, custom);
  assert.equal(outcome.request.config.model, LEAD_PROFILE.model);
  assert.deepEqual(outcome.applied, ['modeId', 'thinkingOptionId', 'providerOptions']);
});

test('an explicit non-Lead model does not inherit Lead defaults', async () => {
  const { outcome } = await apply({ model: 'cogito/flashnext-deleuze' });
  assert.equal(outcome.request.config.model, 'cogito/flashnext-deleuze');
  assert.equal('thinkingOptionId' in outcome.request.config, false,
    'a thinking option of another model was inherited');
  assert.equal('systemPrompt' in outcome.request.config, false);
  assert.deepEqual(outcome.applied, []);
  assert.equal(outcome.prompt, 'explicit-non-lead-model');
});

test('an explicit non-Lead model keeps GenUI-only context without a Lead prompt', async () => {
  const { outcome } = await apply({
    model: 'cogito/mistral-5-nano-deleuze',
    systemPrompt: APPENDED_CONTEXT,
  });
  assert.equal(outcome.request.config.systemPrompt, APPENDED_CONTEXT);
  assert.deepEqual(outcome.applied, []);
  assert.equal(outcome.prompt, 'explicit-non-lead-model');
  assert.ok(!outcome.request.config.systemPrompt.includes(PERSONA));
});

test('an explicit Lead model with no thinking takes the profile thinking option', async () => {
  const { outcome } = await apply({ model: LEAD_PROFILE.model });
  assert.equal(outcome.request.config.thinkingOptionId, 'high');
  assert.ok(outcome.applied.includes('thinkingOptionId'));
});

test('a profile with no model never dictates a thinking option', async () => {
  const modelless = { ...LEAD_PROFILE, model: '' };
  const { outcome } = await apply({}, paseoWith([modelless, WORKER_PROFILE]));
  assert.equal('thinkingOptionId' in outcome.request.config, false);
  assert.deepEqual(outcome.applied, ['modeId', 'providerOptions', 'systemPrompt']);
});

for (const choice of [
  {},
  { model: LEAD_PROFILE.model },
  { model: 'cogito/flashnext-deleuze' },
  { model: 'cogito/glimmer-1.5-iggy' },
]) {
  test(`the daemon validator accepts what the plugin returns for ${JSON.stringify(choice)}`, async () => {
    const { outcome } = await apply(choice);
    assert.deepEqual(daemonIssues(outcome.request.config), []);
  });
}

test('an explicit thinking option is kept even when the chosen model lacks it', async () => {
  const { outcome } = await apply({ model: 'cogito/heretic-deleuze', thinkingOptionId: 'xhigh' });
  assert.equal(outcome.request.config.thinkingOptionId, 'xhigh');
  assert.ok(!outcome.applied.includes('thinkingOptionId'));
});

test('inheriting the Lead thinking option onto another model is what the daemon rejects', async () => {
  const inherited = {
    provider: 'opencode',
    cwd: CWD,
    model: 'cogito/flashnext-deleuze',
    thinkingOptionId: LEAD_PROFILE.thinkingOptionId,
  };
  const issues = daemonIssues(inherited);
  assert.equal(issues.length, 1);
  assert.deepEqual(issues[0].path, ['thinkingOptionId']);
  const { outcome } = await apply({ model: 'cogito/flashnext-deleuze' });
  assert.deepEqual(daemonIssues(outcome.request.config), []);
});

test('explicit controls win over the Lead bundle', async () => {
  const { outcome } = await apply({
    model: 'cogito/inkling-deleuze',
    thinkingOptionId: 'minimal',
    providerOptions: { sandbox_mode: 'read-only' },
  });
  assert.equal(outcome.request.config.model, 'cogito/inkling-deleuze');
  assert.equal(outcome.request.config.thinkingOptionId, 'minimal');
  assert.deepEqual(outcome.request.config.providerOptions, { sandbox_mode: 'read-only' });
  assert.equal('systemPrompt' in outcome.request.config, false);
  assert.deepEqual(outcome.applied, []);
});

for (const provider of ['opencode-worker', 'opencode-worker-fast', 'opencode-lead-lite']) {
  test(`the ${provider} provider is never given the Lead mandate`, async () => {
    const lead = await apply({});
    const worker = await apply({}, paseoWith(PROFILES), {}, provider);
    assert.ok(lead.outcome.applied.length > 0, 'the same fixture does apply to the lead provider');
    assert.deepEqual(worker.outcome.applied, []);
    assert.equal(worker.outcome.profileId, null);
    assert.deepEqual(worker.outcome.request.config, worker.request.config);
    const wire = JSON.stringify(worker.outcome.request);
    for (const forbidden of [PERSONA, 'Delegate', 'create_agent', 'systemPrompt']) {
      assert.ok(!wire.includes(forbidden), `${forbidden} reached a ${provider} launch`);
    }
  });
}

test('a profile that names a derived provider is never a default source', async () => {
  const workerPersona = { ...WORKER_PROFILE, systemPrompt: 'Delegate with create_agent.' };
  const { outcome } = await apply({}, paseoWith([LEAD_PROFILE, workerPersona]), {}, 'opencode-worker');
  assert.deepEqual(outcome.applied, []);
  assert.equal(outcome.profileId, null);
});

test('the preferred Neon Lead profile wins among several lead-provider profiles', async () => {
  const rival = { ...LEAD_PROFILE, id: 'other-lead', systemPrompt: 'Rival persona.' };
  const preferred = { ...LEAD_PROFILE, id: 'lead-neon' };
  const { outcome } = await apply({}, paseoWith([rival, preferred]));
  assert.equal(outcome.profileId, 'lead-neon');
  assert.equal(outcome.request.config.systemPrompt, PERSONA);
});

test('a renamed sole opencode profile is not a lead default', async () => {
  const renamed = { ...LEAD_PROFILE, id: 'orchestrator' };
  const { outcome } = await apply({}, paseoWith([renamed, WORKER_PROFILE]));
  assert.equal(outcome.profileId, null);
  assert.deepEqual(outcome.applied, []);
});

test('a renamed profile on a derived provider applies nothing', async () => {
  const renamed = { ...WORKER_PROFILE, id: 'orchestrator', systemPrompt: PERSONA };
  const { outcome } = await apply({}, paseoWith([renamed]), {}, 'opencode-worker');
  assert.deepEqual(outcome.applied, []);
});

test('the renamed-profile fallback stays bounded to the intended root provider', async () => {
  const renamed = { ...LEAD_PROFILE, id: 'orchestrator', provider: 'antigravity' };
  const providers = { ...PROVIDERS, antigravity: { enabled: true } };

  const declared = await apply({}, paseoWith([renamed, WORKER_PROFILE], providers), {}, 'antigravity');
  assert.equal(declared.outcome.profileId, 'orchestrator');

  const undeclared = await apply({}, paseoWith([renamed], providers), {}, 'antigravity');
  assert.equal(undeclared.outcome.profileId, 'orchestrator');

  const opencodeRenamed = { ...LEAD_PROFILE, id: 'orchestrator' };
  const derivedRoot = await apply({}, paseoWith([opencodeRenamed], { opencode: { extends: 'claude' } }), {}, 'opencode');
  assert.deepEqual(derivedRoot.outcome.applied, []);
  assert.equal(derivedRoot.outcome.profileId, null);

  const forkedRoot = await apply(
    {},
    paseoWith([{ ...LEAD_PROFILE, id: 'orchestrator', provider: 'cogito-lead' }], { 'cogito-lead': {} }),
    {},
    'cogito-lead',
  );
  assert.deepEqual(forkedRoot.outcome.applied, []);
  assert.equal(forkedRoot.outcome.profileId, null);
});

test('a sole profile on an unrelated root provider is not a default', async () => {
  const unrelated = { ...LEAD_PROFILE, provider: 'codex' };
  const { outcome } = await apply(
    {},
    paseoWith([unrelated], { codex: { enabled: true } }),
    {},
    'codex',
  );
  assert.deepEqual(outcome.applied, []);
  assert.equal(outcome.profileId, null);
  assert.ok(!JSON.stringify(outcome.request).includes(PERSONA));
});

test('a lead id pointed at the worker provider reaches neither provider', async () => {
  const misplaced = { ...LEAD_PROFILE, provider: 'opencode-worker' };
  const worker = await apply({}, paseoWith([misplaced, WORKER_PROFILE]), {}, 'opencode-worker');
  assert.deepEqual(worker.outcome.applied, []);
  assert.equal(worker.outcome.profileId, null);
  assert.ok(!JSON.stringify(worker.outcome.request).includes(PERSONA),
    'the mandate reached a worker launch through a mispointed lead id');

  const lead = await apply({}, paseoWith([misplaced, WORKER_PROFILE]));
  assert.deepEqual(lead.outcome.applied, []);
  assert.equal(lead.outcome.profileId, null);
});

test('a lead id on a derived descendant provider applies nothing', async () => {
  const descendant = 'opencode-worker-fast';
  const misplaced = { ...LEAD_PROFILE, provider: descendant };
  const { outcome } = await apply(
    {},
    paseoWith([misplaced], { ...PROVIDERS, [descendant]: { extends: 'opencode-worker' } }),
    {},
    descendant,
  );
  assert.deepEqual(outcome.applied, []);
  assert.equal(outcome.profileId, null);
});

test('an ambiguous lead-provider set applies nothing', async () => {
  const first = { ...LEAD_PROFILE, id: 'orchestrator' };
  const second = { ...LEAD_PROFILE, id: 'director', model: 'cogito/glimmer-1.5-iggy' };
  const { outcome } = await apply({}, paseoWith([first, second, WORKER_PROFILE]));
  assert.deepEqual(outcome.applied, []);
  assert.equal(outcome.profileId, null);
});

for (const label of ['absent', 'empty', 'worker only']) {
  test(`a ${label} profile list applies nothing`, async () => {
    const profiles = label === 'absent' ? undefined
      : label === 'empty' ? [] : [WORKER_PROFILE];
    const { outcome } = await apply({}, paseoWith(profiles));
    assert.deepEqual(outcome.applied, []);
    assert.equal(outcome.request.config.systemPrompt, undefined);
  });
}

test('a stale profile without a prompt still supplies the launch controls', async () => {
  const stale = { ...LEAD_PROFILE, systemPrompt: '   ' };
  const { outcome } = await apply({}, paseoWith([stale, WORKER_PROFILE]));
  assert.deepEqual(outcome.applied, ['model', 'modeId', 'thinkingOptionId', 'providerOptions']);
  assert.equal('systemPrompt' in outcome.request.config, false);
});

test('legacy feature values are left alone', async () => {
  const { outcome } = await apply({ featureValues: { sandbox_mode: 'workspace-write' } });
  assert.deepEqual(outcome.request.config.featureValues, { sandbox_mode: 'workspace-write' });
  assert.equal('providerOptions' in outcome.request.config, false);
  assert.ok(outcome.applied.includes('systemPrompt'));
});

test('a failing config read leaves the launch untouched', async () => {
  const paseo = { config: { get: async () => { throw new Error('daemon busy'); } } };
  const { outcome } = await apply({}, paseo);
  assert.deepEqual(outcome.applied, []);
  assert.deepEqual(outcome.request.config, requestWith({}).config);
});

test('a hung config read cannot stall session creation', async () => {
  const paseo = { config: { get: () => new Promise(() => {}) } };
  const started = process.hrtime.bigint();
  const { outcome } = await apply({}, paseo, { timeoutMs: 25 });
  const elapsedMs = Number(process.hrtime.bigint() - started) / 1e6;
  assert.deepEqual(outcome.applied, []);
  assert.ok(elapsedMs < 1000, `the read held creation for ${elapsedMs}ms`);
});

test('profile edits reach the next launch without a restart', async () => {
  const edited = { ...LEAD_PROFILE, systemPrompt: `${PERSONA}\nEdited by the operator.` };
  const first = await apply({}, paseoWith(PROFILES));
  const second = await apply({}, paseoWith([edited, WORKER_PROFILE]));
  assert.equal(first.outcome.request.config.systemPrompt, PERSONA);
  assert.equal(second.outcome.request.config.systemPrompt, edited.systemPrompt);
});

test('the config-file shape is read as well as the wire shape', async () => {
  const shapes = [
    { agentProfiles: PROFILES, providers: PROVIDERS },
    { daemon: { agentProfiles: PROFILES }, agents: { providers: PROVIDERS } },
    { daemon: { agentProfiles: PROFILES }, agentProfiles: PROFILES, providers: PROVIDERS },
  ];
  for (const [index, config] of shapes.entries()) {
    const paseo = { config: { get: async () => ({ requestId: 'r', config }) } };
    const { outcome } = await apply({}, paseo);
    assert.equal(outcome.profileId, 'lead', `shape ${index}`);
    assert.equal(outcome.request.config.systemPrompt, PERSONA, `shape ${index}`);
    assert.equal(outcome.request.config.model, 'cogito-sub/gpt-6.1-sol', `shape ${index}`);
  }
});

test('the daemon composes the Lead prompt before plugin additions', async () => {
  const { outcome } = await apply({});
  const composed = compose.composeAgentSystemPrompt({
    ...outcome.request.config,
    pluginAppendSystemPrompt: ['[paseo-plugin-genui] inline ui reference'],
  });
  assert.ok(composed.startsWith(PERSONA));
  assert.ok(composed.includes('[paseo-plugin-genui]'));
  assert.equal(composed.split(PERSONA).length, 2);

  const reopened = await logic.applyLeadProfileToRequest(outcome.request, paseoWith(PROFILES));
  assert.deepEqual(reopened.applied, []);
  assert.equal(
    compose.composeAgentSystemPrompt({
      ...reopened.request.config,
      pluginAppendSystemPrompt: ['[paseo-plugin-genui] inline ui reference'],
    }),
    composed,
  );
});

test('the option compatibility fold keeps Lead options for a fresh session', async () => {
  const request = requestWith({});
  const outcome = await logic.applyLeadProfileToRequest(request, paseoWith(PROFILES));
  const folded = fold(outcome.request.config, request.config);
  assert.deepEqual(folded.providerOptions, { auto_accept: true });
  assert.equal(folded.systemPrompt, PERSONA);
});

test('the option compatibility fold keeps an explicit option choice', async () => {
  const request = requestWith({ providerOptions: { auto_accept: false } });
  const outcome = await logic.applyLeadProfileToRequest(request, paseoWith(PROFILES));
  assert.deepEqual(request.config.featureValues, { auto_accept: false });
  const folded = fold(outcome.request.config, request.config);
  assert.deepEqual(folded.providerOptions, { auto_accept: false });
});

test('the applied request satisfies the daemon hook schema', async () => {
  const { outcome } = await apply({});
  const validated = lifecycle.validateBeforeRequest('agent.create.before', outcome.request);
  assert.deepEqual(validated, outcome.request);
});

test('appended plugin context takes the Lead mandate at the front', async () => {
  const { outcome } = await apply({ systemPrompt: APPENDED_CONTEXT, model: LEAD_PROFILE.model });
  assert.equal(outcome.request.config.systemPrompt, `${PERSONA}\n\n${APPENDED_CONTEXT}`);
  assert.equal(outcome.prompt, 'prepended-to-appended-context');
  assert.ok(outcome.applied.includes('systemPrompt'));
  assert.deepEqual(daemonIssues(outcome.request.config), []);
});

test('indented appended plugin context is still recognised', async () => {
  const { outcome } = await apply({ systemPrompt: `\n${APPENDED_CONTEXT}` });
  assert.equal(outcome.request.config.systemPrompt, `${PERSONA}\n\n\n${APPENDED_CONTEXT}`);
  assert.equal(outcome.prompt, 'prepended-to-appended-context');
});

test('a prompt that only mentions the marker keeps its own wording', async () => {
  const custom = `Document the ${'marker'} [paseo-plugin-genui] in the README.`;
  const { outcome } = await apply({ systemPrompt: custom, model: LEAD_PROFILE.model });
  assert.equal(outcome.request.config.systemPrompt, custom);
  assert.equal(outcome.prompt, 'kept-explicit-prompt');
});

test('an already composed Lead prompt is never duplicated', async () => {
  const composed = `${PERSONA}\n\n${APPENDED_CONTEXT}`;
  const { outcome } = await apply({ systemPrompt: composed, model: LEAD_PROFILE.model });
  assert.equal(outcome.request.config.systemPrompt, composed);
  assert.equal(outcome.prompt, 'already-present');
  assert.ok(!outcome.applied.includes('systemPrompt'));
});

test('a profile with no prompt never rewrites appended context', async () => {
  const silent = { ...LEAD_PROFILE, systemPrompt: '' };
  const { outcome } = await apply({ systemPrompt: APPENDED_CONTEXT }, paseoWith([silent, WORKER_PROFILE]));
  assert.equal(outcome.request.config.systemPrompt, APPENDED_CONTEXT);
  assert.equal(outcome.prompt, 'profile-has-no-prompt');
});

test('the append decision stays conservative without known markers', () => {
  assert.equal(logic.composeLeadPrompt(APPENDED_CONTEXT, PERSONA, []).reason, 'kept-explicit-prompt');
  assert.equal(logic.composeLeadPrompt(APPENDED_CONTEXT, PERSONA).reason, 'prepended-to-appended-context');
  assert.equal(logic.composeLeadPrompt('', PERSONA).reason, 'filled');
  assert.deepEqual(logic.composeLeadPrompt(APPENDED_CONTEXT, ''), {
    value: APPENDED_CONTEXT,
    reason: 'profile-has-no-prompt',
  });
  assert.ok(logic.isAppendedContext(APPENDED_CONTEXT));
  assert.equal(logic.isAppendedContext(`prose first ${'[paseo-plugin-genui]'}`), false);
  assert.equal(logic.isAppendedContext(APPENDED_CONTEXT, []), false);
});
test('a fresh session on the antigravity provider resolves the selectable Neon Lead profile', async () => {
  const neonProfile = {
    id: 'lead-neon',
    name: 'Lead (Neon)',
    provider: 'antigravity',
    model: 'gemini-4-neon',
    modeId: 'full-access',
    thinkingOptionId: 'high',
    notes: 'Antigravity Neon Lead.',
    systemPrompt: PERSONA,
  };
  const providers = { ...PROVIDERS, antigravity: { enabled: true } };
  const inboxProfile = { ...neonProfile, id: 'inbox-evaluator', thinkingOptionId: 'low', systemPrompt: 'Evaluator.' };
  const { outcome } = await apply(
    {},
    paseoWith([LEAD_PROFILE, neonProfile, inboxProfile, WORKER_PROFILE], providers),
    {},
    'antigravity',
  );
  assert.equal(outcome.profileId, 'lead-neon');
  assert.deepEqual(outcome.applied, ['model', 'modeId', 'thinkingOptionId', 'systemPrompt']);
  assert.equal(outcome.request.config.model, 'gemini-4-neon');
  assert.equal(outcome.request.config.modeId, 'full-access');
  assert.equal(outcome.request.config.thinkingOptionId, 'high');
  assert.equal(outcome.request.config.systemPrompt, PERSONA);
});

test('an unmanaged coding profile is not a lead default on opencode', async () => {
  const coding = { ...LEAD_PROFILE, id: 'coding', systemPrompt: 'Coding profile.' };
  const { outcome } = await apply({}, paseoWith([coding, WORKER_PROFILE]));
  assert.equal(outcome.profileId, null);
  assert.deepEqual(outcome.applied, []);
});

test('the manifest is a directory plugin this daemon can load', async () => {
  const manifest = await readPluginManifest(pluginRoot);
  assert.equal(manifest.id, 'lead-defaults');
  assert.ok(manifest.name.trim().length > 0);
  assert.ok(manifest.description.trim().length > 0);
  assert.equal(manifest.build, undefined);
  assertPluginCompatibility({ ...manifest, version: daemonVersion, runtime: 'daemon' });
});
