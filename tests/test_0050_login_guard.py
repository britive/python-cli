"""
Offline tests for the interactive login guard (helpers/login_guard.py) and its use in the credential manager.

These tests need no tenant and no environment variables beyond what pytest provides.
"""

import os
import stat
import subprocess
import sys
import time

import click
import pytest

from pybritive.helpers import credentials as credentials_module
from pybritive.helpers import login_guard
from pybritive.helpers.checkout_lock import CheckoutLock
from pybritive.helpers.credentials import FileCredentialManager
from pybritive.helpers.login_guard import (
    INTERACTIVE_LOGIN_ENV_VAR,
    OUTCOME_SUCCESS,
    OUTCOME_TIMEOUT,
    InteractiveLoginNotAllowed,
    LoginAttemptState,
    check_interactive_login_allowed,
    resolve_mode,
)

TENANT = 'example'
posix_only = pytest.mark.skipif(os.name == 'nt', reason='controlling terminal semantics are POSIX only')

ATTENDED_CHECK = 'from pybritive.helpers.login_guard import has_attended_terminal; print(has_attended_terminal())'
BACKGROUND_CHECK = """
import os, sys
pid = os.fork()
if pid == 0:
    os.setpgid(0, 0)  # leave the terminal's foreground process group, like `cmd &`
    from pybritive.helpers.login_guard import has_attended_terminal
    print(has_attended_terminal())
    sys.stdout.flush()
    os._exit(0)
os.waitpid(pid, 0)
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('PYBRITIVE_HOME_DIR', str(tmp_path))
    monkeypatch.delenv(INTERACTIVE_LOGIN_ENV_VAR, raising=False)
    return tmp_path


@pytest.fixture
def attended(monkeypatch):
    monkeypatch.setattr(login_guard, 'has_attended_terminal', lambda: True)


@pytest.fixture
def unattended(monkeypatch):
    monkeypatch.setattr(login_guard, 'has_attended_terminal', lambda: False)


def _run_in_pty(script: str) -> str:
    """Run a python snippet as a session leader whose controlling terminal is a fresh pseudo terminal."""
    import pty  # noqa: PLC0415 - POSIX only

    pid, master_fd = pty.fork()
    if pid == 0:  # child
        os.execv(sys.executable, [sys.executable, '-c', script])
    output = b''
    while True:
        try:
            chunk = os.read(master_fd, 1024)
        except OSError:  # EIO once the child side closes on Linux
            break
        if not chunk:
            break
        output += chunk
    os.waitpid(pid, 0)
    os.close(master_fd)
    return output.decode().strip()


# --- terminal detection ------------------------------------------------------------------------------------------


@posix_only
def test_attended_terminal_with_controlling_tty():
    assert _run_in_pty(ATTENDED_CHECK) == 'True'


@posix_only
def test_background_job_is_not_attended():
    assert _run_in_pty(BACKGROUND_CHECK) == 'False'


@posix_only
def test_no_controlling_terminal_is_not_attended():
    # a new session has no controlling terminal - same as launchd/systemd/cron/IDE plugin children
    result = subprocess.run(
        [sys.executable, '-c', ATTENDED_CHECK],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == 'False'


# --- mode resolution ---------------------------------------------------------------------------------------------


def test_mode_defaults_to_auto(home):
    assert resolve_mode(None) == 'auto'


def test_mode_from_config(home):
    assert resolve_mode('Never') == 'never'


def test_env_var_overrides_config(home, monkeypatch):
    monkeypatch.setenv(INTERACTIVE_LOGIN_ENV_VAR, 'always')
    assert resolve_mode('never') == 'always'


def test_unknown_mode_falls_back_to_auto(home):
    assert resolve_mode('sometimes') == 'auto'


# --- policy ------------------------------------------------------------------------------------------------------


def test_always_skips_all_checks(home, unattended):
    LoginAttemptState().record(TENANT, OUTCOME_TIMEOUT)
    check_interactive_login_allowed(TENANT, mode='always')


def test_auto_refuses_without_terminal(home, unattended):
    with pytest.raises(InteractiveLoginNotAllowed, match='no one is at a terminal'):
        check_interactive_login_allowed(TENANT, mode='auto')


def test_auto_allows_with_terminal(home, attended):
    check_interactive_login_allowed(TENANT, mode='auto')


def test_never_refuses_implicit_login(home, attended):
    with pytest.raises(InteractiveLoginNotAllowed, match='set to never'):
        check_interactive_login_allowed(TENANT, mode='never')


def test_never_allows_explicit_login_from_terminal(home, attended):
    check_interactive_login_allowed(TENANT, mode='never', explicit=True)


def test_explicit_login_still_needs_terminal(home, unattended):
    with pytest.raises(InteractiveLoginNotAllowed, match='no one is at a terminal'):
        check_interactive_login_allowed(TENANT, mode='auto', explicit=True)


def test_recent_timeout_triggers_cooldown(home, attended):
    LoginAttemptState().record(TENANT, OUTCOME_TIMEOUT)
    with pytest.raises(InteractiveLoginNotAllowed, match='was not completed'):
        check_interactive_login_allowed(TENANT, mode='auto')


def test_cooldown_is_per_tenant(home, attended):
    LoginAttemptState().record('other-tenant', OUTCOME_TIMEOUT)
    check_interactive_login_allowed(TENANT, mode='auto')


def test_explicit_login_bypasses_cooldown(home, attended):
    LoginAttemptState().record(TENANT, OUTCOME_TIMEOUT)
    check_interactive_login_allowed(TENANT, mode='auto', explicit=True)


def test_success_clears_cooldown(home, attended):
    state = LoginAttemptState()
    state.record(TENANT, OUTCOME_TIMEOUT)
    state.record(TENANT, OUTCOME_SUCCESS)
    check_interactive_login_allowed(TENANT, mode='auto')


def test_cooldown_expires(home, attended):
    LoginAttemptState().record(TENANT, OUTCOME_TIMEOUT)
    check_interactive_login_allowed(TENANT, mode='auto', cooldown_seconds=0)


def test_corrupt_state_file_is_ignored(home, attended):
    state = LoginAttemptState()
    state.path.parent.mkdir(parents=True, exist_ok=True)
    state.path.write_text('not json', encoding='utf-8')
    assert state.seconds_since_timeout(TENANT) is None
    check_interactive_login_allowed(TENANT, mode='auto')


@posix_only
def test_state_file_is_private(home):
    state = LoginAttemptState()
    state.record(TENANT, OUTCOME_TIMEOUT)
    assert stat.S_IMODE(state.path.stat().st_mode) == 0o600


# --- credential manager wiring -----------------------------------------------------------------------------------


class _FakeConfig:
    global_ca_bundle = None

    def __init__(self, mode=None):
        self.mode = mode

    def interactive_login(self):
        return self.mode

    def get_tenant(self):
        return {}


class _FakeCli:
    def __init__(self, mode=None):
        self.config = _FakeConfig(mode)

    def print(self, *args, **kwargs):
        pass

    def debug(self, *args, **kwargs):
        pass


@pytest.fixture
def manager(home, monkeypatch):
    def fail_if_called(self):
        raise AssertionError('perform_interactive_login should not have been called')

    monkeypatch.setattr(FileCredentialManager, 'perform_interactive_login', fail_if_called)
    # parse_tenant performs a network health check against the tenant - not wanted in offline tests
    monkeypatch.setattr(credentials_module, 'parse_tenant', lambda tenant: f'{tenant}.britive-app.com')
    return FileCredentialManager(tenant_name=TENANT, tenant_alias=TENANT, cli=_FakeCli())


def test_get_token_refuses_browser_login_without_terminal(manager, unattended):
    with pytest.raises(click.ClickException, match='no one is at a terminal'):
        manager.get_token()


def test_reuses_login_completed_by_another_process(home, manager, attended):
    # another process finishes a login (writes credentials) while this process still holds stale in-memory state
    other = FileCredentialManager(tenant_name=TENANT, tenant_alias=TENANT, cli=_FakeCli())
    other.save({'accessToken': 'token-from-other-process', 'safeExpirationTime': int(time.time() * 1000) + 60000})
    assert manager.credentials == {}

    manager.perform_guarded_interactive_login()
    assert manager.credentials['accessToken'] == 'token-from-other-process'


def test_waits_for_login_lock_then_gives_up(manager, attended, monkeypatch):
    monkeypatch.setattr(credentials_module, 'LOGIN_LOCK_TIMEOUT_SECONDS', 0.3)
    with (
        CheckoutLock(profile_key=TENANT, mode='interactive-login'),
        pytest.raises(click.ClickException, match='another pybritive process'),
    ):
        manager.perform_guarded_interactive_login()


def test_explicit_flag_reaches_policy(manager, attended):
    LoginAttemptState().record(TENANT, OUTCOME_TIMEOUT)
    with pytest.raises(click.ClickException, match='was not completed'):
        manager.get_token()

    manager.explicit_login = True
    with pytest.raises(AssertionError, match='should not have been called'):
        manager.get_token()  # cooldown bypassed, so it proceeds to the (stubbed) browser login
