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

from gcl_sdk.infra.dm import models as sdk_models

from exordos_observability.alerting.controlplane.infra.dm import models
from exordos_observability.common.builder import ObservabilityInfraBuilder


class CoreInfraBuilder(ObservabilityInfraBuilder):
    def _build_disk_spec(
        self, instance: models.AlertingInstance
    ) -> sdk_models.SetDisksSpec:
        return instance.get_disk_spec()

    def _get_replicas(self, instance: models.AlertingInstance) -> int:
        return instance.replicas

    def _set_endpoints(
        self, instance: models.AlertingInstance, node_ips: list[str]
    ) -> None:
        # vmalert and Alertmanager listen on loopback.
        pass
