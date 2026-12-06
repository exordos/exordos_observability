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

import uuid

import bazooka
import yaml
from gcl_sdk.clients.http import base as http_base
from restalchemy.dm import properties, types, types_dynamic

from exordos_observability.alerting import rules


class RuleSource(types_dynamic.AbstractKindModel):
    def validate_source(self) -> None:
        """Validate the source configuration."""
        pass

    def load_groups(
        self,
        core_client: http_base.CollectionBaseClient,
        http_client: bazooka.Client,
        resolved: dict,
    ) -> tuple[list[dict], dict]:
        """Return rule groups and the cache to persist."""
        pass


class InlineRules(RuleSource):
    KIND = "inline"
    groups = properties.property(types.TypedList(types.Dict()), required=True)

    def validate_source(self) -> None:
        rules.validate_groups(self.groups)

    def load_groups(
        self,
        core_client: http_base.CollectionBaseClient,
        http_client: bazooka.Client,
        resolved: dict,
    ) -> tuple[list[dict], dict]:
        return self.groups, resolved


class ArtifactRules(RuleSource):
    KIND = "urn"
    urn = properties.property(
        types.String(min_length=1, max_length=2048), required=True
    )

    def validate_source(self) -> None:
        prefix, separator, value = self.urn.rpartition(":")
        if not separator or prefix != "urn:artifacts":
            raise ValueError("Expected a repository artifact URN")
        uuid.UUID(value)

    def load_groups(
        self,
        core_client: http_base.CollectionBaseClient,
        http_client: bazooka.Client,
        resolved: dict,
    ) -> tuple[list[dict], dict]:
        if resolved.get("urn") == self.urn:
            return resolved["groups"], resolved

        matches = core_client.filter("/v1/repo/artifacts/", urn=self.urn)
        if not matches:
            raise LookupError("artifact is missing from the Core repository registry")
        response = http_client.get(matches[0]["uri"])
        response.raise_for_status()
        content = yaml.safe_load(response.text)
        if not isinstance(content, dict) or content.keys() != {"groups"}:
            raise ValueError("an alert rule artifact must contain a groups document")
        groups = rules.validate_groups(content["groups"])
        return groups, {"urn": self.urn, "groups": groups}
