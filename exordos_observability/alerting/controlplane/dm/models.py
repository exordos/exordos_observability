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

import enum
from urllib import parse

from gcl_sdk.agents.universal.dm import models as ua
from restalchemy.dm import models, properties, relationships, types, types_dynamic
from restalchemy.storage.sql import orm

from exordos_observability.alerting import constants
from exordos_observability.alerting.controlplane.dm import auth, sources
from exordos_observability.alerting.controlplane.dm import delivery as delivery_kinds
from exordos_observability.common import version_ref

INSTANCE_TARGET_FIELDS = frozenset(
    (
        "uuid",
        "name",
        "project_id",
        "cpu",
        "ram",
        "data_disk_size",
        "version_ref",
        "replicas",
        "metrics_url",
        "metrics_auth",
    )
)


class Status(str, enum.Enum):
    NEW = "NEW"
    IN_PROGRESS = "IN_PROGRESS"
    ACTIVE = "ACTIVE"
    ERROR = "ERROR"


def validate_url(url: str) -> None:
    parts = parse.urlsplit(url)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.fragment
    ):
        raise ValueError(
            "Expected an HTTP(S) URL without inline credentials or a fragment"
        )


class AlertingVersion(
    models.ModelWithUUID,
    models.ModelWithNameDesc,
    models.ModelWithTimestamp,
    orm.SQLStorableMixin,
    ua.TargetResourceMixin,
):
    __tablename__ = "alerting_versions"
    image = properties.property(types.String(max_length=2048))
    version_ref = properties.property(types.String(max_length=4096))

    def insert(self, session=None):
        self.version_ref = version_ref.build_version_ref(
            constants.SLUG, str(self.uuid), self.image
        )
        return super().insert(session=session)

    def update(self, session=None, force=False):
        self.version_ref = version_ref.build_version_ref(
            constants.SLUG, str(self.uuid), self.image
        )
        return super().update(session=session, force=force)


class AlertingInstance(
    models.ModelWithUUID,
    models.ModelWithNameDesc,
    models.ModelWithProject,
    models.ModelWithTimestamp,
    orm.SQLStorableMixin,
):
    __tablename__ = "alerting_instances"
    status = properties.property(
        types.Enum([s.value for s in Status]), default=Status.NEW.value
    )
    ipsv4 = properties.property(
        types.TypedList(types.String(max_length=15)), default=list
    )
    cpu = properties.property(types.Integer(min_value=1, max_value=128), required=True)
    ram = properties.property(
        types.Integer(min_value=512, max_value=1024**3), required=True
    )
    data_disk_size = properties.property(
        types.Integer(min_value=8, max_value=1024**3), default=10
    )
    replicas = properties.property(types.Integer(min_value=1, max_value=1), default=1)
    version_ref = properties.property(
        types.String(min_length=1, max_length=4096), required=True
    )
    metrics_url = properties.property(
        types.String(min_length=1, max_length=2048), required=True
    )
    metrics_auth = properties.property(
        types_dynamic.KindModelSelectorType(
            types_dynamic.KindModelType(auth.BasicAuth)
        ),
        required=True,
    )

    def insert(self, session=None):
        validate_url(self.metrics_url)
        return super().insert(session=session)

    def update(self, session=None, force=False):
        validate_url(self.metrics_url)
        disk = self.properties["data_disk_size"]
        if (
            disk.is_dirty()
            and disk.old_value is not None
            and self.data_disk_size < disk.old_value
        ):
            raise ValueError("data_disk_size cannot shrink")
        return super().update(session=session, force=force)


class InstanceChild(
    models.ModelWithUUID,
    models.ModelWithNameDesc,
    models.ModelWithProject,
    models.ModelWithTimestamp,
    ua.TargetResourceMixin,
    orm.SQLStorableMixin,
):
    instance = relationships.relationship(
        AlertingInstance, required=True, read_only=True
    )
    status = properties.property(
        types.Enum([s.value for s in Status]), default=Status.NEW.value
    )

    def prepare(self) -> None:
        """Validate and prepare the child for insertion or update."""

    def update_without_notifying_parent(self) -> None:
        super().update()

    def insert(self, session=None):
        self.prepare()
        result = super().insert(session=session)
        self.instance.update(session=session, force=True)
        return result

    def update(self, session=None, force=False):
        self.prepare()
        result = super().update(session=session, force=force)
        self.instance.update(session=session, force=True)
        return result

    def delete(self, session=None, **kwargs):
        instance = self.instance
        result = super().delete(session=session, **kwargs)
        instance.update(session=session, force=True)
        return result


class AlertRuleSet(InstanceChild):
    __tablename__ = "alerting_rule_sets"
    source = properties.property(
        types_dynamic.KindModelSelectorType(
            types_dynamic.KindModelType(sources.InlineRules),
            types_dynamic.KindModelType(sources.ArtifactRules),
        ),
        required=True,
    )
    resolved = properties.property(types.Dict(), default=dict)

    def prepare(self) -> None:
        self.source.validate_source()
        if self.properties["source"].is_dirty():
            self.status = Status.IN_PROGRESS.value


class AlertReceiver(InstanceChild):
    __tablename__ = "alerting_receivers"
    delivery = properties.property(
        types_dynamic.KindModelSelectorType(
            types_dynamic.KindModelType(delivery_kinds.Webhook),
        ),
        required=True,
    )

    def prepare(self) -> None:
        validate_url(self.delivery.url)
        if self.properties["delivery"].is_dirty():
            self.status = Status.IN_PROGRESS.value
