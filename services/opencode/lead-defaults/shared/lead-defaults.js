export const PREFERRED_PROFILE_ID = "lead-neon";
export const CONFIG_TIMEOUT_MS = 1500;

export const LEAD_TARGET_PROVIDERS = ["opencode", "antigravity"];

export const APPEND_CONTEXT_MARKERS = ["[paseo-plugin-genui]"];

function isBlank(value) {
  return typeof value !== "string" || value.trim().length === 0;
}

function isFilledString(value) {
  return !isBlank(value);
}

function isRecord(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isFilledRecord(value) {
  return isRecord(value) && Object.keys(value).length > 0;
}

export function isDerivedProvider(provider, providers) {
  if (!isFilledString(provider) || !isRecord(providers)) return false;
  const entry = providers[provider];
  return isRecord(entry) && isFilledString(entry.extends);
}

export function isLeadTargetProvider(provider, providers) {
  if (!isFilledString(provider)) return false;
  if (!LEAD_TARGET_PROVIDERS.includes(provider)) return false;
  return !isDerivedProvider(provider, providers);
}

export function resolveLeadProfile(profiles, provider, options = {}) {
  const preferredId = options.preferredProfileId ?? PREFERRED_PROFILE_ID;
  if (!Array.isArray(profiles) || !isFilledString(provider)) return null;
  if (!isLeadTargetProvider(provider, options.providers)) return null;
  const matching = profiles.filter(
    (profile) => isRecord(profile) && profile.provider === provider,
  );
  if (matching.length === 0) return null;
  const preferred = matching.find((profile) => profile.id === preferredId)
    ?? matching.find((profile) => profile.id === "lead");
  if (preferred) return preferred;
  if (preferredId === "lead-neon" && provider === "opencode") return null;
  return matching.length === 1 ? matching[0] : null;
}

export function isAppendedContext(prompt, markers = APPEND_CONTEXT_MARKERS) {
  if (!isFilledString(prompt)) return false;
  const text = prompt.replace(/^[ \t\r\n]+/, "");
  return markers.some(
    (marker) => isFilledString(marker) && text.startsWith(marker),
  );
}

export function composeLeadPrompt(existing, persona, markers = APPEND_CONTEXT_MARKERS) {
  if (!isFilledString(persona)) return { value: existing, reason: "profile-has-no-prompt" };
  const current = typeof existing === "string" ? existing : "";
  if (isBlank(current)) return { value: persona, reason: "filled" };
  if (current.includes(persona)) return { value: current, reason: "already-present" };
  if (isAppendedContext(current, markers)) {
    return { value: `${persona}\n\n${current}`, reason: "prepended-to-appended-context" };
  }
  return { value: current, reason: "kept-explicit-prompt" };
}

export function applyLeadProfile(config, profile) {
  if (!isRecord(config) || !isRecord(profile)) {
    return { config, applied: [], prompt: "no-profile" };
  }
  if (isFilledString(config.model) && config.model !== profile.model) {
    return { config, applied: [], prompt: "explicit-non-lead-model" };
  }
  const applied = [];
  const next = { ...config };

  for (const key of ["model", "modeId"]) {
    if (isFilledString(profile[key]) && isBlank(next[key])) {
      next[key] = profile[key];
      applied.push(key);
    }
  }

  if (
    isFilledString(profile.thinkingOptionId) &&
    isBlank(next.thinkingOptionId) &&
    isFilledString(profile.model) &&
    next.model === profile.model
  ) {
    next.thinkingOptionId = profile.thinkingOptionId;
    applied.push("thinkingOptionId");
  }

  if (
    isFilledRecord(profile.options) &&
    next.providerOptions === undefined &&
    next.featureValues === undefined
  ) {
    next.providerOptions = { ...profile.options };
    applied.push("providerOptions");
  }

  const promptDecision = composeLeadPrompt(next.systemPrompt, profile.systemPrompt);
  if (promptDecision.value !== next.systemPrompt) {
    next.systemPrompt = promptDecision.value;
    applied.push("systemPrompt");
  }

  return { config: next, applied, prompt: promptDecision.reason };
}

async function withTimeout(promise, timeoutMs, label) {
  let timer;
  try {
    return await Promise.race([
      promise,
      new Promise((_, reject) => {
        timer = setTimeout(
          () => reject(new Error(`${label} timed out after ${timeoutMs}ms`)),
          timeoutMs,
        );
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

function firstArray(...candidates) {
  for (const value of candidates) {
    if (Array.isArray(value)) return value;
  }
  return [];
}

function firstRecord(...candidates) {
  for (const value of candidates) {
    if (isRecord(value)) return value;
  }
  return undefined;
}

export async function readLeadProfileSources(paseo, timeoutMs = CONFIG_TIMEOUT_MS) {
  const { config } = await withTimeout(paseo.config.get(), timeoutMs, "daemon config read");
  return {
    profiles: firstArray(config?.agentProfiles, config?.daemon?.agentProfiles),
    providers: firstRecord(config?.providers, config?.agents?.providers),
  };
}

export async function applyLeadProfileToRequest(request, paseo, options = {}) {
  try {
    const timeoutMs = options.timeoutMs ?? CONFIG_TIMEOUT_MS;
    const { profiles, providers } = await readLeadProfileSources(paseo, timeoutMs);
    const profile = resolveLeadProfile(profiles, request?.config?.provider, {
      preferredProfileId: options.preferredProfileId ?? PREFERRED_PROFILE_ID,
      providers,
    });
    const { config, applied, prompt } = applyLeadProfile(request?.config, profile);
    const profileId = profile?.id ?? null;
    if (applied.length === 0) return { request, applied, profileId, prompt };
    return { request: { ...request, config }, applied, profileId, prompt };
  } catch {
    return { request, applied: [], profileId: null, prompt: "read-failed" };
  }
}
