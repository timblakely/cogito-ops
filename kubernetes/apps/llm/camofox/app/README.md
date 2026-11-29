# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/camofox/app/helmrelease.yaml`

The noVNC landing page and clipboard bridge are mounted from the
camofox-novnc ConfigMap by subPath, and subPath mounts never pick
up ConfigMap updates in place. Reloader rolls the Deployment when
the ConfigMap changes so edits actually reach the served files.

The browser window is pinned to fill this framebuffer by the
camofox-window Node preload, which reads the size back out of
Camoufox's own config - so this is the only knob, with no second
value to keep in sync. x11vnc costs ~8m CPU even at this size,
so a larger desktop is close to free; 16:9 keeps the viewer from
letterboxing on an ordinary monitor.

Locks the API down. Without these the whole API is open to
anyone on the LAN who can resolve camofox.timblakely.com, which
now means read access to a logged-in browser session's cookies.

With no active session the X desktop has no browser window and renders black,
which looks identical to a failed VNC connection. This container seeds a default
tab via the API whenever activeTabs drops to 0, so it never touches or recycles
user tabs; it restores the visible window after the last session is closed and
after a pod restart. Same image as the app container (already on the node, and
it ships curl); containers share the pod netns, so localhost:9377 reaches the app.

The userId here is load-bearing, not cosmetic. camofox keys sessions by userId
alone (sessionKey is not part of the map key), so everything that passes the same
userId shares one live browser context - the same cookies, in memory, right now.
This is the whole point of the VNC desktop: logging into a site in the window this
container seeds only helps the agent if the agent is on the same userId. It must
therefore match `camofox.userId` in ~/.pi/agent/settings.json, which is "tim".
If they drift apart, the desktop and the agent are two unrelated browsers and a
manual login silently does nothing for the agent.

Forces the session's cookies onto the ceph-block PVC on a timer.

The profile has always been on Ceph (/root/.camofox is /dev/rbd0);
what was missing is *when* it gets written. The persistence plugin
checkpoints only on session close, cookie import, and server
shutdown - there is no periodic save - so a login made in the VNC
desktop and left open survives a graceful pod termination but not
an OOM kill or a node crash.

POST /sessions/<id>/cookies with an empty array adds nothing
(addCookies([])) but still emits `session:cookies:import`, which is
one of the plugin's checkpoint triggers. So this is a no-op write
whose only effect is flushing the live cookie jar to Ceph.

The userId must match the seeder's and the agent's - see the
comment on vnc-tab-seeder above.

Both are *new* files - noVNC 1.3.0 ships no index.html, and
clipboard-bridge.js does not exist upstream - so nothing in the
image is shadowed and an image bump cannot be silently reverted
to a stale copy of a file we replaced.


## `kubernetes/apps/llm/camofox/app/kopiur.yaml`

One physical repo (nuglab-storage:/volume1/nuglab/VolsyncKopia), one
maintenance owner: storage/shared's managed Maintenance runs quick-6h /
full-daily for every Repository CR pointed at this backend. Enabling it
here too would fight - each CR derives a distinct lease string
(kopiur/<ns>/<name>) and they can only yield to each other.
(Volsync's KopiaMaintenance was retired 2026-11-16 when its 13
ReplicationSources were all found paused.)

camofox writes its browser profile as root (VOLSYNC_PUID/PGID=0 under
Volsync) - carried over from the translated moverSecurityContext.


## `kubernetes/apps/llm/camofox/app/novnc-configmap.yaml`

Landing page for browser.timblakely.com. The image ships noVNC 1.3.0 with
no index.html at all, so `/` used to render websockify's raw directory
listing and every visit had to go to /vnc.html by hand - with the default
settings, which is why the desktop never scaled to the window.

This page adds the two things the stock viewer cannot do on its own:

  1. It opens vnc.html with resize=scale, so the 1920x1080 framebuffer is
     scaled to the window and follows window resizes. True remote resize
     (resize=remote) is not available: Xvfb is started with a single fixed
     `-screen 0 1920x1080x24` mode and x11vnc 0.9.16 does not implement
     client-initiated SetDesktopSize, so the server side cannot change
     resolution on request. Client-side scaling is the whole fix.

  2. It injects app/clipboard-bridge.js into the viewer document. That has
     to happen inside vnc.html's own document, and the only alternative -
     shipping a patched copy of vnc.html - would silently shadow the real
     one on an image bump. Same-origin iframe injection adds files instead
     of replacing them, so nothing here can go stale against the image.

/vnc.html still works untouched if you want the stock viewer.

Keyboard and clipboard bridge, injected into the vnc.html document.

Importing './ui.js' hands back the exact module instance vnc.html already
loaded (module maps are keyed by URL), so UI.rfb is the live connection.
Verified: importing it a second time reports the connected RFB object.


## `kubernetes/apps/llm/camofox/app/oidc.yaml`

Access control for the VNC desktop at browser.${DOMAIN_NAME}.

The desktop cannot authenticate itself: it is websockify serving noVNC on
port 6080, a plain static-file and WebSocket proxy with no notion of users,
and it is a completely separate process from the Express API (which is gated
by CAMOFOX_ACCESS_KEY). So the bearer token that protects the API does
nothing here, and until this policy existed anyone on the LAN who could
resolve browser.${DOMAIN_NAME} could drive a logged-in browser session.

Enforcement therefore has to happen at the gateway, in front of the app.
Every other OIDC app in this repo authenticates natively - immich and friends
take a client ID/secret and run the flow themselves - which is why
this is the first SecurityPolicy in the cluster.

Note this deliberately does NOT use components/envoy-gateway-oidc: that
component's SecurityPolicy targets the HTTPRoute named ${APP}, which is the
*API* route (camofox.${DOMAIN_NAME}). The API must keep bearer-token auth,
because the pi.dev agent cannot complete an interactive login. Only the
camofox-vnc route is gated here.

Must match the SecurityPolicy's redirectURL below, or pocket-id rejects the
callback. /oauth2/callback is Envoy Gateway's own endpoint - it is
intercepted at the gateway and never reaches websockify.

A confidential client: Envoy Gateway performs the code exchange, so a client
secret is required (a public + PKCE client would need none). The key names are
overridden because Envoy Gateway looks for exactly "client-id" and
"client-secret", while the operator defaults to client_id/client_secret.

The VNC route only. bjw-s names it <release>-<route key>; the API route
is plain "camofox" via forceRename and is intentionally left alone.


## `kubernetes/apps/llm/camofox/app/window-configmap.yaml`

Node preload (NODE_OPTIONS=--require) that makes the browser window fill
the VNC framebuffer.

Why this is needed at all: Camoufox randomises the browser window size as
an anti-fingerprinting measure. camoufox-js generates a fingerprint whose
window dimensions are a random draw bounded by the real screen, so on a
2560x1440 Xvfb display the window came up 1237x1108 on one launch and
1989x1294 on the next. There is no window manager in the image, so nothing
can maximise it, and the leftover desktop shows as black bands.

Two other approaches were measured and rejected:

  * Resizing the X window with XConfigureWindow works at the X level - the
    toplevel and its child both resize - but Firefox keeps rendering at its
    original size even after a full page navigation, so the visible desktop
    does not change.
  * Widening Playwright's context viewport (server.js hardcodes 1280x720)
    does change the page size that page.screenshot() reports, but the
    visible window follows Camoufox's fingerprint, not the viewport. Setting
    the viewport to 2491x1226 left the visible window at 1237x1108.

The window size is really controlled by `window.outerWidth`/`outerHeight`
in the Camoufox config, which camoufox-js hands to the Firefox process as
the CAMOU_CONFIG_<n> environment chunks. camofox does not expose
camoufox-js's `window` launch option, so this rewrites those chunks at
playwright-core's BrowserType.prototype.launch - a CommonJS module, unlike
camoufox-js's frozen ESM exports - which is the last point the environment
can still be changed.

The target is VNC_RESOLUTION, the same value the VNC plugin hands to Xvfb,
so there is still only one knob. Note it cannot be taken from `screen.*` in
the config: that is itself a random fingerprint draw bounded by the real
display, and came out 1920x1080 on a 2560x1440 framebuffer. `screen.*` is
therefore overridden too, which also keeps the fingerprint self-consistent -
a window exactly filling the screen at 0,0 is an ordinary maximised
browser, whereas a window larger than its screen is not.

