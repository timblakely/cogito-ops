# Operational notes

Operational context relocated from inline comments during the 2026-11 repo comment cleanup. Keep this in sync with the files it describes.

## `kubernetes/apps/llm/toolhive/app/hr-crds.yaml`

Keep CRDs on uninstall; deleting them would cascade-delete their
custom resources (the MCPServer below).


## `kubernetes/apps/llm/toolhive/app/hr-operator.yaml`

The chart default is the mutable `:v0.58.0` tag and the chart injects it
only into the pods the operator creates for VirtualMCPServers, so the
search gateway is the first workload here that needs it pinned.

Toy deployment: watch only the namespace we live in (llm) instead
of the whole cluster. Namespace scope REQUIRES
storageVersionMigrator=false.

