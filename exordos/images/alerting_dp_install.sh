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

source_dir=/opt/exordos_metapaas
config_dir=/etc/exordos_metapaas
bootstrap_dir=/var/lib/exordos/bootstrap/scripts

sudo apt update
sudo apt install -y libev-dev curl
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin exordos-alerting

vm_version=1.157.0
am_version=0.35.1
am_asset="alertmanager-${am_version}.linux-amd64"
temp_dir=$(mktemp -d)
trap 'rm -rf "$temp_dir"' EXIT

curl -fsSL --retry 3 -o "$temp_dir/vmutils.tgz" \
    "https://github.com/VictoriaMetrics/VictoriaMetrics/releases/download/v${vm_version}/vmutils-linux-amd64-v${vm_version}.tar.gz"
curl -fsSL --retry 3 -o "$temp_dir/$am_asset.tar.gz" \
    "https://github.com/prometheus/alertmanager/releases/download/v${am_version}/$am_asset.tar.gz"
(
    cd "$temp_dir"
    printf '%s  %s\n' 'f797ecaa5045a8f8095a813a3b3e2ef697e4086affcc174547cf559768044862' \
        vmutils.tgz | sha256sum -c -
    printf '%s  %s\n' '626bb9ae4486e14044705a6d6a0394f2ad8e3bf40df918f18f15b3d3775aa069' \
        "$am_asset.tar.gz" | sha256sum -c -
    tar -xzf vmutils.tgz vmalert-prod
    tar -xzf "$am_asset.tar.gz" "$am_asset/alertmanager" "$am_asset/amtool"
)

sudo install -m 0755 "$temp_dir/vmalert-prod" /usr/bin/vmalert
sudo install -m 0755 "$temp_dir/$am_asset/alertmanager" "$temp_dir/$am_asset/amtool" /usr/bin/
sudo install -d -m 0750 -g exordos-alerting "$config_dir/alerting"
sudo install -d -m 0700 /var/lib/exordos/exordos_metapaas
sudo install -d "$bootstrap_dir"
sudo install -m 0644 "$source_dir/etc/exordos_metapaas/metapaas_alerting_agent.conf" "$config_dir/"
sudo install -m 0755 "$source_dir/exordos/images/alerting_dp_bootstrap.sh" \
    "$bootstrap_dir/0100-metapaas-alerting-dp-bootstrap.sh"

cd "$source_dir"
uv sync
sudo ln -sf "$source_dir/.venv/bin/exordos-universal-agent" /usr/bin/exordos-universal-agent

for name in alerting-agent vmalert alertmanager; do
    unit="exordos-metapaas-$name.service"
    sudo install -m 0644 "$source_dir/etc/systemd/$unit" /etc/systemd/system/
    sudo systemctl enable "$unit"
done
