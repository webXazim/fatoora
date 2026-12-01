"""Bounded, read-only account-worker probe without booting Django."""
from __future__ import annotations

import os
import sys
from collections.abc import Mapping

import psycopg

MAX_HEARTBEAT_AGE_SECONDS = 90
MAX_HEARTBEAT_FUTURE_SECONDS = 5


def probe(env: Mapping[str, str], *, connect=psycopg.connect) -> bool:
    required = ('DB_NAME', 'DB_USER', 'DB_HOST')
    if any(not env.get(key, '').strip() for key in required):
        return False
    try:
        with connect(
            dbname=env['DB_NAME'], user=env['DB_USER'],
            password=env.get('DB_PASSWORD', ''), host=env['DB_HOST'],
            port=env.get('DB_PORT', '5432'), connect_timeout=3,
            autocommit=True,
            options='-c default_transaction_read_only=on -c statement_timeout=2000',
        ) as connection:
            row = connection.execute(
                "SELECT last_seen_at BETWEEN CURRENT_TIMESTAMP - make_interval(secs => %s) "
                "AND CURRENT_TIMESTAMP + make_interval(secs => %s) "
                "FROM accounts_accountemailworkerheartbeat WHERE name = %s",
                (MAX_HEARTBEAT_AGE_SECONDS, MAX_HEARTBEAT_FUTURE_SECONDS, 'account-code-delivery'),
            ).fetchone()
            return bool(row and row[0] is True)
    except (psycopg.Error, ValueError, OSError):
        return False


def main() -> int:
    if probe(os.environ):
        return 0
    # Connection exceptions can contain configuration; never print their text.
    print('Account email worker heartbeat is stale or unavailable.', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
