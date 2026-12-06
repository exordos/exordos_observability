# Alerting integration with Exordos Notification

The planned integration publishes grouped Alertmanager events to Notification through its existing `POST /v1/events/` endpoint. Each alerting instance uses one connection to Notification. Elements supply alert rules, and clients configure subscriptions, recipients and channels in Notification. Today alerting delivers through [webhooks](HOWTO.md#send-alerts-to-a-webhook).

## Publishing alerts

Use a shared `alert_group` event type for the deployment. In Notification, associate its UUID with an `AlertEvent` class that validates and interprets the event parameters. Store each accepted request as a regular `Event` and retain the existing API authorization check on `event_type`. The publishing identity gets permission to create events of this type.

The proposed request body uses the existing event envelope.

```json
{
  "project_id": "<publishing project UUID>",
  "event_type": "/v1/event_types/<alert_group event type UUID>",
  "exchange": {"kind": "Dummy"},
  "event_params": {
    "rule_set_id": "<AlertRuleSet UUID>",
    "status": "firing",
    "alertname": "NginxDown",
    "alerts": [
      {
        "status": "firing",
        "labels": {"instance": "nginx-01:9113", "severity": "critical"},
        "annotations": {"summary": "NGINX exporter is unreachable"}
      }
    ]
  }
}
```

Alertmanager publishes both `firing` and `resolved` group updates. MetaPaaS supplies the rule set UUID when rendering rules so it comes from the managed `AlertRuleSet` resource. Keep groups scoped to their rule set. Notification resolves source ownership from trusted metadata and uses it to authorize subscriptions. The publishing project identifies the incoming event in the existing API envelope.

## Subscriptions and manifests

Notification selects subscriptions using the event type and rule set UUID. A subscription can target a project, the system or a user under Notification's authorization rules. Notification resolves the recipients and their configured channels. An alert with zero matching subscriptions is accepted and produces zero deliveries. Today the generic event pipeline looks up user bindings for `User` events with a known user. Source-based selection is part of the proposed `AlertEvent` processing.

The future integration manifest declares the shared `alert_group` type, an Alertmanager receiver, and a publishing IAM identity with a renewable token. Register a channel-independent resource path in Element Manager, proposed as `$exordos_notification.types.alerts.event_types`. It exposes the existing `EventType` catalog. The receiver references the event type UUID and the Notification API URL. Consumer elements declare their rule sets as today and can reference the rule set UUID in Notification subscription resources once those resources are available.

The proposed event type declaration uses `payload_kind` to select `AlertEvent` validation. Both the resource path and the field require support in Notification.

```yaml
resources:
  $exordos_notification.types.alerts.event_types:
    alert_group:
      name: alert_group
      description: "Grouped alerts emitted by Alertmanager"
      project_id: "12345678-c625-4fee-81d5-f691897b8142"
      payload_kind: alert_group
```

## Integration acceptance

- Post a firing event and its resolution through the same endpoint with a token scoped to `alert_group`. Verify that an unauthorized publisher and an invalid payload are rejected.
- Publish events from two rule sets with the same alert name and verify that each reaches only its own subscriptions. Verify source ownership checks across projects.
- Change a subscriber's channel in Notification and verify that the next event uses that channel with the same Alertmanager configuration.
- Exercise retries after a lost response and agree on the deduplication contract before rollout. Transport retries and intentional Alertmanager reminders have distinct delivery semantics.
