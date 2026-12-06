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

import typing as tp
import uuid as sys_uuid

from gcl_sdk.agents.universal.dm import models as ua_models
from gcl_sdk.infra import constants as sdk_c
from gcl_sdk.infra.dm import models as sdk_models

from exordos_observability.alerting import constants as c
from exordos_observability.alerting.controlplane.dm import models
from exordos_observability.common.version_ref import parse_disk_image

ROOT_DISK_SIZE = 8


class AlertingInstance(models.AlertingInstance, ua_models.InstanceWithDerivativesMixin):
    __derivative_model_map__ = {
        "node_set": sdk_models.NodeSet,
        "node": sdk_models.Node,
    }

    @classmethod
    def get_resource_kind(cls) -> str:
        return "alerting_instance_iaas"

    def get_resource_target_fields(self) -> tp.Collection[str]:
        return models.INSTANCE_TARGET_FIELDS

    def get_disk_spec(self) -> sdk_models.SetDisksSpec:
        return sdk_models.SetDisksSpec(
            disks=[
                {
                    "size": ROOT_DISK_SIZE,
                    "image": parse_disk_image(self.version_ref),
                    "label": "root",
                },
                {
                    "size": self.data_disk_size,
                    "label": "data",
                    "mount_point": c.PERSISTENT_MOUNT,
                },
            ]
        )

    def get_infra(
        self, project_id: sys_uuid.UUID
    ) -> tp.Collection[ua_models.TargetResourceKindAwareMixin]:
        return (
            sdk_models.NodeSet(
                uuid=self.uuid,
                name=f"{c.ELEMENT}-dp-{self.uuid}",
                cores=self.cpu,
                ram=self.ram,
                replicas=self.replicas,
                disk_spec=self.get_disk_spec(),
                project_id=project_id,
                status=sdk_c.NodeStatus.NEW.value,
            ),
        )

    def create_configs(
        self, node_uuid: sys_uuid.UUID, project_id: sys_uuid.UUID
    ) -> tp.Collection[sdk_models.Config]:
        # The PaaS derivative delivers the full alerting configuration.
        return ()
