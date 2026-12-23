import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';

const root = process.env.GENUI_PACKAGE_ROOT;
assert.ok(root, 'Set GENUI_PACKAGE_ROOT to the installed paseo-plugin-genui directory');
const source = await readFile(path.join(root, 'index.server.ts'), 'utf8');
const start = source.indexOf('  server.before("agent.session_open",');
const end = source.indexOf('\n  server.handle(loadDataRpc,', start);
assert.ok(start > 0 && end > start);
const hookSource = source.slice(start, end);
const tool = Object.freeze({ name: 'render_ui', description: 'Render checked UI.', execute: () => 'rendered' });

async function open(provider, id = 'agent-a', enabled = true, providers = {}, getConfig) {
  let callback;
  const register = new Function('server', 'settings', 'agentStorageDir', 'mkdir', 'renderUiTool', hookSource);
  register(
    { before: (_, fn) => { callback = fn; } },
    { read: async () => ({ status: 'ready', values: { autoInstructions: enabled } }) },
    (agentId) => `/home/opencode/.paseo/genui-storage/${agentId}`,
    async () => {},
    tool,
  );
  const request = { provider, agentId: id, env: { PASEO_AGENT_ID: id }, tools: [], appendSystemPrompt: ['Existing session instructions.'] };
  const paseo = { config: { get: getConfig ?? (async () => ({ config: { providers } })) } };
  return { result: await callback({ request }, { paseo }), request };
}

test('OpenCode advertises identical tools with isolated session storage instructions', async () => {
  const a = (await open('opencode', 'agent-a')).result;
  const b = (await open('opencode', 'agent-b')).result;
  assert.equal(a.tools[0], tool);
  assert.equal(b.tools[0], tool);
  assert.ok(Array.isArray(a.appendSystemPrompt));
  assert.equal(a.appendSystemPrompt[0], 'Existing session instructions.');
  assert.match(a.appendSystemPrompt.join('\n'), /\/genui-storage\/agent-a/);
  assert.doesNotMatch(b.appendSystemPrompt.join('\n'), /\/agent-a/);
  assert.match(b.appendSystemPrompt.join('\n'), /\/genui-storage\/agent-b/);
});

test('OpenCode never requests additional process environment', async () => {
  const { result, request } = await open('opencode');
  assert.deepEqual(result.env, request.env);
  assert.deepEqual(request.tools, []);
  assert.match(result.appendSystemPrompt.join('\n'), /not predefined/);
});

test('built-in OpenCode does not need a provider configuration lookup', async () => {
  const getConfig = async () => { throw new Error('config lookup unavailable'); };
  const { result, request } = await open('opencode', 'agent-a', true, {}, getConfig);
  assert.deepEqual(result.env, request.env);
});

test('a failed ancestry lookup aborts rather than injecting unsafe environment', async () => {
  const getConfig = async () => { throw new Error('config lookup unavailable'); };
  await assert.rejects(open('opencode-worker', 'agent-a', true, {}, getConfig), /config lookup unavailable/);
});

test('derived OpenCode providers also leave process environment untouched', async () => {
  for (const provider of ['opencode-worker', 'custom-worker']) {
    const providers = { [provider]: { extends: 'opencode' } };
    const { result, request } = await open(provider, 'agent-a', true, providers);
    assert.deepEqual(result.env, request.env);
    assert.match(result.appendSystemPrompt.join('\n'), /not predefined/);
    assert.equal(result.tools[0], tool);
  }
});

test('provider ancestry is followed without assuming an ID prefix', async () => {
  const providers = { worker: { extends: 'middle' }, middle: { extends: 'opencode' } };
  const { result, request } = await open('worker', 'agent-a', true, providers);
  assert.deepEqual(result.env, request.env);
  assert.match(result.appendSystemPrompt.join('\n'), /\/genui-storage\/agent-a/);
});

test('worker hook passes the installed Paseo runtime isolation APIs', {
  skip: !process.env.PASEO_AGENT_ROOT && 'Set PASEO_AGENT_ROOT to the installed server agent directory',
}, async () => {
  const load = (relative) => import(pathToFileURL(path.join(process.env.PASEO_AGENT_ROOT, relative)).href);
  const { processEnvironmentOverrides } = await load('providers/opencode/v2/service-selection.js');
  const { V2Runtime } = await load('providers/opencode/v2/runtime.js');
  const { hasInternalPaseoMcpServer, stripInternalPaseoMcpServer, withRuntimePaseoMcpServer } = await load('runtime-mcp-config.js');
  const connectionEnv = {
    PASEO_OPENCODE_SERVER_URL: 'http://127.0.0.1:4096',
    PASEO_OPENCODE_SERVER_PASSWORD: 'secret',
  };
  assert.deepEqual(processEnvironmentOverrides(connectionEnv), []);
  assert.deepEqual(processEnvironmentOverrides({ ...connectionEnv, BB_THREAD_STORAGE: '/chat/a' }), ['BB_THREAD_STORAGE']);

  const runtime = Object.create(V2Runtime.prototype);
  runtime.options = { settings: { env: connectionEnv } };
  assert.doesNotThrow(() => runtime.assertExplicitConfiguration());
  runtime.options = { settings: { env: { ...connectionEnv, BB_THREAD_STORAGE: '/chat/a', PASEO_THREAD_STORAGE: '/chat/a' } } };
  assert.throws(() => runtime.assertExplicitConfiguration(), /OpenCode provider environment configures the server process/);

  const internal = { type: 'http', url: 'http://127.0.0.1:6767/_internal/mcp/agents' };
  assert.equal(hasInternalPaseoMcpServer({ mcpServers: { paseo: internal } }), true);
  assert.deepEqual(stripInternalPaseoMcpServer({ mcpServers: { paseo: internal } }), {});
  const withServer = withRuntimePaseoMcpServer({
    config: {}, agentId: 'agent-a', mcpBaseUrl: internal.url, mcpAuthToken: 'token',
  });
  assert.equal(withServer.mcpServers.paseo.url, internal.url);
  assert.equal(withServer.mcpServers.paseo.headers.Authorization, 'Bearer token');
});

test('unknown, cyclic and non-OpenCode providers keep upstream storage behavior', async () => {
  for (const [provider, providers] of [
    ['unknown', {}],
    ['cycle', { cycle: { extends: 'other' }, other: { extends: 'cycle' } }],
    ['opencode-lookalike', { 'opencode-lookalike': { extends: 'legacy' } }],
  ]) {
    const { result, request } = await open(provider, 'agent-a', true, providers);
    assert.equal(result.env.BB_THREAD_STORAGE, '/home/opencode/.paseo/genui-storage/agent-a');
    assert.equal(result.appendSystemPrompt, request.appendSystemPrompt);
  }
});

test('other providers retain storage environment and existing instructions', async () => {
  const { result, request } = await open('legacy');
  assert.equal(result.env.BB_THREAD_STORAGE, '/home/opencode/.paseo/genui-storage/agent-a');
  assert.equal(result.env.PASEO_THREAD_STORAGE, result.env.BB_THREAD_STORAGE);
  assert.equal(result.tools[0], tool);
  assert.equal(result.appendSystemPrompt, request.appendSystemPrompt);
});

test('disabling auto-instructions omits the optional tool', async () => {
  const { result, request } = await open('opencode', 'agent-a', false);
  assert.deepEqual(result.tools, []);
  assert.deepEqual(result.env, request.env);
});

test('storage is shared and agent IDs cannot escape its directory', async () => {
  const dataSource = await readFile(path.join(root, 'server/data-source.ts'), 'utf8');
  const start = dataSource.indexOf('export function agentStorageDir(');
  const end = dataSource.indexOf('\n}', start) + 2;
  const fn = dataSource.slice(start, end).replace('export ', '').replace('agentId: string): string', 'agentId)');
  const storage = new Function('path', 'os', `${fn}; return agentStorageDir;`)(path, { homedir: () => '/home/opencode' });
  assert.equal(storage('agent-a'), '/home/opencode/.paseo/genui-storage/agent-a');
  assert.equal(storage('../../agent-b'), '/home/opencode/.paseo/genui-storage/.._.._agent-b');
});

const contentSource = await readFile(path.join(root, 'client/components/content.tsx'), 'utf8');

function fileSource() {
  const start = contentSource.indexOf('export function File(');
  assert.ok(start > 0, 'installed GenUI must export the File component');
  return contentSource.slice(start, contentSource.indexOf('\nexport ', start + 1));
}

test('File chip carries the corrected web click handler and keeps the anchor fallback', () => {
  const source = fileSource();
  assert.equal(source.split('if (!onWeb && openFile)').length - 1, 0);
  assert.equal(source.split('if (onWeb) event.preventDefault();').length - 1, 1);
  assert.equal(source.split('if (openFile) void openFile(filePath, line ?? undefined);').length - 1, 2);
});

const esbuildCandidates = [
  process.env.GENUI_ESBUILD_ENTRY,
  '/usr/local/lib/node_modules/@getpaseo/cli/node_modules/esbuild/lib/main.js',
].filter(Boolean);
let esbuild = null;
for (const candidate of esbuildCandidates) {
  try {
    const loaded = await import(pathToFileURL(candidate).href);
    const resolved = typeof loaded.transformSync === 'function' ? loaded : loaded.default;
    if (typeof resolved?.transformSync === 'function') {
      esbuild = resolved;
      break;
    }
  } catch {}
}

function renderFile({ os, openFile, props = { path: '/workspace/docs/plans/report.html', line: 7 } }) {
  const compiled = esbuild.transformSync(fileSource().replace('export function', 'function'), { loader: 'tsx', jsx: 'transform' }).code;
  const elements = [];
  const React = {
    createElement: (type, elementProps, ...children) => {
      const element = { type, props: elementProps ?? {}, children: children.flat() };
      elements.push(element);
      return element;
    },
  };
  const Pressable = { componentName: 'Pressable' };
  const theme = { colors: { surface2: '#101010', border: '#444', foreground: '#eee', accent: '#4af' } };
  const built = new Function(
    'React', 'Pressable', 'RNText', 'PaseoIcon', 'StyleSheet', 'Platform', 'useUiRuntime', 'text', 'finiteNumber',
    `${compiled}; return File;`,
  )(
    React,
    Pressable,
    { componentName: 'RNText' },
    { componentName: 'PaseoIcon' },
    { hairlineWidth: 1 },
    { OS: os },
    () => ({ theme, openFile }),
    (value) => (typeof value === 'string' ? value : String(value ?? '')),
    (value) => (typeof value === 'number' && Number.isFinite(value) ? value : null),
  );
  return { rendered: built({ props }), elements };
}

function chipOf(elements) {
  return elements.find((element) => typeof element.props.onPress === 'function' && element.props.accessibilityRole === 'button');
}

function fakeActivation() {
  const activation = { prevented: 0, event: null };
  activation.event = { preventDefault: () => { activation.prevented += 1; } };
  return activation;
}

test('web file chip activation prevents default navigation and opens the file exactly once', {
  skip: esbuild ? false : 'Set GENUI_ESBUILD_ENTRY to the installed esbuild entry to execute the compiled component',
}, () => {
  const opens = [];
  const openFile = async (filePath, line) => { opens.push([filePath, line]); };
  const { rendered, elements } = renderFile({ os: 'web', openFile });
  const anchor = elements.find((element) => element.type === 'a');
  const chip = chipOf(elements);
  assert.ok(anchor, 'web File must keep the guarded anchor fallback');
  assert.ok(chip, 'web File must render the clickable chip');
  assert.equal(anchor.props.style.display, 'contents');
  assert.equal(anchor.props.href, '/workspace/docs/plans/report.html:7');
  assert.equal(rendered, anchor);

  const inner = fakeActivation();
  chip.props.onPress(inner.event);
  assert.equal(inner.prevented, 1, 'inner web activation must cancel default navigation');
  assert.deepEqual(opens, [['/workspace/docs/plans/report.html', 7]], 'inner activation opens exactly once');

  const outer = fakeActivation();
  anchor.props.onClick(outer.event);
  assert.equal(outer.prevented, 1);
  assert.deepEqual(opens, [
    ['/workspace/docs/plans/report.html', 7],
    ['/workspace/docs/plans/report.html', 7],
  ], 'direct outer activation keeps its guarded fallback');
});

test('web file chip still cancels navigation when no opener is available', {
  skip: esbuild ? false : 'Set GENUI_ESBUILD_ENTRY to the installed esbuild entry to execute the compiled component',
}, () => {
  const { elements } = renderFile({ os: 'web', openFile: undefined });
  const chip = chipOf(elements);
  const activation = fakeActivation();
  assert.doesNotThrow(() => chip.props.onPress(activation.event));
  assert.equal(activation.prevented, 1);
});

test('native file chip opens without preventDefault and without the anchor', {
  skip: esbuild ? false : 'Set GENUI_ESBUILD_ENTRY to the installed esbuild entry to execute the compiled component',
}, () => {
  const opens = [];
  const openFile = async (filePath, line) => { opens.push([filePath, line]); };
  const { rendered, elements } = renderFile({ os: 'macos', openFile });
  assert.equal(elements.find((element) => element.type === 'a'), undefined);
  assert.equal(rendered.props.accessibilityRole, 'button');
  const activation = fakeActivation();
  rendered.props.onPress(activation.event);
  assert.equal(activation.prevented, 0, 'native activation must not call preventDefault');
  assert.deepEqual(opens, [['/workspace/docs/plans/report.html', 7]]);
});
