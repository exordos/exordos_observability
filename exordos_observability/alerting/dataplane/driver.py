#    Copyright 2026 Genesis Corporation.
#
#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

import grp
import json
import logging
import os
import subprocess
import tempfile
from pathlib import Path

import yaml
from gcl_sdk.agents.universal.drivers import meta
from restalchemy.dm import properties, types

from exordos_observability.alerting import constants as c
from exordos_observability.alerting.rules import validate_groups

LOG = logging.getLogger(__name__)
CONFIG_FILES = ("metrics.json", "metrics-password", "rules.yaml", "alertmanager.yaml")


def _write_file(path, text, *, group=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent,
        mode="w",
        encoding="utf-8",
        errors="surrogateescape",
        delete=False,
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(text)
            stream.flush()
            if group is not None:
                os.fchown(stream.fileno(), -1, grp.getgrnam(group).gr_gid)
                os.fchmod(stream.fileno(), 0o640)
            os.fsync(stream.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _read_file(path):
    try:
        return path.read_bytes().decode("utf-8", errors="surrogateescape")
    except FileNotFoundError:
        return None


def _reload_pending():
    return c.AGENT_DIR / "alerting-reload-pending"


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _systemctl(action, service):
    subprocess.run(["systemctl", action, service], check=True, timeout=35)


def _run_validation(binary, arguments, content):
    # Candidate files may contain webhook credentials.
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".yaml", encoding="utf-8"
    ) as stream:
        stream.write(content)
        stream.flush()
        return subprocess.run(
            [binary, *arguments, stream.name],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )


def _render_rules(rule_sets: dict[str, dict]) -> str:
    groups = [
        {**group, "name": f"{uid}/{group['name']}"}
        for uid, rule_set in sorted(rule_sets.items())
        for group in rule_set["groups"]
    ]
    return yaml.safe_dump({"groups": groups}, sort_keys=True, allow_unicode=True)


def _read_rule_sets(path):
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.keys() != {"groups"}:
        raise ValueError("Expected a groups document")
    groups = document["groups"]
    if groups == []:
        return {}

    rule_sets = {}
    for group in validate_groups(groups):
        uid, _, name = group["name"].partition("/")
        if not uid or not name:
            raise ValueError("Expected a rule group named <rule set UUID>/<name>")
        rule_sets.setdefault(uid, {"groups": []})["groups"].append(
            {**group, "name": name}
        )
    return rule_sets


def _alertmanager_config(receivers: dict[str, dict]) -> dict:
    route = {
        "receiver": "discard",
        "group_by": ["alertgroup", "alertname"],
        "group_wait": "30s",
        "group_interval": "5m",
        "repeat_interval": "4h",
    }
    config = {"route": route, "receivers": [{"name": "discard"}]}
    for uid, receiver in sorted(receivers.items()):
        if receiver["kind"] != "webhook":
            continue
        http_config = {"follow_redirects": False}
        if receiver.get("bearer_token"):
            http_config["authorization"] = {"credentials": receiver["bearer_token"]}
        hook = {
            "url": receiver["url"],
            "send_resolved": True,
            "timeout": "10s",
            "http_config": http_config,
        }
        route.setdefault("routes", []).append({"receiver": uid, "continue": True})
        config["receivers"].append({"name": uid, "webhook_configs": [hook]})
    return config


def _read_receivers(document):
    receivers = {}
    for entry in document["receivers"]:
        if entry == {"name": "discard"}:
            continue
        uid = entry["name"]
        hook = entry["webhook_configs"][0]
        authorization = hook.get("http_config", {}).get("authorization", {})
        receivers[uid] = {
            "kind": "webhook",
            "url": hook["url"],
            "bearer_token": authorization.get("credentials"),
        }
    return receivers


def _set_config(name, content):
    path = c.CONFIG_DIR / name
    if content is None:
        path.unlink(missing_ok=True)
    else:
        _write_file(path, content, group=c.SERVICE_USER)


def _service_changes(previous, current):
    changes = {}
    if previous.get("alertmanager.yaml") != current["alertmanager.yaml"]:
        changes[c.ALERTMANAGER] = "reload-or-restart"
    if any(
        previous.get(key) != current[key]
        for key in ("metrics.json", "metrics-password")
    ):
        changes[c.VMALERT] = "restart"
    elif previous.get("rules.yaml") != current["rules.yaml"]:
        changes[c.VMALERT] = "reload-or-restart"
    return changes


def _apply_config(desired, has_rules):
    actual = {name: _read_file(c.CONFIG_DIR / name) for name in desired}
    changed = {name for name in desired if desired[name] != actual[name]}
    active = any(content is not None for content in actual.values())
    actions = _service_changes(actual, desired)
    # A crash after writing files can leave either daemon on the previous config.
    if _reload_pending().exists():
        actions = {c.ALERTMANAGER: "reload-or-restart", c.VMALERT: "restart"}
    # dryRun rejects zero groups, although vmalert supports an empty instance.
    if has_rules and ("rules.yaml" in changed or c.VMALERT in actions):
        result = _run_validation(
            "/usr/bin/vmalert", ["-dryRun", "-rule"], desired["rules.yaml"]
        )
        if result.returncode:
            raise ValueError(
                f"vmalert rejected rules.yaml: {result.stderr.strip()[-2048:]}"
            )
    if c.ALERTMANAGER in actions:
        result = _run_validation(
            "/usr/bin/amtool", ["check-config"], desired["alertmanager.yaml"]
        )
        if result.returncode:
            raise ValueError(
                "Alertmanager rejected the generated receiver configuration"
            )

    if not actions:
        return
    _write_file(_reload_pending(), "")
    attempted = []
    try:
        for name in sorted(changed):
            _set_config(name, desired[name])
        for service, action in actions.items():
            attempted.append(service)
            _systemctl(action, service)
        _reload_pending().unlink()
    except Exception:
        for name in sorted(changed):
            _set_config(name, actual[name])
        for service in attempted:
            try:
                _systemctl("restart" if active else "stop", service)
            except (subprocess.SubprocessError, OSError):
                LOG.exception("Could not restore %s", service)
        raise


class AlertingInstance(meta.MetaDataPlaneModel):
    metrics = properties.property(types.Dict(), default=dict)
    rule_sets = properties.property(types.Dict(), default=dict)
    receivers = properties.property(types.Dict(), default=dict)
    status = properties.property(types.String(), default="NEW")
    configured = properties.property(types.Boolean(), default=True)

    def get_meta_model_fields(self):
        return {"uuid"}

    def dump_to_dp(self):
        desired = {
            "metrics.json": _json({k: self.metrics[k] for k in ("url", "username")}),
            "metrics-password": self.metrics["password"],
            "rules.yaml": _render_rules(self.rule_sets),
            "alertmanager.yaml": yaml.safe_dump(
                _alertmanager_config(self.receivers), sort_keys=True
            ),
        }
        _apply_config(desired, bool(self.rule_sets))
        self.restore_from_dp()

    def restore_from_dp(self):
        self.configured = not _reload_pending().exists()
        try:
            metrics = json.loads(
                (c.CONFIG_DIR / "metrics.json").read_text(encoding="utf-8")
            )
            password = (c.CONFIG_DIR / "metrics-password").read_bytes().decode("utf-8")
            self.metrics = {**metrics, "password": password}
        except (FileNotFoundError, ValueError, TypeError):
            self.metrics = {}
            self.configured = False

        try:
            self.rule_sets = _read_rule_sets(c.CONFIG_DIR / "rules.yaml")
        except (FileNotFoundError, ValueError, yaml.YAMLError):
            self.rule_sets = {}
            self.configured = False
        self.receivers = {}
        try:
            with (c.CONFIG_DIR / "alertmanager.yaml").open(encoding="utf-8") as stream:
                document = yaml.safe_load(stream)
            self.receivers = _read_receivers(document)
            # Routes and HTTP options also affect delivery.
            # Canonical JSON preserves YAML scalar types (e.g. true versus 1).
            if _json(document) != _json(_alertmanager_config(self.receivers)):
                self.configured = False
        except (
            FileNotFoundError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
            yaml.YAMLError,
        ):
            self.configured = False
        self.status = "ACTIVE" if self.configured else "ERROR"

    def update_on_dp(self):
        self.dump_to_dp()

    def delete_from_dp(self):
        for service in (c.VMALERT, c.ALERTMANAGER):
            _systemctl("stop", service)
        for name in CONFIG_FILES:
            _set_config(name, None)
        _reload_pending().unlink(missing_ok=True)


class AlertingCapabilityDriver(meta.MetaFileStorageAgentDriver):
    __model_map__ = {c.NODE_KIND: AlertingInstance}

    def __init__(self, *args, **kwargs):
        super().__init__(
            *args, meta_file=str(c.AGENT_DIR / "alerting_meta.json"), **kwargs
        )
