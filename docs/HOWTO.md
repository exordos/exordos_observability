# How to Use the Exordos Observability Element

This guide covers common operations: creating Victoria/Grafana instances,
configuring Grafana authentication (password or OIDC), adding datasources
and dashboards, and the available dashboard source kinds. All examples use
manifest declarations — the same approach used by `observability.yaml.j2`
and `example_observability.yaml.j2`.

For the full design rationale and architecture, see
[`DESIGN.md`](DESIGN.md). For build/test/lint commands and coding
conventions, see [`AGENTS.md`](AGENTS.md).

## Table of contents

- [Prerequisites](#prerequisites)
- [How to create a Victoria instance](#how-to-create-a-victoria-instance)
- [How to create a Grafana instance](#how-to-create-a-grafana-instance)
- [Grafana authentication methods](#grafana-authentication-methods)
- [How to add a datasource to Grafana](#how-to-add-a-datasource-to-grafana)
- [How to add a dashboard to Grafana](#how-to-add-a-dashboard-to-grafana)
- [Dashboard source kinds](#dashboard-source-kinds)
- [How to wire Victoria + Grafana together](#how-to-wire-victoria--grafana-together)
- [How to reference resources from another manifest](#how-to-reference-resources-from-another-manifest)
- [Nginx dashboard](#nginx-dashboard)
- [Element status dashboard](#element-status-dashboard)
- [Compute dashboard](#compute-dashboard)
- [Platform alerting](#platform-alerting)

---

## Prerequisites

The `victoriaaas` and `grafanaaas` elements must be installed in the
Exordos Core installation. Both are registered as MetaPaaS plugins and
expose their resource collections under:

- `$victoriaaas.types.victoria.instances` — Victoria instances
- `$victoriaaas.types.victoria.versions` — Victoria DP image catalog
- `$grafanaaas.types.grafana.instances` — Grafana instances
- `$grafanaaas.types.grafana.versions` — Grafana DP image catalog
- `$grafanaaas.types.grafana.dashboards` — Dashboard artifacts (top-level)

Every manifest that creates instances needs to import a version from the
plugin's version catalog. See the `imports:` section in any example below.

**Fixed UUIDs used across all manifests in this repo:**

| UUID | Meaning |
| ------ | --------- |
| `4d657461-0000-0000-0000-000000000002` | MetaPaaS project (IAM permissions live here) |
| `726f6c65-0000-0000-0000-000000000002` | Owner role (binds permissions to users) |
| `12345678-c625-4fee-81d5-f691897b8142` | EM project id (goes in `project_id` fields and version `description`) |

---

## How to create a Victoria instance

A Victoria instance runs VictoriaMetrics (metrics, port 8428) and
VictoriaLogs (logs, port 9428) on a single node with three disks: root,
metrics data, and logs data. VictoriaMetrics/VictoriaLogs bind to
`127.0.0.1`, so they are only reachable through **vmauth** — a reverse
proxy on the same node that enforces read authentication and leaves the
write path open for agents. The `vmauth` field is **required** and
configures that proxy.

```yaml
resources:
  # vmauth Basic Auth password for the read-only grafana-reader user.
  # Referenced by both the Victoria instance (delivered into vmauth.yaml)
  # and any Grafana datasource that reads from this Victoria instance.
  $core.secret.passwords:
    vmauth_reader_password:
      name: "vmauth_reader_password"
      description: "vmauth Basic Auth password for Grafana reader"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      method: "AUTO_URL_SAFE"
      constructor:
        kind: plain
      default_length: 32

  $victoriaaas.types.victoria.instances:
    my_victoria:
      name: "my-victoria"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      cpu: 2
      ram: 2048
      metrics_disk_size: 20        # GB
      logs_disk_size: 20           # GB
      retention_period: "30d"      # e.g. "7d", "30d", "90d"
      replicas: 1                  # Phase 1: single-node only
      vmauth:
        kind: basic
        username: "grafana-reader"
        password: $core.secret.passwords.$vmauth_reader_password:value
      version_ref: $my_manifest.imports.$victoria_v1:version_ref

imports:
  victoria_v1:
    element: "$victoriaaas"
    kind: "resource"
    link: "$victoriaaas.types.victoria.versions.$v1"
```

**Fields:**

| Field | Type | Required | Description |
| ------- | ------ | ---------- | ------------- |
| `name` | string | yes | Instance name (1–255 chars) |
| `project_id` | UUID | yes | EM project id |
| `cpu` | int | yes | 1–128 cores |
| `ram` | int | yes | 512–1073741824 MB |
| `metrics_disk_size` | int | yes | 8–1073741824 GB (shrink not supported) |
| `logs_disk_size` | int | yes | 8–1073741824 GB (shrink not supported) |
| `retention_period` | string | no | Default: `30d` |
| `replicas` | int | no | Locked to 1 (single-node mode) |
| `vmauth` | kind model | yes | vmauth reader auth (see below) |
| `version_ref` | string | yes | From the version catalog import |

**`vmauth` auth kinds** (polymorphic, selected by `kind`):

| Kind | Fields | Description |
| ------ | -------- | ------------- |
| `basic` | `username` (1–128), `password` (1–256) | HTTP Basic Auth rendered into `vmauth.yaml`. Grafana datasources reference the same pair to authenticate read requests. |

**Read-only fields** (populated by the infra builder):

| Field | Description |
| ------- | ------------- |
| `status` | `NEW` → `IN_PROGRESS` → `ACTIVE` |
| `ipsv4` | List of node IP addresses |
| `metrics_endpoint` | `http://<ip>:8428` — vmauth proxy, use as Grafana datasource URL |
| `logs_endpoint` | `http://<ip>:8428` — vmauth proxy, use as Grafana datasource URL |

> **Note:** `metrics_endpoint` and `logs_endpoint` point at vmauth (same
> ports), which proxies read requests to localhost VM/VL and enforces
> Basic Auth. They are plain scalar strings (not list fields), so they
> can be referenced directly in manifests with `$path:field` syntax. This
> is deliberate — no manifest pattern in the platform dereferences a list
> field directly.

---

## How to create a Grafana instance

A Grafana instance runs Grafana on a single node with one root disk.
Grafana authentication is configured via the polymorphic `auth` field
(see [Grafana authentication methods](#grafana-authentication-methods)
below). The simplest option is a built-in admin password.

```yaml
resources:
  # The admin password must be sourced from the Core Secret Manager.
  $core.secret.passwords:
    my_grafana_password:
      name: "my_grafana_password"
      description: "Grafana admin password"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      method: "AUTO_URL_SAFE"
      constructor:
        kind: plain
      default_length: 32

  $grafanaaas.types.grafana.instances:
    my_grafana:
      name: "my-grafana"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      cpu: 2
      ram: 2048
      root_disk_size: 20           # GB
      data_disk_size: 10           # GB, persistent /var/lib/grafana
      replicas: 1                  # Phase 1: single-node only
      auth:
        kind: password
        password: $core.secret.passwords.$my_grafana_password:value
      version_ref: $my_manifest.imports.$grafana_v13:version_ref

imports:
  grafana_v13:
    element: "$grafanaaas"
    kind: "resource"
    link: "$grafanaaas.types.grafana.versions.$v13"
```

**Fields:**

| Field | Type | Required | Description |
| ------- | ------ | ---------- | ------------- |
| `name` | string | yes | Instance name (1–255 chars) |
| `project_id` | UUID | yes | EM project id |
| `cpu` | int | yes | 1–128 cores |
| `ram` | int | yes | 512–1073741824 MB |
| `root_disk_size` | int | yes | 8–1073741824 GB |
| `data_disk_size` | int | no | 8–1073741824 GB, default 10. Persistent disk for `/var/lib/grafana` (sqlite db, admin password) — survives DP image updates. Grow-only |
| `replicas` | int | no | Locked to 1 (single-node mode) |
| `auth` | kind model | yes | Grafana auth (password or oidc — see below) |
| `version_ref` | string | yes | From the version catalog import |

**Read-only fields:**

| Field | Description |
| ------- | ------------- |
| `status` | `NEW` → `IN_PROGRESS` → `ACTIVE` |
| `ipsv4` | List of node IP addresses |
| `ui_url` | Grafana UI URL |

> **Note:** `auth` is `HIDDEN` in API responses — no client, including
> the functional test suite, can retrieve the password or OIDC client
> secret after creation.

---

## Grafana authentication methods

The `auth` field on a Grafana instance is a polymorphic kind model with
two implementations (`controlplane/dm/auth.py`):

### `password` — built-in admin password

Renders `GF_SECURITY_ADMIN_PASSWORD` from the `password` field. Use this
for standalone deployments without a central identity provider.

```yaml
auth:
  kind: password
  password: $core.secret.passwords.$my_grafana_password:value
```

| Field | Type | Required | Description |
| ------- | ------ | ---------- | ------------- |
| `password` | string | yes | 1–256 chars, sourced from `$core.secret.passwords` |

### `oidc` — generic OAuth/OIDC provider

Renders the `GF_AUTH_GENERIC_OAUTH_*` environment variables so users
authenticate through a central identity provider (e.g. Core IAM). The
admin password is **not** delivered by the control plane — it is derived
deterministically from the OIDC `client_secret` (a SHA-256 hash, private,
not exposed via API) so it is stable across reconciliation ticks but not
predictable from public instance data. Nobody is expected to use it for
login; all users authenticate via OIDC.

```yaml
auth:
  kind: oidc
  client_id: $core.iam.clients.$grafana_oidc:client_id
  client_secret: $core.secret.passwords.$grafana_oidc_client_secret:value
  auth_url: f"{$core.vs.variables.$var_core_api_url:value}/api/core/v1/iam/idp/{$core.iam.idp.$grafana_idp:uuid}/actions/authorize/invoke"
  token_url: f"{$core.vs.variables.$var_core_api_url:value}/api/core/v1/iam/clients/{$core.iam.clients.$grafana_oidc:uuid}/actions/get_token/invoke"
  api_url: f"{$core.vs.variables.$var_core_api_url:value}/api/core/v1/iam/clients/{$core.iam.clients.$grafana_oidc:uuid}/actions/userinfo"
  root_url: $core.vs.variables.$var_grafana_root_url:value
  scopes: "openid profile email"
```

| Field | Type | Required | Description |
| ------- | ------ | ---------- | ------------- |
| `client_id` | string | yes | 1–128 chars, IAM client id |
| `client_secret` | string | yes | 1–256 chars, from `$core.secret.passwords` |
| `auth_url` | string | yes | 1–2048 chars, OIDC authorization endpoint |
| `token_url` | string | yes | 1–2048 chars, token exchange endpoint |
| `api_url` | string | yes | 1–2048 chars, UserInfo endpoint |
| `root_url` | string | yes | 1–2048 chars, public base URL of Grafana (`GF_SERVER_ROOT_URL`); must match the IAM Idp callback |
| `scopes` | string | no | Default: `openid profile email` (max 256 chars) |

A full OIDC setup also requires an IAM client, an Idp with a callback
URL matching Grafana's `/login/generic_oauth` path, and the secret —
see `observability.yaml.j2` for the complete wiring.

---

## How to add a datasource to Grafana

Datasources are child resources of a Grafana instance. They are declared
under `$grafanaaas.types.grafana.instances.$<instance>.datasources`.

Two datasource types are supported:

| Type | Use case |
| ------ | ---------- |
| `prometheus` | VictoriaMetrics or any Prometheus-compatible backend |
| `victoriametrics-logs-datasource` | VictoriaLogs (native plugin, not Loki-compatible) |

```yaml
resources:
  $grafanaaas.types.grafana.instances.$my_grafana.datasources:
    metrics_ds:
      name: "victoria-metrics"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      instance: $grafanaaas.types.grafana.instances.$my_grafana:uuid
      type: "prometheus"
      url: $victoriaaas.types.victoria.instances.$my_victoria:metrics_endpoint
      is_default: true
      auth:
        kind: basic
        username: "grafana-reader"
        password: $core.secret.passwords.$vmauth_reader_password:value
    logs_ds:
      name: "victoria-logs"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      instance: $grafanaaas.types.grafana.instances.$my_grafana:uuid
      type: "victoriametrics-logs-datasource"
      url: $victoriaaas.types.victoria.instances.$my_victoria:logs_endpoint
      is_default: false
      auth:
        kind: basic
        username: "grafana-reader"
        password: $core.secret.passwords.$vmauth_reader_password:value
```

**Fields:**

| Field | Type | Required | Description |
| ------- | ------ | ---------- | ------------- |
| `name` | string | yes | Datasource name in Grafana (1–255 chars) |
| `project_id` | UUID | yes | EM project id |
| `instance` | UUID | yes | Parent Grafana instance UUID |
| `type` | enum | yes | `prometheus` or `victoriametrics-logs-datasource` |
| `url` | string | yes | Backend URL (1–512 chars) |
| `is_default` | bool | no | Default: `false` |
| `auth` | kind model | no | Datasource auth (see below); omit for unauthenticated backends |

**`auth` kinds** (polymorphic, selected by `kind`, `controlplane/dm/datasource_auth.py`):

| Kind | Fields | Description |
| ------ | -------- | ------------- |
| `basic` | `username` (1–128), `password` (1–256) | HTTP Basic Auth rendered as `basicAuth`/`basicAuthUser`/`secureJsonData.basicAuthPassword` in the Grafana provisioning YAML |

The `url` field is the cross-plugin wiring point — it typically references
a Victoria instance's `metrics_endpoint` or `logs_endpoint` via
`$path:field` syntax. When the Victoria instance is protected by vmauth
Basic Auth, the datasource `auth` must carry the same `username`/`password`
pair so Grafana can authenticate its read requests.

> **Note:** VictoriaLogs does **not** expose a Loki-compatible API, so the
> native `victoriametrics-logs-datasource` Grafana plugin is required
> (installed in the DP image via `grafana cli plugins install`).

---

## How to add a dashboard to Grafana

Adding a dashboard is a two-step process:

1. **Declare a dashboard artifact** — a top-level resource that stores the
   dashboard definition and how to fetch it (`$grafanaaas.types.grafana.dashboards`).
2. **Bind the artifact to a Grafana instance** — a child resource that
   references the artifact's `version_ref` and specifies which Grafana
   folder to place it in (`$grafanaaas.types.grafana.instances.$<instance>.dashboards`).

```yaml
resources:
  # Step 1: dashboard artifact (where to fetch the dashboard JSON from)
  $grafanaaas.types.grafana.dashboards:
    my_dashboard:
      name: "my-dashboard"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      source:
        kind: bundled              # see "Dashboard source kinds" below
        dashboard_id: 1860
        revision: 31

  # Step 2: bind the artifact to a Grafana instance
  $grafanaaas.types.grafana.instances.$my_grafana.dashboards:
    my_dashboard_binding:
      name: "my-dashboard"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      instance: $grafanaaas.types.grafana.instances.$my_grafana:uuid
      folder: ""                   # empty = root folder
      version_ref: $grafanaaas.types.grafana.dashboards.$my_dashboard:version_ref
```

**Binding fields:**

| Field | Type | Required | Description |
| ------- | ------ | ---------- | ------------- |
| `name` | string | yes | Dashboard name in Grafana (1–255 chars) |
| `project_id` | UUID | yes | EM project id |
| `instance` | UUID | yes | Parent Grafana instance UUID |
| `folder` | string | no | Grafana folder name (empty = root) |
| `version_ref` | string | yes | From the dashboard artifact's `version_ref` |

The builder resolves the `version_ref`, fetches the dashboard content from
the artifact's source, and provisions it on the Grafana DP node as a JSON
file under `/var/lib/grafana/dashboards/exordos/<folder>/`. When the
`version_ref` changes (e.g. a new dashboard revision), the builder
re-fetches and re-provisions automatically.

---

## Dashboard source kinds

The `source` field on a dashboard artifact is polymorphic — it uses a
kind model selector with three implementations
(`controlplane/dm/sources.py`):

### `bundled` — Grafana community catalog

Downloads a dashboard from the Grafana community catalog by its numeric ID.

```yaml
source:
  kind: bundled
  dashboard_id: 1860      # numeric ID from grafana.com
  revision: 31            # specific revision
```

- **Digest:** `grafana_{dashboard_id}_{revision}`
- **Fetch URL:** `https://grafana.com/api/dashboards/{id}/revisions/{rev}/download`
- **Use case:** Pre-built community dashboards (e.g. Node Exporter Full #1860)

### `urn` — Core repo artifact

Fetches dashboard JSON from an Exordos Core repo artifact, resolved by URN
(`urn:artifacts:<uuid>`) against Core's `RepoArtifact` registry. The control
plane never fetches an arbitrary caller-supplied URL for this source kind —
the URN can only resolve to an artifact a trusted `Repository` has already
indexed, which is why this replaced the old `url` source kind (SSRF risk).

```yaml
source:
  kind: urn
  urn: "urn:artifacts:12345678-1234-1234-1234-123456789012"
```

- **Digest:** the URN itself
- **Use case:** Dashboards published by another element/repository as a
  trusted platform artifact (e.g. that element's own build publishes a
  dashboard JSON artifact under this URN)

### `raw` — inline JSON

Stores the dashboard JSON inline in the manifest.

```yaml
source:
  kind: raw
  content:
    title: "My Dashboard"
    panels:
      - type: "stat"
        title: "Total Requests"
        targets:
          - expr: "rate(http_requests_total[5m])"
    # ... full Grafana dashboard JSON schema
```

- **Digest:** SHA-256 of the stable JSON serialization
- **Use case:** Custom dashboards defined directly in the manifest

### Caching

All source kinds cache their fetched content in memory after the first
successful fetch (`AbstractDashboardSource._cached_dashboard`). Repeated
builder iterations don't re-fetch from external providers. The cache is
per-object and not persisted — if the builder process restarts, the next
iteration re-fetches.

---

## How to wire Victoria + Grafana together

When both instances are declared in the same manifest, datasource `url`
fields can reference the Victoria instance's endpoints directly via
intra-manifest `$path:field` syntax — no `imports:` entry needed.

This example mirrors `observability.yaml.j2`: Victoria is protected by
vmauth Basic Auth, and the Grafana datasources carry the same
`username`/`password` pair to authenticate read requests.

```yaml
resources:
  # vmauth Basic Auth password — shared by the Victoria instance and
  # the Grafana datasources that read from it.
  $core.secret.passwords:
    vmauth_reader_password:
      name: "vmauth_reader_password"
      description: "vmauth Basic Auth password for Grafana reader"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      method: "AUTO_URL_SAFE"
      constructor:
        kind: plain
      default_length: 32

  $victoriaaas.types.victoria.instances:
    victoria:
      name: "victoria"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      cpu: 2
      ram: 2048
      metrics_disk_size: 20
      logs_disk_size: 20
      retention_period: "30d"
      replicas: 1
      vmauth:
        kind: basic
        username: "grafana-reader"
        password: $core.secret.passwords.$vmauth_reader_password:value
      version_ref: $my_manifest.imports.$victoria_v1:version_ref

  $core.secret.passwords:
    grafana_admin_password:
      name: "grafana_admin_password"
      description: "Grafana admin password"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      method: "AUTO_URL_SAFE"
      constructor:
        kind: plain
      default_length: 32

  $grafanaaas.types.grafana.instances:
    grafana:
      name: "grafana"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      cpu: 2
      ram: 2048
      root_disk_size: 20
      data_disk_size: 10
      replicas: 1
      auth:
        kind: password
        password: $core.secret.passwords.$grafana_admin_password:value
      version_ref: $my_manifest.imports.$grafana_v13:version_ref

  # Datasources reference the Victoria instance's endpoints directly
  # and authenticate with the same vmauth Basic Auth pair.
  $grafanaaas.types.grafana.instances.$grafana.datasources:
    victoria_metrics_ds:
      name: "victoria-metrics"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      instance: $grafanaaas.types.grafana.instances.$grafana:uuid
      type: "prometheus"
      url: $victoriaaas.types.victoria.instances.$victoria:metrics_endpoint
      is_default: true
      auth:
        kind: basic
        username: "grafana-reader"
        password: $core.secret.passwords.$vmauth_reader_password:value
    victoria_logs_ds:
      name: "victoria-logs"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      instance: $grafanaaas.types.grafana.instances.$grafana:uuid
      type: "victoriametrics-logs-datasource"
      url: $victoriaaas.types.victoria.instances.$victoria:logs_endpoint
      is_default: false
      auth:
        kind: basic
        username: "grafana-reader"
        password: $core.secret.passwords.$vmauth_reader_password:value

  # Dashboard artifact + binding
  $grafanaaas.types.grafana.dashboards:
    node_exporter_full:
      name: "node-exporter-full"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      source:
        kind: bundled
        dashboard_id: 1860
        revision: 31

  $grafanaaas.types.grafana.instances.$grafana.dashboards:
    node_exporter:
      name: "node-exporter-full"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      instance: $grafanaaas.types.grafana.instances.$grafana:uuid
      folder: ""
      version_ref: $grafanaaas.types.grafana.dashboards.$node_exporter_full:version_ref

imports:
  victoria_v1:
    element: "$victoriaaas"
    kind: "resource"
    link: "$victoriaaas.types.victoria.versions.$v1"
  grafana_v13:
    element: "$grafanaaas"
    kind: "resource"
    link: "$grafanaaas.types.grafana.versions.$v13"
```

This is the pattern used by `observability.yaml.j2` (which additionally
uses OIDC auth for Grafana and variable-backed disk sizes — the sizes
are selector variables set via `$core.vs.values` so they can be
overridden in one place; see the manifest for the full version).

---

## How to reference resources from another manifest

If your manifest is in a different element and wants to attach resources
to an instance owned by another manifest, use the `imports:` section to
bring in the instance, then reference it.

### Adding a datasource

```yaml
resources:
  # Add a datasource to a Grafana instance declared in the observability
  # element's manifest. The nested collection is addressed through the
  # import, not the original resource path.
  $my_manifest.imports.$grafana_instance.datasources:
    extra_ds:
      name: "external-prometheus"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      instance: $my_manifest.imports.$grafana_instance:uuid
      type: "prometheus"
      url: "http://10.20.0.50:9090"
      is_default: false

imports:
  grafana_instance:
    element: "$observability"
    kind: "resource"
    link: "$grafanaaas.types.grafana.instances.$grafana"
```

### Adding a dashboard

```yaml
resources:
  # Step 1: declare the dashboard artifact (where to fetch the JSON from)
  $grafanaaas.types.grafana.dashboards:
    custom_dashboard:
      name: "custom-dashboard"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      source:
        kind: raw
        content:
          title: "Custom Dashboard"
          panels:
            - type: "stat"
              title: "Total Requests"
              targets:
                - expr: "rate(http_requests_total[5m])"

  # Step 2: bind the artifact to the external Grafana instance
  $my_manifest.imports.$grafana_instance.dashboards:
    custom_dashboard_binding:
      name: "custom-dashboard"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      instance: $my_manifest.imports.$grafana_instance:uuid
      folder: "Custom"
      version_ref: $grafanaaas.types.grafana.dashboards.$custom_dashboard:version_ref

imports:
  grafana_instance:
    element: "$observability"
    kind: "resource"
    link: "$grafanaaas.types.grafana.instances.$grafana"
```

The `exports:` section in `observability.yaml.j2` exposes both the
Victoria and Grafana instances for this purpose.

Two details that are easy to get wrong:

- **The import `link` is the exported resource's own link, not the
  export path.** `observability.yaml.j2` exports `grafana_instance`
  with `link: "$grafanaaas.types.grafana.instances.$grafana"` — that
  same string goes verbatim into the importing manifest's `imports:
  grafana_instance: link:`. The platform forms the lookup key as
  `$<element>.<link>` internally; writing `$observability.exports.$grafana_instance`
  here produces a doubled `$observability.$observability.exports...` key
  that matches no export and fails at install time.
- **Nested collections on an imported resource are addressed through
  the import, not the original resource path.** A datasource or
  dashboard binding on an imported Grafana instance is declared as
  `$<your_manifest>.imports.$<import_name>.datasources` / `.dashboards`,
  not `$grafanaaas.types.grafana.instances.$<something>.datasources`.
  The imported resource is registered in the element engine under
  `$<your_manifest>.imports.$<import_name>`, and the manifest link
  resolver looks it up there.

---

## Nginx dashboard

The `nginx_dashboard` element (see `exordos/manifests/nginx_dashboard.yaml.j2`)
binds the **Nginx** dashboard (`dashboards/nginx.json`, uid `exordos-nginx`)
to the shared Grafana instance under the **Nginx** folder. It only provides
the **visualization**: the data comes from the machines running Nginx, and
this section covers getting it there.

The dashboard has two data sources:

| Data | Panels | Needed |
|---|---|---|
| Access log in VictoriaLogs | Overview, Traffic, Errors, Performance, Clients, Access log | yes |
| `nginx-prometheus-exporter` metrics in VictoriaMetrics | Connections | yes |
| Error log in VictoriaLogs | Error log | opt-in |
| Client network field of the access log | Client networks, Top client networks | opt-in |

The access log is what answers "which domain, which errors, how slow, who":
the exporter only reads `stub_status`, a handful of server-wide counters
without domains, status codes or clients. The two opt-ins carry client
addresses and are off by default, see [What gets logged](#what-gets-logged).

The data paths are:

```
nginx access/error log → syslog (/dev/log) → journald → systemd-journal-upload
    → vlagent (:9429) → http://<OBS_HOST>:8428/insert/native (vmauth, anonymous write)
    → VictoriaLogs → Grafana (VictoriaLogs datasource)

nginx stub_status → nginx-prometheus-exporter (:9113) → vmagent (scrape)
    → remote_write http://<OBS_HOST>:8428/api/v1/write (vmauth, anonymous write)
    → VictoriaMetrics → Grafana (prometheus datasource)
```

VictoriaMetrics and VictoriaLogs do **not** pull anything on their own:
everything is pushed to the vmauth write endpoint on port `8428`, which is
open for anonymous writes (see the `unauthorized_user` block in the Victoria
infra config). The agents that push are **vlagent** (logs) and **vmagent**
(metrics).

Nginx writes its log lines to syslog, so they land in journald with
`SYSLOG_IDENTIFIER=nginx_access` (or `nginx_error`) and the node's hostname as
`_HOSTNAME`. The dashboard's **Node** variable lists these hostnames; they
must match the `instance` label of the exporter metrics, which is why the
scrape job below sets `instance` to the hostname.

### Prerequisites

- The `observability` element is deployed, so the Victoria backend exists.
- The machine can reach the Victoria write endpoint. The backend host
  is called `OBS_HOST` and defaults to the realm-internal DNS name
  `victoria-storage.local.genesis-core.tech`:
  - **Inside the realm** — that name resolves; the default works as-is.
  - **Outside the realm** — the name will not resolve. Set `OBS_HOST` to a
    reachable address of the Victoria DP node. The instance's
    `metrics_endpoint` is `http://<ip>:8428`, so `OBS_HOST` is that `<ip>`
    (or a DNS name that resolves to it).

    vmauth on `:8428` speaks plain HTTP (TLS is planned, see
    [`DESIGN-victoria-auth.md`](DESIGN-victoria-auth.md)), and writes are
    anonymous. Inside the realm the traffic stays on the platform network;
    from outside it, route it over a trusted link (VPN or a private network)
    rather than the open internet, since the logs and metrics can be read or
    altered on the way.
- Nginx runs under systemd with journald owning `/dev/log` (the default on
  Ubuntu and Debian). An Nginx in a container writes to its own `/dev/log`,
  not to the host journal, and is not covered here.

To tell which part below applies:

```bash
systemctl is-enabled exordos-vlagent systemd-journal-upload   # both enabled → Part A, else Part B
readlink -f /dev/log      # /run/systemd/journal/dev-log → journald owns it
```

### Part A — the machine already runs the Exordos base image

Nodes built from `eci_base` (`exordos-base`) already ship `vlagent`,
`systemd-journal-upload`, `vmagent` and `node_exporter`. journald is
already shipped to VictoriaLogs, so the logs need nothing beyond the Nginx
configuration below. For the metrics you only add a Nginx scrape job.

1. Add the Nginx job to the **template** file
   `/etc/exordos_observability/vmagent_scrape.yml.tpl` (append under
   `scrape_configs:`):

   ```yaml
     - job_name: "nginx"
       scrape_interval: 15s
       static_configs:
         - targets: ["127.0.0.1:9113"]
           labels:
             instance: "__HOSTNAME__"
   ```

   > **Edit the `.tpl`, not the rendered `vmagent_scrape.yml`.** The unit's
   > `ExecStartPre` re-renders `vmagent_scrape.yml` from the `.tpl` on every
   > start (`sed "s/__HOSTNAME__/$(hostname)/" …`), so any direct edit to the
   > rendered file is lost on the next restart/reboot. The `instance:
   > "__HOSTNAME__"` label is the node's hostname, the same value journald
   > writes as `_HOSTNAME`, so the logs and the metrics of a node meet in the
   > dashboard's **Node** variable.

2. Continue with [Set up Nginx logging](#set-up-nginx-logging),
   [Set up the exporter](#set-up-the-exporter), then
   [Apply and verify](#apply-and-verify).

### Part B — the machine has no agent (bare host)

Install `vmagent`, `vlagent` and `systemd-journal-upload` from scratch,
reusing the `eci_base` file layout.

1. Install the `vmagent` and `vlagent` binaries (pinned to the versions the
   base image uses) and `systemd-journal-upload`:

   ```bash
   VM_VERSION="v1.131.0"
   VL_VERSION="v1.51.0"
   curl -fsSL -o /tmp/vmutils.tar.gz \
     "https://github.com/VictoriaMetrics/VictoriaMetrics/releases/download/${VM_VERSION}/vmutils-linux-amd64-${VM_VERSION}.tar.gz"
   curl -fsSL -o /tmp/vlutils.tar.gz \
     "https://github.com/VictoriaLogs/VictoriaLogs/releases/download/${VL_VERSION}/vlutils-linux-amd64-${VL_VERSION}.tar.gz"
   tar -xzf /tmp/vmutils.tar.gz -C /tmp
   tar -xzf /tmp/vlutils.tar.gz -C /tmp
   sudo install -m 0755 /tmp/vmagent-prod /usr/bin/vmagent
   sudo install -m 0755 /tmp/vlagent-prod /usr/bin/vlagent
   sudo apt-get install -y systemd-journal-remote   # ships systemd-journal-upload
   ```

2. Create the config directory and the backend host file
   `/etc/exordos_observability/observability.conf`:

   ```bash
   sudo mkdir -p /etc/exordos_observability
   ```

   ```ini
   # Observability backend host (VictoriaMetrics + VictoriaLogs). Set to a
   # reachable address. Inside the realm the default resolves; outside it,
   # use the Victoria DP node IP/DNS from the instance's metrics_endpoint
   # (http://<ip>:8428).
   OBS_HOST=victoria-storage.local.genesis-core.tech
   ```

3. Create the scrape template `/etc/exordos_observability/vmagent_scrape.yml.tpl`
   (Nginx only — add more jobs if you also want node metrics):

   ```yaml
   scrape_configs:
     - job_name: "nginx"
       scrape_interval: 15s
       static_configs:
         - targets: ["127.0.0.1:9113"]
           labels:
             instance: "__HOSTNAME__"
   ```

4. Create the systemd unit `/etc/systemd/system/exordos-vmagent.service`:

   ```ini
   [Unit]
   Description=Exordos vmagent (VictoriaMetrics metrics agent)
   After=network-online.target
   Wants=network-online.target

   [Service]
   Type=simple
   Environment=OBS_HOST=victoria-storage.local.genesis-core.tech
   EnvironmentFile=-/etc/exordos_observability/observability.conf
   ExecStartPre=/bin/sh -c 'sed "s/__HOSTNAME__/$(hostname)/" /etc/exordos_observability/vmagent_scrape.yml.tpl > /etc/exordos_observability/vmagent_scrape.yml'
   ExecStart=/usr/bin/vmagent \
       -promscrape.config=/etc/exordos_observability/vmagent_scrape.yml \
       -remoteWrite.url=http://${OBS_HOST}:8428/api/v1/write \
       -httpListenAddr=127.0.0.1:8430
   Restart=on-failure
   RestartSec=5s
   TimeoutStopSec=10
   NoNewPrivileges=true
   ProtectHome=true
   PrivateTmp=true

   [Install]
   WantedBy=multi-user.target
   ```

5. Create the systemd unit `/etc/systemd/system/exordos-vlagent.service`:

   ```ini
   [Unit]
   Description=Exordos vlagent (VictoriaLogs logs agent)
   After=network-online.target
   Wants=network-online.target

   [Service]
   Type=simple
   Environment=OBS_HOST=victoria-storage.local.genesis-core.tech
   EnvironmentFile=-/etc/exordos_observability/observability.conf
   ExecStart=/usr/bin/vlagent \
       -remoteWrite.url=http://${OBS_HOST}:8428/insert/native \
       -httpListenAddr=127.0.0.1:9429
   Restart=on-failure
   RestartSec=5s
   TimeoutStopSec=10
   NoNewPrivileges=true
   ProtectHome=true
   PrivateTmp=true

   [Install]
   WantedBy=multi-user.target
   ```

   > The base-image units also wait for `OBS_HOST` to resolve before
   > starting (`ExecStartPre=…/exordos-observability-wait-dns.sh`). It is
   > omitted here — `Restart=on-failure` retries until DNS is up.

6. Point `systemd-journal-upload` at vlagent: `/etc/systemd/journal-upload.conf`

   ```ini
   [Upload]
   URL=http://127.0.0.1:9429/insert/journald
   ```

   and start it after vlagent with a drop-in
   `/etc/systemd/system/systemd-journal-upload.service.d/exordos-vlagent.conf`:

   ```ini
   [Unit]
   After=exordos-vlagent.service
   Wants=exordos-vlagent.service
   ```

   This ships the whole journal of the machine, not only Nginx, the same as
   on the base image.

7. Enable and start them:

   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now exordos-vmagent exordos-vlagent systemd-journal-upload
   ```

### Set up Nginx logging

These steps are the same for Part A and Part B.

1. Create `/etc/nginx/conf.d/exordos-logging.conf`. Files in `conf.d/` are
   included in the `http` block by the stock `nginx.conf` of Ubuntu and
   Debian:

   ```nginx
   # Exordos Nginx dashboard: access log as JSON to journald
   # (SYSLOG_IDENTIFIER=nginx_access), shipped to VictoriaLogs.

   # Path without the query string: tokens and personal data often live in it.
   map $request_uri $exordos_path {
       "~^(?<p>[^?]*)"  $p;
   }

   # Referer reduced to its host.
   map $http_referer $exordos_referer_host {
       "~^[a-zA-Z][a-zA-Z0-9+.-]*://(?<h>[^/:?#]+)"  $h;
       default                                     "";
   }

   # Client network: off by default, nothing about the client is logged.
   # See "Optional: client networks".
   map $remote_addr $exordos_client_net {
       default "";
   }

   log_format exordos_json escape=json
       '{"server":"$server_name","host":"$host","method":"$request_method",'
       '"path":"$exordos_path","protocol":"$server_protocol","status":"$status",'
       '"bytes_sent":"$body_bytes_sent","request_time":"$request_time",'
       '"upstream":"$upstream_addr","upstream_status":"$upstream_status",'
       '"upstream_response_time":"$upstream_response_time",'
       '"referer_host":"$exordos_referer_host","user_agent":"$http_user_agent",'
       '"client_net":"$exordos_client_net"}';

   access_log syslog:server=unix:/dev/log,tag=nginx_access,nohostname exordos_json;
   ```

   This `access_log` adds to the `access_log` of the stock `nginx.conf`, so
   the local file log keeps working. A `server` or `location` that sets its
   own `access_log` does not inherit it: add the same `access_log` line
   there. To find them:

   ```bash
   grep -rn "access_log" /etc/nginx/sites-enabled/ /etc/nginx/conf.d/
   ```

   Every match other than `access_log off` and the line above needs it.

   The dashboard groups by `server` (the `server_name` the request matched)
   rather than by `host` (the `Host` header): an attacker controls the
   header, so grouping by it would give every random value its own series.
   A `server` block without `server_name` logs an empty `server`.

2. Lift the journald rate limit for Nginx. By default journald drops the
   messages of a unit above a burst of about 10000 per 30 seconds
   (`RateLimitIntervalSec`/`RateLimitBurst` of `journald.conf`), which a busy
   Nginx reaches at a few hundred requests per second — and an attack
   certainly does. Create
   `/etc/systemd/system/nginx.service.d/exordos-logging.conf`:

   ```ini
   [Service]
   LogRateLimitIntervalSec=0
   ```

   The setting is applied when the unit starts, so Nginx needs a restart
   (a reload is not enough):

   ```bash
   sudo systemctl daemon-reload
   sudo systemctl restart nginx
   ```

   Every request now goes through the journal. On a high-traffic machine
   also check that `SystemMaxUse` in `journald.conf` leaves room for a few
   minutes of upload backlog: lines rotated out of the journal before
   `systemd-journal-upload` sent them are lost.

3. Check and reload:

   ```bash
   sudo nginx -t && sudo systemctl reload nginx
   curl -s -o /dev/null http://127.0.0.1/          # any request through Nginx
   journalctl -t nginx_access -n 3 --no-pager      # a JSON line per request
   systemctl show nginx -p LogRateLimitIntervalUSec   # LogRateLimitIntervalUSec=0
   journalctl -u systemd-journald --since -10min | grep -i suppressed   # empty
   systemctl is-active systemd-journal-upload       # active
   ```

#### Optional: client networks

To fill the client network panels (where an attack comes from), replace the
`$exordos_client_net` map with this one. It logs the network of the client,
`/24` for IPv4 and `/64` for IPv6, never the full address:

```nginx
map $remote_addr $exordos_client_net {
    "~^(?<n>\d+\.\d+\.\d+)\.\d+$"                         $n.0/24;
    "~^::ffff:(?<n>\d+\.\d+\.\d+)\.\d+$"                  $n.0/24;
    "~*^(?<n>[0-9a-f]+:[0-9a-f]+:[0-9a-f]+:[0-9a-f]+):"   $n::/64;
    "~*^(?<n>[0-9a-f]*(:[0-9a-f]+){0,3})::"               $n::/64;
    default                                                "";
}
```

An IPv6 address whose `::` falls inside the first four groups and hides a
non-zero group of the prefix (`2001::1:2:3:4:5`) is logged with a shorter
prefix (`2001::/64`): the host part never leaks, the network is coarser.

Behind a load balancer or proxy `$remote_addr` is the proxy, not the client.
Configure the `real_ip` module (`set_real_ip_from` + `real_ip_header`) so
that it holds the client address.

#### Optional: error log

To fill the **Error log** panel (failed upstream connections, `limit_req`
rejections), add to `exordos-logging.conf`:

```nginx
error_log /var/log/nginx/error.log;
error_log syslog:server=unix:/dev/log,tag=nginx_error,nohostname warn;
```

An `error_log` in the `http` block replaces the one inherited from the main
level, hence the first line keeps the local file. Nginx writes the **full**
client address into its error lines (`client: 203.0.113.77`), and the
client-network mask does not apply to them.

#### What gets logged

- By default: domain, method, path **without the query string**, status,
  sizes and times, upstream address and status, **host of the referer**
  only, user agent. Nothing that identifies the client's address.
- With the client networks opt-in: the client's `/24` (IPv4) or `/64`
  (IPv6) network. A truncated address can still be personal data, together
  with the time, user agent and path of the request; whether you may store
  it is your call (GDPR, 152-FZ).
- With the error log opt-in: full client addresses in the error lines.
- How long all of it is kept is the `retention_period` of the Victoria
  instance, one value for every log of the platform in it.
- Who can read it: everyone who can open the shared Grafana, since its
  VictoriaLogs datasource reaches the whole journal of every node. Full
  client addresses are already there without these opt-ins, for example in
  the sshd lines (`Accepted publickey … from <ip>`).

Each request is one log line of about 400 bytes before compression, also
during an attack. To keep noise out, give the `access_log` an `if=`
condition, for example to skip health checks.

### Set up the exporter

These steps are the same for Part A and Part B.

1. Enable the `stub_status` page on Nginx (localhost-only):

   ```nginx
   server {
       listen 127.0.0.1:8080;
       location /stub_status {
           stub_status;
           access_log off;
           allow 127.0.0.1;
           deny all;
       }
   }
   ```

   ```bash
   sudo nginx -t && sudo systemctl reload nginx
   curl -s http://127.0.0.1:8080/stub_status   # sanity check
   ```

2. Install `nginx-prometheus-exporter` (pinned version):

   ```bash
   NPE_VERSION="1.5.3"
   curl -fsSL -o /tmp/npe.tar.gz \
     "https://github.com/nginx/nginx-prometheus-exporter/releases/download/v${NPE_VERSION}/nginx-prometheus-exporter_${NPE_VERSION}_linux_amd64.tar.gz"
   tar -xzf /tmp/npe.tar.gz -C /tmp
   sudo install -m 0755 /tmp/nginx-prometheus-exporter \
     /usr/bin/nginx-prometheus-exporter
   ```

3. Create the systemd unit `/etc/systemd/system/exordos-nginx-exporter.service`
   (binds to localhost only, same posture as `node_exporter` on `:9100`):

   ```ini
   [Unit]
   Description=NGINX Prometheus exporter
   After=network-online.target nginx.service
   Wants=network-online.target

   [Service]
   Type=simple
   ExecStart=/usr/bin/nginx-prometheus-exporter \
       -nginx.scrape-uri=http://127.0.0.1:8080/stub_status \
       -web.listen-address=127.0.0.1:9113
   Restart=on-failure
   RestartSec=5s
   NoNewPrivileges=true
   ProtectHome=true
   PrivateTmp=true

   [Install]
   WantedBy=multi-user.target
   ```

   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now exordos-nginx-exporter
   curl -s http://127.0.0.1:9113/metrics | grep nginx_up   # sanity check
   ```

### Apply and verify

1. (Re)start vmagent so it re-renders the scrape config and starts scraping
   the exporter:

   ```bash
   sudo systemctl restart exordos-vmagent
   ```

2. Confirm the data landed. The query paths on `:8428` require the
   `grafana-reader` Basic Auth user — anonymous access is write-only, so an
   unauthenticated query returns `401` even when ingestion works. The
   password is generated by the manifest and stored in the Core Secret
   Manager as `vmauth_reader_password`:

   ```bash
   # Fetch the generated read password via the Core API:
   curl -s -u "<core-admin>:<password>" \
     "http://core.local.genesis-core.tech/api/core/v1/secret/passwords/?name=vmauth_reader_password"

   # Metrics:
   curl -s -u "grafana-reader:<password>" \
     "http://<OBS_HOST>:8428/api/v1/query?query=nginx_up"

   # Access log:
   curl -s -u "grafana-reader:<password>" \
     "http://<OBS_HOST>:8428/select/logsql/query" \
     --data-urlencode 'query=_time:5m SYSLOG_IDENTIFIER:=nginx_access | limit 3'
   ```

   A non-empty result with your node's `instance` label (metrics) and
   `_HOSTNAME` (logs) means both pipelines work.

3. Open Grafana → **Nginx** folder → the *Nginx* dashboard and pick the node
   in the **Node** dropdown. The **Filter** box takes a LogsQL filter over
   the access log fields (`status:502`, `path:"/login"`,
   `client_net:="198.51.100.0/24"`); clicking a domain or a client network in
   the tables sets it for you.

### Troubleshooting

| Symptom | Cause |
|---|---|
| The node is missing from **Node** | The access log does not reach VictoriaLogs: walk the checks of [Set up Nginx logging](#set-up-nginx-logging) step 3 in order, starting with `journalctl -t nginx_access` |
| Logs arrive, but **Nginx status** says *No exporter* and Connections is empty | The `instance` label of the metrics differs from the hostname (`_HOSTNAME`), or the exporter is not scraped |
| One site never shows up | Its `server` sets its own `access_log` (step 1) |
| Gaps in the graphs under load, `Suppressed … messages` in the journald log | The journald rate limit still applies (step 2): `LogRateLimitIntervalUSec` is not `0` or Nginx was reloaded instead of restarted |
| A domain shows up as an empty name | Its `server` has no `server_name` |
| Client network panels stay empty | Expected without the client networks opt-in; with it, check the `map` replaced the default one |

> **Note:** This is per-machine, host-local configuration. The Nginx config,
> the scrape config and the agents live on the node — they are not delivered
> by the control plane.

---

## Element status dashboard

The `observability` element provisions the **Exordos Elements** dashboard
(`dashboards/exordos-elements.json`) in the **Core** folder of the shared
Grafana.
It shows the current status of every EM element and resource, and how long
each element spent outside ACTIVE within the selected range.

The data comes from Exordos Core itself: the `StateMetricsService` nested in
`ec-gservice` reads the EM tables every 15 seconds and writes the samples to
`/var/lib/exordos/node_exporter/core_state.prom`. The textfile collector of the
core node's node_exporter serves the file, and vmagent scrapes it with the rest
of the node metrics, so a series that is gone from the file (a deleted object)
becomes stale at the next scrape. Nothing has to be configured on the Victoria
or Grafana side. The service is controlled by the `[state_metrics]` group of
the core config (`enabled`, `period`, `textfile_path`). It needs a core built on
exordos_base 1.3.5 or newer, the first with the textfile directory.

| Metric | Labels | Value |
|---|---|---|
| `exordos_em_element_status` | `element` | status code |
| `exordos_em_element_info` | `element`, `element_uuid`, `version`, `install_type`, `project_id` | `1` |
| `exordos_em_resource_status` | `element`, `kind`, `resource`, `resource_uuid` | status code |

Status codes: `1` = `NEW`, `2` = `IN_PROGRESS`, `3` = `ACTIVE` (`0` is never
used, so a missing value is not mistaken for a status). `kind` is the manifest
link prefix of the resource without the leading `$`, e.g. `core.compute.sets`.

Dashboard variables:

- **Element** / **Kind** — narrow the tables down.

Quick check that the metrics arrive (see the Nginx section above for how to
get the `grafana-reader` password):

```bash
curl -s -u "grafana-reader:<password>" \
  "http://<OBS_HOST>:8428/api/v1/query?query=count(exordos_em_element_status)"
```

The history starts when a core with the `StateMetricsService` is deployed;
earlier periods are empty.

---

## Compute dashboard

The `observability` element provisions the **Exordos Compute** dashboard
(`dashboards/exordos-compute.json`, uid `exordos-compute`) in the **Core**
folder of the shared Grafana. It is fed by the same core service as the elements
dashboard and shows:

- **Overview** — node and set counts, nodes not ACTIVE or in ERROR, sets with
  fewer ACTIVE nodes than replicas, how much of the pool cores and RAM is
  allocated, and **Data age**: how long ago core last wrote the metrics. If it
  grows, `ec-gservice` is down or stuck and the rest of the dashboard shows
  stale data.
- **Nodes** — every node with its hostname, status, description, set, element,
  cores, RAM, disks, image, IPs, pool, age and time spent outside ACTIVE. A
  hostname opens a menu: its host metrics in Node Exporter Full, or its logs.
  An element opens the elements dashboard.
- **Sets** — every set with its replicas and **Missing nodes** (replicas
  without an ACTIVE node).
- **Created and deleted** — nodes and sets appeared and gone per interval.
- **Capacity** — cores and RAM of every machine pool, and their allocation
  over time.
- **Node logs** — journald of the node in the **Host** variable, narrowed by
  **Search** (LogsQL, e.g. `error` or `_SYSTEMD_UNIT:ec-gservice.service`).
  The logs link of the Nodes table opens this panel for that node.

| Metric | Labels | Value |
|---|---|---|
| `exordos_compute_node_info` | `node_uuid`, `node`, `hostname`, `description`, `project_id`, `node_type`, `set`, `set_uuid`, `element`, `image`, `disks`, `ipv4`, `pool` | `1` |
| `exordos_compute_node_status` | `node_uuid`, `node`, `set_uuid`, `element` | status code |
| `exordos_compute_node_cores`, `_ram_bytes`, `_disk_bytes`, `_created_timestamp_seconds` | `node_uuid` | value |
| `exordos_compute_set_info` | `set_uuid`, `set`, `description`, `project_id`, `node_type`, `element`, `image`, `disks` | `1` |
| `exordos_compute_set_status` | `set_uuid`, `set`, `element` | status code |
| `exordos_compute_set_replicas`, `_cores`, `_ram_bytes`, `_disk_bytes`, `_created_timestamp_seconds` | `set_uuid` | value, per node for cores, RAM and disks |
| `exordos_compute_pool_status` | `pool_uuid`, `pool` | pool status code |
| `exordos_compute_pool_cores`, `_cores_available`, `_ram_bytes`, `_ram_available_bytes` | `pool_uuid`, `pool` | value |

Node and set status codes: `1` = `NEW`, `2` = `SCHEDULED`, `3` = `IN_PROGRESS`,
`4` = `STARTED`, `5` = `ACTIVE`, `6` = `ERROR`. Pool status codes: `1` =
`ACTIVE`, `2` = `IN_PROGRESS`, `3` = `MAINTENANCE`, `4` = `DISABLED`.

`hostname` follows the rule of the machine builder (the node's hostname, or its
name when it has none), so it matches the `instance` of the node_exporter
metrics and the `_HOSTNAME` of the node's journald. A node of a set belongs to
the element of the set.

The created/deleted panels count the series seen within an interval that were
absent at its start (created) or are absent at its end (deleted), so an object
that lived a shorter time than one interval is counted on both. One that lived
less than the 15 s write period can be missed. An interval that had no data at its start is skipped, so a gap in the
metrics does not show up as everything being created at once.
## Platform alerting

Install `alertingaas` before installing or updating `observability`. The shared composition connects the exported `alerting_instance` to the VictoriaMetrics endpoint. The instance evaluates installed rules as soon as it starts. Configure a receiver to start sending notifications.

### Built-in rule sets

`observability` installs these rule sets on `platform-alerting`.

| Rule set | Fires when |
| --- | --- |
| `node-cpu` | CPU activity averaged across cores exceeds 90% for two minutes. Idle, I/O wait and steal time are excluded. |
| `node-memory` | Available memory falls below 10% for five minutes. |
| `node-disks` | A writable filesystem has less than 10% of its capacity available to ordinary processes for five minutes. Temporary and image filesystems such as tmpfs, overlay and squashfs are excluded. |
| `nginx-health` | The exporter reports NGINX down for five minutes, or the configured `nginx` scrape target fails for two minutes. |

The node rules use the `node_exporter` scrape job. NGINX rules use the `nginx` job and apply where that exporter is configured. See the [composition manifest](../exordos/manifests/observability.yaml.j2) and [NGINX rule file](../alerts/nginx.yaml).

### Install rules with an element

Install `example_alerting` for an example consumer. It imports the shared instance and adds `node-availability`, which detects failed scrapes of an existing node exporter target. [Inline manifest](../exordos/manifests/example_alerting.yaml.j2)

A rule set can carry several groups, each with its own evaluation interval. For file-backed rules, publish the YAML as a repository artifact and pass its URN in the rule set source. The built-in `nginx-health` set follows that pattern. Update the source to change the active rules. Uninstall the owning element to remove its rules.

### Send alerts to a webhook

Add a receiver under `$alertingaas.types.alerting.instances.$platform_alerting.receivers` in a site-specific copy of `observability`, or use the following standalone manifest. Replace the example URL with an endpoint that accepts Alertmanager webhook JSON and is reachable from the alerting VM.

```yaml
name: alerting_webhook
description: Platform operations webhook
schema_version: 1
version: "1.0.0"
api_version: v1
requirements:
  core:
    from_version: "0.0.0"
  alertingaas:
    from_version: "0.0.0"
  observability:
    from_version: "0.0.1"
imports:
  alerting_instance:
    element: "$observability"
    kind: resource
    link: "$alertingaas.types.alerting.instances.$platform_alerting"
resources:
  $alerting_webhook.imports.$alerting_instance.receivers:
    operations:
      name: operations
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      instance: $alerting_webhook.imports.$alerting_instance:uuid
      delivery:
        kind: webhook
        url: "https://hooks.example.com/alerts"
```

For a webhook that requires authentication, set `delivery.bearer_token` to a Secret Manager value reference.

For additional webhook destinations, add more resources to the same `receivers` collection with distinct resource keys and URLs.

Alertmanager sends each group to every configured webhook. The initial grouping window is 30 seconds. Group updates, including resolutions, use a five-minute interval.

On the alerting VM, inspect the logs of `exordos-metapaas-alerting-agent`, `exordos-metapaas-vmalert`, and `exordos-metapaas-alertmanager`. Query `/api/v1/rules` on loopback port 8880 for loaded rules and `/api/v2/alerts` on loopback port 9093 for alerts received by Alertmanager.
