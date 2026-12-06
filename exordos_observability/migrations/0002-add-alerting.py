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

from restalchemy.storage.sql import migrations


class MigrationStep(migrations.AbstarctMigrationStep):
    def __init__(self):
        self._depends = ["0000-init-victoria.py", "0001-grafana-data-disk.py"]

    @property
    def migration_id(self):
        return "4c970340-1d18-4381-9f25-68b48cda7df4"

    @property
    def is_manual(self):
        return False

    def upgrade(self, session):
        session.execute("""
            CREATE TABLE alerting_versions (
                uuid UUID PRIMARY KEY,
                name VARCHAR(255) UNIQUE NOT NULL,
                description TEXT,
                image TEXT,
                version_ref VARCHAR(4096) NOT NULL,
                created_at TIMESTAMP NOT NULL,
                updated_at TIMESTAMP NOT NULL
            );
        """)
        session.execute("""
            CREATE TABLE alerting_instances (
                uuid UUID PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                description TEXT,
                project_id UUID NOT NULL,
                status VARCHAR(64) NOT NULL DEFAULT 'NEW',
                ipsv4 VARCHAR(15) ARRAY,
                cpu INT NOT NULL CHECK (cpu BETWEEN 1 AND 128),
                ram INT NOT NULL CHECK (ram BETWEEN 512 AND 1073741824),
                data_disk_size INT NOT NULL CHECK (data_disk_size BETWEEN 8 AND 1073741824),
                replicas INT NOT NULL DEFAULT 1 CHECK (replicas = 1),
                version_ref VARCHAR(4096) NOT NULL,
                metrics_url VARCHAR(2048) NOT NULL,
                metrics_auth JSONB NOT NULL,
                created_at TIMESTAMP NOT NULL,
                updated_at TIMESTAMP NOT NULL
            );

            CREATE INDEX ON alerting_instances(project_id, name);
        """)
        session.execute("""
            CREATE TABLE alerting_rule_sets (
                uuid UUID PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                description TEXT,
                project_id UUID NOT NULL,
                instance UUID NOT NULL REFERENCES alerting_instances(uuid) ON DELETE CASCADE,
                status VARCHAR(64) NOT NULL DEFAULT 'NEW',
                source JSONB NOT NULL,
                resolved JSONB NOT NULL DEFAULT '{}',
                created_at TIMESTAMP NOT NULL,
                updated_at TIMESTAMP NOT NULL
            );

            CREATE INDEX ON alerting_rule_sets(instance);
            CREATE INDEX ON alerting_rule_sets(project_id);
        """)
        session.execute("""
            CREATE TABLE alerting_receivers (
                uuid UUID PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                description TEXT,
                project_id UUID NOT NULL,
                instance UUID NOT NULL REFERENCES alerting_instances(uuid) ON DELETE CASCADE,
                status VARCHAR(64) NOT NULL DEFAULT 'NEW',
                delivery JSONB NOT NULL,
                created_at TIMESTAMP NOT NULL,
                updated_at TIMESTAMP NOT NULL
            );

            CREATE INDEX ON alerting_receivers(project_id);
            CREATE INDEX alerting_receivers_instance_idx ON alerting_receivers(instance);
        """)

    def downgrade(self, session):
        for table in (
            "alerting_receivers",
            "alerting_rule_sets",
            "alerting_instances",
            "alerting_versions",
        ):
            self._delete_table_if_exists(session, table)


migration_step = MigrationStep()
