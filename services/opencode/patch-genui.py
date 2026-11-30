#!/usr/bin/env python3
"""Apply Cogito's compatibility patch to exactly the pinned GenUI release."""

import argparse
import hashlib
import json
from pathlib import Path

ORIGINAL_HASHES = {
    "index.server.ts": "114e473e0a0b913fd881a6106fa1bc6c8935339377b6f319c6a642c02bf6c2de",
    "server/data-source.ts": "a37ea04bd2962b488f0ae81f5a6c6a4dd9c2555816a6c3ee628ef6073dd2a652",
    "client/components/content.tsx": "1354ed46d40cdc6f79cfc8d59522b330e9ccd0be29bdad637c88158eab185935",
}
PATCHED_HASHES = {
    "index.server.ts": "8ff9579c3d9ad26152111847d1294709b2dc06581a09e00c9eb0f320bc94049c",
    "server/data-source.ts": "768b60a0360942d7c0bfdbc08337b5bd7c056ba1a8f8bbd9bdda5a99d3221f44",
    "client/components/content.tsx": "5c1522c83e4754260da1131c788a8206b601ff8d1d3c78937769c22d22a19639",
}

def patch(root, check=False):
    package = json.loads((root / "package.json").read_text())
    if (package.get("name"), package.get("version")) != ("paseo-plugin-genui", "0.3.3"):
        raise ValueError("GenUI compatibility patch requires paseo-plugin-genui@0.3.3")
    sources = {}
    for relative, expected in (PATCHED_HASHES if check else ORIGINAL_HASHES).items():
        data = (root / relative).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest == expected:
            if not check:
                sources[relative] = data.decode()
            continue
        if not check and digest == PATCHED_HASHES[relative]:
            continue
        raise ValueError(f"Unexpected {'patched' if check else 'upstream'} GenUI source: {relative}")
    if check:
        print("Verified Cogito GenUI 0.3.3 shared-server compatibility and file-chip click handling")
        return
    if not sources:
        print("GenUI 0.3.3 already carries the Cogito compatibility patches")
        return

    before = '''    return {
      ...request,
      tools: renderTool ? [...request.tools, renderUiTool] : request.tools,
      env: {
        ...request.env,
        BB_THREAD_STORAGE: storageDir,
        PASEO_THREAD_STORAGE: storageDir,
      },
    };'''
    after = '''    let provider = request.provider;
    if (provider !== "opencode") {
      const { config } = await paseo.config.get();
      const seen = new Set();
      while (provider && provider !== "opencode" && !seen.has(provider)) {
        seen.add(provider);
        provider = config.providers[provider]?.extends ?? "";
      }
    }
    const sharedStorage = provider === "opencode";
    return {
      ...request,
      // Tool definitions are shared by OpenCode: put per-chat paths in the prompt.
      tools: renderTool ? [...request.tools, renderUiTool] : request.tools,
      appendSystemPrompt: sharedStorage
        ? [
            ...(request.appendSystemPrompt ?? []),
            `OpenCode storage compatibility: this chat's literal absolute storage directory is ${JSON.stringify(storageDir)}. BB_THREAD_STORAGE and PASEO_THREAD_STORAGE are not predefined. Use the literal directory for file tools; in shell commands initialize those variables to that directory within the same command, because assignments do not persist across calls. UI Load, Snippet and Image still resolve the symbolic $BB_THREAD_STORAGE/ and $PASEO_THREAD_STORAGE/ prefixes for this chat.`,
          ]
        : request.appendSystemPrompt,
      env: sharedStorage
        ? request.env
        : {
            ...request.env,
            BB_THREAD_STORAGE: storageDir,
            PASEO_THREAD_STORAGE: storageDir,
          },
    };'''
    if "index.server.ts" in sources:
        if sources["index.server.ts"].count(before) != 1:
            raise ValueError("Expected exactly one GenUI session-open hook")
        sources["index.server.ts"] = sources["index.server.ts"].replace(before, after)
        before = 'server.before("agent.session_open", async ({ request }) => {'
        after = 'server.before("agent.session_open", async ({ request }, { paseo }) => {'
        if sources["index.server.ts"].count(before) != 1:
            raise ValueError("Expected exactly one GenUI session-open registration")
        sources["index.server.ts"] = sources["index.server.ts"].replace(before, after)
    if "server/data-source.ts" in sources:
        before = 'return path.join("/tmp/opencode/genui-storage", safeId);'
        after = 'return path.join(os.homedir(), ".paseo", "genui-storage", safeId);'
        if sources["server/data-source.ts"].count(before) != 1:
            raise ValueError("Expected exactly one GenUI storage function")
        sources["server/data-source.ts"] = sources["server/data-source.ts"].replace(before, after)
    if "client/components/content.tsx" in sources:
        before = '''      onPress={() => {
        if (!onWeb && openFile) void openFile(filePath, line ?? undefined);
      }}'''
        after = '''      onPress={(event) => {
        if (onWeb) event.preventDefault();
        if (openFile) void openFile(filePath, line ?? undefined);
      }}'''
        if sources["client/components/content.tsx"].count(before) != 1:
            raise ValueError("Expected exactly one GenUI file chip click handler")
        sources["client/components/content.tsx"] = sources["client/components/content.tsx"].replace(before, after)
    for relative, text in sources.items():
        (root / relative).write_text(text)
    print("Applied Cogito shared-OpenCode compatibility and file-chip click handling to GenUI 0.3.3")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Verify the patched artifact without writing')
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    patch(args.root, args.check)
