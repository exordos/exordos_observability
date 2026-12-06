#!/usr/bin/env bash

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

set -euo pipefail

source /usr/local/lib/exordos/lib_bootstrap.sh

alerting_disk=$(find_persistent_disk || true)
if [[ -z "$alerting_disk" ]]; then
    echo "Expected a persistent data disk for alerting" >&2
    exit 1
fi

prepare_persistent_disk "$alerting_disk" "$PERSISTENT_MOUNT" "xfs"
sudo install -d -m 0750 -g exordos-alerting "$PERSISTENT_MOUNT/alerting"
sudo install -d -m 0700 -o exordos-alerting -g exordos-alerting \
    "$PERSISTENT_MOUNT/alerting/alertmanager"
persist_migrate_complete

sudo systemctl start exordos-metapaas-alerting-agent
