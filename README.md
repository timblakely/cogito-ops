<div align="center">

<img src="static/cogito.png" align="center" width="175px"/>

# Cogito

*Modern Home Operations with Kubernetes, Talos Linux, and Flux CD. Cogito, ergo facio.*

[![Status](https://img.shields.io/badge/status-active-success.svg?style=for-the-badge)]()
[![Talos](https://img.shields.io/badge/Talos_Linux-1.14%20%7C%201.12-blue.svg?style=for-the-badge&logo=linux)](https://talos.dev)
[![Flux](https://img.shields.io/badge/Flux_CD-2.7-blue.svg?style=for-the-badge&logo=flux)](https://fluxcd.io)
[![K8s](https://img.shields.io/badge/Kubernetes-1.34-blue.svg?style=for-the-badge&logo=kubernetes)](https://kubernetes.io)

---



</div>

## 📖 Overview

This is my personal **home-ops** repository, managing a production-grade Kubernetes cluster named **Cogito**. It is built on **Talos Linux** (the secure-by-default, API-driven OS) and orchestrated via **Flux CD** following GitOps best practices.

### Why "Cogito"?
The name is a play on the philosophical *cogito, ergo sum*. It represents a shift from mere existence to active creation: *Cogito, ergo facio* — I think, therefore I make. 

The name is also an intentionally ironic nod to the [facsimile of self-awareness in Ergo Proxy](https://myanimelist.net/anime/790/Ergo_Proxy). While the cluster houses dedicated ML nodes (like `iggy`) that run LLMs and neural networks, it remains a simple mimicry of cognition through silicon and electricity. Yet, with the sheer scale of automated computation, reconciliation, and orchestration happening across the nodes, the facsimile becomes so convincing that it feels as if a certain [virus](https://ergoproxy.fandom.com/wiki/Cogito_Virus) has taken hold, turning the machine into something more.

(Why yes, an LLM wrote that summary; how did you guess? :P)

## 🏗️ Architecture

The cluster consists of a heterogeneous mix of hardware, strategically utilized for specific workloads. All nodes are configured as both **Control Plane** and **Worker** nodes to maximize resource utilization and availability.

### 💻 Hardware (Nodes)

| Node | Type | Roles | Storage | Features |
| :--- | :--- | :--- | :--- | :--- |
| `iggy` | Control Plane | ML, High-CPU | 970 PRO (512GB) / 970 EVO (1TB) | **2× RTX 3090**, independent GPUs, 32 GiB RAM, 280 W cap each |
| `kristeva` | Control Plane | High-CPU, High-Mem | SSD 850 (Boot) / 990 EVO Plus (2TB) | **Intel A380** |
| `deleuze` | Control Plane | ML, High-Mem | 990 EVO Plus (2TB): 256 GiB system / remaining OpenEBS | **2× Radeon AI PRO R9700**, Ryzen 5 5600, 128 GiB RAM, 10 GbE |
| `amnesia` | Control Plane | Gaming / Dreamcast host, Core | 2 TB NVMe (boot + EPHEMERAL + local-hostpath) | **RTX 5070 Ti** (16 GiB, time-sliced ×2), Ryzen 9900X, 64 GiB RAM |
| `nuc-1` | Control Plane | Rook-Ceph OSD, Core | PNY (1TB) / Crucial T500 (400GB) | **Thunderbolt Ring** |
| `nuc-2` | Control Plane | Rook-Ceph OSD, Core | PNY (1TB) / Crucial T500 (400GB) | **Thunderbolt Ring** |
| `nuc-3` | Control Plane | Rook-Ceph OSD, Core | PNY (1TB) / Crucial T500 (400GB) | **Thunderbolt Ring** |

> [!TIP]
> The NUC nodes are interconnected via **Thunderbolt Networking**, creating a high-speed, low-latency 40Gbps+ backplane for cluster communication and Rook-Ceph replication.

Iggy uses the [stock proprietary NVIDIA Talos image](plans/talos/2026-10-iggy-stock-nvidia.md) for independent GPU workloads. The historical patched P2P driver is no longer required. Only restart Iggy; never shut it down or use Talos `powercycle` mode.

Deleuze uses Talos v1.14.4 with AMDGPU/KFD at `192.168.42.16`.
See its [installation and hardware verification](plans/talos/2026-10-deleuze.md).

Amnesia is the exception in the fleet: Talos v1.14.2 with a **custom**
`nvidia-open` 615.78.08 extension build — that driver is newer than what Talos
Factory ships for this Talos line, which forces a custom signed kernel module
(see the [Dreamcast README section on it](kubernetes/apps/dreamcast/README.md)) —
plus the `uinput` extension for game input. It is a control plane and the gaming
box at once; see that README for what runs there and why its GPU must not be
preempted.

Rook-Ceph OSDs run on the three NUCs only; `amnesia` deliberately carries no Rook
raw volume.

## 🛠️ Software Stack

### 🚀 Core Infrastructure
- **OS:** [Talos Linux](https://talos.dev) - Immutable, secure, and minimal.
- **GitOps:** [Flux CD](https://fluxcd.io) - Source of truth for all cluster state.
- **Networking:** [Cilium](https://cilium.io) (CNI), [Cloudflare Tunnel](https://www.cloudflare.com/products/tunnel/) (Ingress), [Envoy Gateway](https://gateway.envoyproxy.io/) (L7).
- **DNS:** [Blocky](https://github.com/0xERR0R/blocky) for ad-blocking and [Unifi-DNS](https://github.com/kashalls/external-dns-unifi-webhook).
- **Security:** [SOPS](https://github.com/getsops/sops) + [1Password](https://1password.com/) + [External Secrets](https://external-secrets.io/).

### 💾 Storage
- **Distributed:** [Rook-Ceph](https://rook.io) for HA Block and Object storage.
- **Local:** [OpenEBS](https://openebs.io) for high-performance hostpath volumes.
- **Cloud:** [Garage](https://garagehq.rocks) for distributed S3-compatible storage.
- **Data Protection:** [VolSync](https://volsync.readthedocs.io) and [Kopia](https://kopia.io).

### 📊 Observability
- **Metrics:** [Kube-Prometheus-Stack](https://github.com/prometheus-community/helm-charts) + [Grafana](https://grafana.com).
- **Logging:** [Victoria Logs](https://docs.victoriametrics.com/victorialogs/) + [Fluent-bit](https://fluentbit.io).
- **Health:** [Gatus](https://gatus.io) for status page and alerting.

### 🏠 Home Infrastructure
- **Photos:** [Immich](https://immich.app) (leveraging NVIDIA/Intel GPUs for ML/Transcoding).
- **Finance:** [Actual Budget](https://actualbudget.com).
- **Identity:** [Pocket-ID](https://github.com/pocket-id/pocket-id) for OIDC.
- **Productivity:** [Syncthing](https://syncthing.net), [Obsidian Remote](https://github.com/sytone/obsidian-remote).
- **Databases:** [CloudNative-PG](https://cloudnative-pg.io) (PostgreSQL), [Dragonfly](https://dragonflydb.io) (Redis).

## ⚙️ Automation & Tooling

This repository is optimized for a modern developer experience:

- **[mise](https://mise.jdx.dev):** Manages the entire toolchain (`kubectl`, `flux`, `talosctl`, `yq`, `jq`, etc.) via a single `.mise.toml`.
- **[just](https://github.com/casey/just):** A task runner for complex workflows (bootstrapping, flushing DNS, flux reconciles).
- **[minijinja](https://github.com/mitsuhiko/minijinja):** Used for templating Talos machine configurations with **1Password (op)** for secret injection.
- **[jujutsu (jj)](https://github.com/martinvonz/jj):** Used for advanced version control and commit management.
- **[Renovate](https://www.mend.io/renovate):** Keeps the entire cluster updated by opening PRs for images, charts, and CLI tools.

## 📂 Repository Structure & Patterns

The cluster follows a strictly organized, modular structure designed for maximum composability and minimal repetition.

### 🏛️ Organizational Logic
- **`kubernetes/apps/`**: Where the logic lives. Applications are grouped by functional namespace.
  - **Why is Envoy not in `network/`?** High-level infrastructure like `envoy-system`, `flux-system`, and `observability` are kept separate from standard applications to isolate the "cluster control plane" from user-facing services. This prevents circular dependencies and ensures core routing is established before standard apps are reconciled.
- **`kubernetes/components/`**: Inspired by the modular approach of **aclerici38**, these are reusable Kustomize snippets. They allow us to "mix in" common features like `volsync` backups, `external-secrets` injection, or specific ingress patterns without duplicating YAML.
- **`kubernetes/flux/`**: The entry point. This directory contains the `Kustomization` resources that Flux uses to discover and apply the rest of the cluster.

### 🧱 Composable App Pattern
Adding a new application follows a standard, repeatable pattern that ensures consistency across the cluster:

1. **Namespace**: Defined once in `ns.yaml` within the app's parent directory.
2. **App Directory**: Contains `kustomization.yaml` and the `app/` folder (standard `HelmRelease` + `ks.yaml`).
3. **Components**: Leveraging aclerici38's philosophy, apps "reach back" to `../../components` to pull in boilerplate:
   ```yaml
   # Example Kustomization
   components:
     - ../../components/volsync
     - ../../components/external-secret
   ```

```text
.
├── kubernetes/           # Main cluster manifests
│   ├── apps/             # Application definitions (organized by namespace)
│   ├── bootstrap/        # CRDs and initial cluster resources
│   ├── components/       # Reusable, composable Kustomize components
│   └── flux/             # Flux CD bootstrapping and sync logic
├── plans/                # Design docs and benchmark summaries
├── scripts/              # Helper scripts for DNS, Talos, Flate, and validation
├── services/             # Custom container builds (in-cluster BuildKit -> LAN Zot)
├── talos/                # Talos Linux machine configurations (Jinja2) and schematics
└── ...
```

## 🤝 Thanks & Credits

The architecture of Cogito is a reflection of the shared patterns and structural logic developed by the [Home Operations](https://github.com/home-operations) community. I've drawn heavily on the work of these individuals:

- [onedr0p/home-ops](https://github.com/onedr0p/home-ops)
- [bjw-s/home-ops](https://github.com/bjw-s/home-ops)
- [aclerici38](https://github.com/aclerici38)
- [bo0tzz](https://github.com/bo0tzz)
- [joryirving](https://github.com/joryirving)
- [jjgadgets](https://github.com/jjgadgets)

---

*“I think, therefore I am. I automate, therefore I relax.”*
