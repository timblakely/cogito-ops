# ntfy

ntfy is the private Android notification transport and UnifiedPush
gateway. It is available at `https://ntfy.${DOMAIN_NAME}` through the internal
Envoy gateway, so the Android distributor needs LAN or WireGuard connectivity.

The server denies access by default. Anonymous callers may only write random
`up*` UnifiedPush topics, as required by the protocol; the authenticated `tim`
distributor account may read them. The Android ntfy app must use that account
when serving as a distributor. A distributor that subscribes without
credentials cannot read those topics under these access rules, so it cannot
replace the ntfy Android app. The two generated native accounts also
support direct agent alerts:

- `tim` can read UnifiedPush `up*` topics and read/write `tim-agent-*` topics.
- `agent` can only write `tim-agent-*` topics.

The passwords live in the `ntfy` item in the 1Password `Kubernetes` vault as
`NTFY_TIM_PASSWORD` and `NTFY_AGENT_PASSWORD`. External Secrets syncs them into
the `ntfy-credentials` Secret and derives ntfy's bcrypt user configuration. They
remain separate from Pocket ID because ntfy does not support native OIDC.
Retrieve a password when configuring a client without printing it into shared
logs:

```shell
KUBECONFIG=/home/tim/git/cogito/kubeconfig kubectl get secret \
  -n observability ntfy-credentials -o jsonpath='{.data.tim_password}' \
  | base64 -d
```

Messages are cached on the backed-up PVC for seven days. That permits replay
after a phone or WireGuard outage; it is not the durable state of an agent
workflow.

A UnifiedPush client gets its endpoint from the distributor the Android ntfy
app provides and writes to its own random `up*` topic; no topic is provisioned
for it. The Android app's default server field takes the base URL,
`https://ntfy.${DOMAIN_NAME}`, with no path appended.

For a direct smoke test, subscribe the Android ntfy app to
`tim-agent-smoke`, then publish with the `agent` credentials:

```shell
curl --user agent:REDACTED \
  --header 'Title: Cogito agent smoke test' \
  --header 'Priority: high' \
  --data 'Direct notification delivery is working.' \
  https://ntfy.${DOMAIN_NAME}/tim-agent-smoke
```
