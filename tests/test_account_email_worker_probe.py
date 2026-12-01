"""Worker health has a small startup boundary and cannot mutate the outbox."""
import subprocess
import sys
from datetime import timedelta
from unittest.mock import MagicMock

import psycopg
import pytest
from django.conf import settings
from django.utils import timezone

from apps.accounts.models import AccountEmailWorkerHeartbeat
from apps.accounts.worker_health import probe
from apps.accounts import worker_health


def test_probe_does_not_initialize_django():
    result = subprocess.run([sys.executable, '-c', 'import sys; import apps.accounts.worker_health; assert "django" not in sys.modules'], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('result', [None, (False,), (True,)])
def test_probe_is_bounded_and_read_only(result):
    connect = MagicMock()
    database = connect.return_value.__enter__.return_value
    database.execute.return_value.fetchone.return_value = result
    assert probe({'DB_NAME':'fixture', 'DB_USER':'fixture', 'DB_HOST':'localhost'}, connect=connect) is (result == (True,))
    options = connect.call_args.kwargs
    assert options['connect_timeout'] == 3 and options['autocommit'] is True
    assert 'default_transaction_read_only=on' in options['options']
    assert 'statement_timeout=2000' in options['options']
    assert database.execute.call_count == 1


def test_probe_fails_closed_without_exposing_connection_details(capsys, monkeypatch):
    connect = MagicMock(side_effect=psycopg.OperationalError('private-dsn-fixture'))
    env = {'DB_NAME':'fixture','DB_USER':'fixture','DB_HOST':'localhost'}
    monkeypatch.setattr(worker_health, 'probe', lambda _: probe(env, connect=connect))
    assert worker_health.main() == 1
    output = capsys.readouterr()
    assert 'private-dsn-fixture' not in output.out + output.err
    assert 'stale or unavailable' in output.err


@pytest.mark.django_db(transaction=True, available_apps=['apps.accounts'])
@pytest.mark.parametrize('age', [None, 0, 120, -120])
def test_probe_reads_actual_database_heartbeat_without_refreshing_it(age):
    if age is not None:
        AccountEmailWorkerHeartbeat.objects.create(name='account-code-delivery', last_seen_at=timezone.now()-timedelta(seconds=age))
    before = list(AccountEmailWorkerHeartbeat.objects.values())
    db = settings.DATABASES['default']
    env = {f'DB_{key}':str(db[key]) for key in ('NAME','USER','PASSWORD','HOST','PORT')}
    assert probe(env) is (age == 0)
    assert list(AccountEmailWorkerHeartbeat.objects.values()) == before
