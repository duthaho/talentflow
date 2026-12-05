"""Regression checks for local Compose runtime configuration."""

from __future__ import annotations

from pathlib import Path

import yaml


def test_keycloak_healthcheck_allows_first_start_augmentation() -> None:
    compose = yaml.safe_load(Path("docker-compose.yml").read_text())

    assert compose["services"]["keycloak"]["healthcheck"]["start_period"] == "8m"


def test_careers_proxy_and_clamd_fail_closed_configuration():
    import ipaddress

    compose = yaml.safe_load(Path("docker-compose.yml").read_text())
    web_ip = compose["services"]["web"]["networks"]["default"]["ipv4_address"]
    ipam = compose["networks"]["default"]["ipam"]["config"][0]
    subnet = ipaddress.ip_network(ipam["subnet"])
    dynamic_pool = ipaddress.ip_network(ipam.get("ip_range", ipam["subnet"]))
    assert dynamic_pool.subnet_of(subnet)
    assert ipaddress.ip_address(web_ip) in subnet
    assert ipaddress.ip_address(web_ip) not in dynamic_pool
    cidr = compose["services"]["api"]["environment"]["RATE_LIMIT_TRUSTED_PROXY_CIDRS"]
    network = ipaddress.ip_network(cidr)
    assert network.prefixlen == 32 and str(network.network_address) == web_ip
    assert ipaddress.ip_address("172.29.127.1") not in network
    configuration = Path("clamd-intake.conf").read_text()
    for directive in (
        "AlertExceedsMax yes",
        "AlertEncrypted yes",
        "MaxScanSize 20M",
        "MaxRecursion 8",
    ):
        assert directive in configuration
    assert (
        "./clamd-intake.conf:/etc/clamav/clamd.conf:ro" in compose["services"]["clamav"]["volumes"]
    )


def test_database_credentials_are_separated_in_both_compose_configurations():
    base = yaml.safe_load(Path("docker-compose.yml").read_text())
    override = yaml.safe_load(Path("docker-compose.e2e.yml").read_text())
    expected = {
        "api": "DATABASE_URL",
        "migrate": "MIGRATION_DATABASE_URL",
        "seed": "MIGRATION_DATABASE_URL",
    }
    expected.update(
        {
            name: "WORKER_DATABASE_URL"
            for name in (
                "outbox-relay",
                "notification-worker",
                "webhook-worker",
                "onboarding-worker",
                "retention-worker",
            )
        }
    )
    url_keys = {"DATABASE_URL", "WORKER_DATABASE_URL", "MIGRATION_DATABASE_URL"}
    for config in ({}, override["services"]):
        for name, key in expected.items():
            env = {
                **base["services"][name]["environment"],
                **config.get(name, {}).get("environment", {}),
            }
            assert url_keys & env.keys() == {key}, name
            assert "POSTGRES_PASSWORD" not in env
    assert base["services"]["postgres"]["environment"]["POSTGRES_USER"] == "postgres"
    assert "log_connections=on" in base["services"]["postgres"]["command"]
    for name in ("migrate", "seed"):
        assert (
            base["services"][name]["depends_on"]["db-bootstrap"]["condition"]
            == "service_completed_successfully"
        )
