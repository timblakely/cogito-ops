import type { PluginServerContext } from "@getpaseo/plugin/server";
import { applyLeadProfileToRequest } from "./shared/lead-defaults.js";

function describe(outcome, provider) {
  const promptLength = outcome.request?.config?.systemPrompt?.length ?? 0;
  return (
    `[lead-defaults] provider=${provider} profile=${outcome.profileId} ` +
    `applied=${outcome.applied.length > 0 ? outcome.applied.join("+") : "none"} ` +
    `prompt=${outcome.prompt} promptLength=${promptLength}`
  );
}

export default function contribute(server: PluginServerContext) {
  return server.addHook("agent.create.before", async ({ request }, { paseo }) => {
    const outcome = await applyLeadProfileToRequest(request, paseo);
    if (outcome.profileId) {
      console.log(describe(outcome, request?.config?.provider));
    }
    if (outcome.applied.length === 0) return undefined;
    return outcome.request;
  });
}
