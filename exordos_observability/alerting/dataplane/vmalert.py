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

"""Launch VictoriaMetrics vmalert with the provisioned dataplane configuration."""

import json
import os

from exordos_observability.alerting import constants as c


def run_vmalert() -> None:
    metrics = json.loads((c.CONFIG_DIR / "metrics.json").read_text())
    binary = "/usr/bin/vmalert"
    password_file = c.CONFIG_DIR / "metrics-password"
    os.execv(
        binary,
        [
            binary,
            "-httpListenAddr=127.0.0.1:8880",
            f"-rule={c.CONFIG_DIR / 'rules.yaml'}",
            f"-datasource.url={metrics['url']}",
            f"-datasource.basicAuth.username={metrics['username']}",
            f"-datasource.basicAuth.passwordFile={password_file}",
            f"-remoteRead.url={metrics['url']}",
            f"-remoteRead.basicAuth.username={metrics['username']}",
            f"-remoteRead.basicAuth.passwordFile={password_file}",
            f"-remoteWrite.url={metrics['url']}",
            "-notifier.url=http://127.0.0.1:9093",
        ],
    )


if __name__ == "__main__":
    run_vmalert()
