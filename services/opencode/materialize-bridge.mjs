
import { chmod, cp, mkdtemp, readdir, rm } from "node:fs/promises";
import { existsSync, readdirSync } from "node:fs";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const [cliPkgDir, outDir] = process.argv.slice(2);
if (!cliPkgDir || !outDir) {
    console.error("usage: node materialize-bridge.mjs <cli-package-dir> <out-dir>");
    process.exit(2);
}

function resolveServerEntry() {
    const parent = pathToFileURL(path.join(cliPkgDir, "package.json")).href;
    try {
        return fileURLToPath(import.meta.resolve("@getpaseo/server", parent));
    } catch (error) {
        try {
            return createRequire(parent).resolve("@getpaseo/server");
        } catch {
            throw new Error(`cannot resolve @getpaseo/server from ${cliPkgDir}`, { cause: error });
        }
    }
}

function findPackageRoot(entryFile) {
    let dir = path.dirname(entryFile);
    while (dir !== path.dirname(dir)) {
        const pkgJson = path.join(dir, "package.json");
        if (existsSync(pkgJson)) {
            return dir;
        }
        dir = path.dirname(dir);
    }
    throw new Error(`no package.json above ${entryFile}`);
}

function findBridgeModule(pkgRoot) {
    const known = path.join(pkgRoot, "dist/server/server/agent/providers/opencode/bridge.js");
    if (existsSync(known)) {
        return known;
    }
    const pending = [pkgRoot];
    while (pending.length > 0) {
        const dir = pending.pop();
        for (const entry of readdirSync(dir, { withFileTypes: true })) {
            const full = path.join(dir, entry.name);
            if (entry.isDirectory()) {
                if (entry.name !== "node_modules") {
                    pending.push(full);
                }
            } else if (entry.name === "bridge.js" && dir.endsWith(path.join("providers", "opencode"))) {
                return full;
            }
        }
    }
    throw new Error(`no agent/providers/opencode/bridge.js under ${pkgRoot}`);
}

async function chmodTree(root) {
    const pending = [root];
    while (pending.length > 0) {
        const dir = pending.pop();
        for (const entry of await readdir(dir, { withFileTypes: true })) {
            const full = path.join(dir, entry.name);
            await chmod(full, entry.isDirectory() ? 0o755 : 0o644);
            if (entry.isDirectory()) {
                pending.push(full);
            }
        }
    }
}

const serverRoot = findPackageRoot(resolveServerEntry());
const bridgePath = findBridgeModule(serverRoot);
const bridge = await import(pathToFileURL(bridgePath).href);
if (typeof bridge.materializeOpenCodeV2Plugin !== "function") {
    throw new Error(`materializeOpenCodeV2Plugin is not exported by ${bridgePath}`);
}

const tmpHome = await mkdtemp(path.join(os.tmpdir(), "paseo-home-"));
try {
    const pluginUrl = await bridge.materializeOpenCodeV2Plugin(tmpHome);
    const pluginDir = fileURLToPath(pluginUrl);
    await cp(pluginDir, outDir, { recursive: true });
    for (const file of ["package.json", "state.mjs", "server.js"]) {
        if (!existsSync(path.join(outDir, file))) {
            throw new Error(`materialize left no ${file} in ${outDir}`);
        }
    }
    await chmodTree(outDir);
    console.log(`materialized Paseo v2 bridge from ${bridgePath} into ${outDir}`);
} finally {
    await rm(tmpHome, { recursive: true, force: true });
}
