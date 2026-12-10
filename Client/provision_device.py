#!/usr/bin/env python3
"""
Provision a new ESP32 device: generates its HTTPS API key + MQTT
credential, registers it in the `devices` table, and creates its MQTT
login in EMQX. Run this once per physical device before it goes into
service (or again to rotate an existing device's credentials).

Usage (with the stack already running via `docker compose up`):

    docker compose run --rm ingestion python scripts/provision_device.py \\
        --device-id esp32-2F-01 --building-id bldg01 --panel-id panel-2F-main

Prints the plaintext API key and MQTT password ONCE - copy them into
that device's config.h (Layer 1 firmware: WIFI/MQTT credentials and the
HTTPS Authorization header if it ever needs the fallback path) right
now. Neither is recoverable afterward: the API key is stored only as a
SHA-256 hash in Postgres, and the MQTT password lives only inside EMQX's
own built-in credential store.
"""
import argparse
import asyncio
import hashlib
import os
import re
import secrets
import sys

import asyncpg
import httpx

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://npmai:npmai_dev_password@timescaledb:5432/npmai")
EMQX_API_URL = os.environ.get("EMQX_API_URL", "http://emqx:18083/api/v5")
EMQX_DASHBOARD_USERNAME = os.environ.get("EMQX_DASHBOARD_USERNAME", "admin")
EMQX_DASHBOARD_PASSWORD = os.environ.get("EMQX_DASHBOARD_PASSWORD", "npmai_dev_admin")


# These IDs end up inside MQTT topics (building/{id}/panel/{id}/...) and in
# the device firmware's fixed 24-byte buffers (23 characters + terminator).
# A "/", "+" or "#" would break the topic structure, and anything longer
# than 23 characters is silently truncated by the firmware, so the device
# would then publish under a different ID than the one registered here.
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,23}$")


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


async def register_device(conn: asyncpg.Connection, device_id: str, building_id: str,
                          panel_id: str, api_key: str) -> None:
    # Every telemetry and risk table is keyed by panel_id alone (no building_id
    # column), and the dashboard / audit queries join to devices on panel_id.
    # Two buildings using the same panel_id (very easy: "panel-2F-main") would
    # therefore see - and double-count - each other's data. Refuse it here.
    other = await conn.fetchval(
        "SELECT building_id FROM devices WHERE panel_id = $1 AND building_id <> $2 LIMIT 1",
        panel_id, building_id,
    )
    if other is not None:
        raise ValueError(
            f"panel_id '{panel_id}' is already used by building '{other}'. panel_id must be unique "
            f"across ALL buildings (e.g. add a site suffix: '{panel_id}-{building_id[-4:]}')."
        )
    await conn.execute(
        """
        INSERT INTO devices (device_id, building_id, panel_id, api_key_hash, mqtt_username, is_active)
        VALUES ($1, $2, $3, $4, $1, TRUE)
        ON CONFLICT (device_id) DO UPDATE
            SET building_id  = EXCLUDED.building_id,
                panel_id     = EXCLUDED.panel_id,
                api_key_hash = EXCLUDED.api_key_hash,
                is_active    = TRUE
        """,
        device_id, building_id, panel_id, sha256_hex(api_key),
    )


def create_mqtt_credential(device_id: str, mqtt_password: str) -> None:
    with httpx.Client(timeout=10) as client:
        resp = client.post(f"{EMQX_API_URL}/login", json={
            "username": EMQX_DASHBOARD_USERNAME,
            "password": EMQX_DASHBOARD_PASSWORD,
        })
        resp.raise_for_status()
        token = resp.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        resp = client.post(
            f"{EMQX_API_URL}/authentication/password_based:built_in_database/users",
            headers=headers,
            json={"user_id": device_id, "password": mqtt_password},
        )
        if resp.status_code == 409:
            # Credential rotation for an already-provisioned device.
            resp = client.put(
                f"{EMQX_API_URL}/authentication/password_based:built_in_database/users/{device_id}",
                headers=headers,
                json={"password": mqtt_password},
            )
        resp.raise_for_status()


async def provision(device_id: str, building_id: str, panel_id: str,
                    api_key: str, mqtt_password: str) -> None:
    # Both halves succeed or neither does. The database change is held open
    # in a transaction while the EMQX credential is created: if EMQX fails,
    # the database change rolls back, so a rotation can never leave the
    # database holding a new key that no device (and no printout) has.
    conn = await asyncpg.connect(DATABASE_URL)
    try:
        async with conn.transaction():
            await register_device(conn, device_id, building_id, panel_id, api_key)
            await asyncio.to_thread(create_mqtt_credential, device_id, mqtt_password)
    finally:
        await conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--device-id", required=True, help="Must match DEVICE_ID in the device's Layer 1 config.h")
    parser.add_argument("--building-id", required=True)
    parser.add_argument("--panel-id", required=True, help="Must match PANEL_ID in the device's Layer 1 config.h")
    args = parser.parse_args()

    for label, value in (("--device-id", args.device_id),
                         ("--building-id", args.building_id),
                         ("--panel-id", args.panel_id)):
        if not ID_PATTERN.match(value):
            print(f"ERROR: {label} {value!r} is invalid: use 1-23 letters, digits, '-' or '_' only "
                  f"(it becomes part of the MQTT topic and must fit the firmware's ID buffer).",
                  file=sys.stderr)
            sys.exit(2)

    api_key = secrets.token_urlsafe(32)
    mqtt_password = secrets.token_urlsafe(24)

    try:
        asyncio.run(provision(args.device_id, args.building_id, args.panel_id, api_key, mqtt_password))
    except Exception as exc:
        print(f"ERROR: provisioning failed: {exc}", file=sys.stderr)
        sys.exit(1)

    print("\n=== Device provisioned - copy these into the device's config.h NOW ===")
    print(f"  device_id:      {args.device_id}")
    print(f"  building_id:    {args.building_id}")
    print(f"  panel_id:       {args.panel_id}")
    print(f"  HTTPS API key:  {api_key}")
    print(f"                  (send as header: Authorization: Bearer {api_key})")
    print(f"  MQTT username:  {args.device_id}")
    print(f"  MQTT password:  {mqtt_password}")
    print("These are shown once and are not recoverable from the server afterward.\n")


if __name__ == "__main__":
    main()
