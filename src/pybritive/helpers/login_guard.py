"""
Guards against starting a browser based interactive login when no person is able to complete it.

Helpers such as `pybritive-aws-cred-process` and `pybritive-kube-exec` are frequently invoked by tools that run
without a person watching (IDE plugins, background jobs, CI). When the cached Britive session has expired, those
invocations used to open a browser tab and poll for ~2 minutes, then repeat on the next invocation. This module decides
whether an interactive login should be attempted at all.

Rules (mode `auto`, the default):
  1. A person must be at a terminal: the process needs a controlling terminal and must be in its foreground process
     group (on Windows: a console must be attached).
  2. If the last interactive login for the tenant timed out within the cooldown window, fail fast instead of opening
     another browser tab. An explicit `pybritive login` bypasses the cooldown.

The mode can be set with the `PYBRITIVE_INTERACTIVE_LOGIN` environment variable or the `interactive_login` global
config setting: `auto`, `always` (previous behaviour, no checks) or `never` (only an explicit `pybritive login`, run
from a terminal, may open a browser).
"""

import contextlib
import json
import os
import time
from pathlib import Path
from typing import Optional

INTERACTIVE_LOGIN_ENV_VAR = 'PYBRITIVE_INTERACTIVE_LOGIN'
INTERACTIVE_LOGIN_MODES = ('auto', 'always', 'never')
DEFAULT_INTERACTIVE_LOGIN_MODE = 'auto'
LOGIN_TIMEOUT_COOLDOWN_SECONDS = 600
# interactive login sleeps 3s then polls up to 60 times, ~2s apart, so allow a little longer than that
LOGIN_LOCK_TIMEOUT_SECONDS = 180.0

OUTCOME_SUCCESS = 'success'
OUTCOME_TIMEOUT = 'timeout'


class InteractiveLoginNotAllowed(Exception):
    pass


def has_attended_terminal() -> bool:
    """Return True when a person can plausibly see and respond to this process."""
    if os.name == 'nt':
        try:
            with open('CONIN$', encoding='utf-8'):  # fails when no console is attached to the process
                return True
        except OSError:
            return False

    try:
        fd = os.open('/dev/tty', os.O_RDWR | os.O_NOCTTY)
    except OSError:  # ENXIO: no controlling terminal (IDE plugin, launchd/systemd, cron, CI runner)
        return False
    try:
        # a background job (`cmd &`) still has a controlling terminal but is not its foreground process group
        return os.tcgetpgrp(fd) == os.getpgrp()
    except OSError:
        return False
    finally:
        os.close(fd)


def resolve_mode(config_value: Optional[str] = None) -> str:
    """Environment variable wins over config; unknown values fall back to the default."""
    value = (os.getenv(INTERACTIVE_LOGIN_ENV_VAR) or config_value or DEFAULT_INTERACTIVE_LOGIN_MODE).strip().lower()
    return value if value in INTERACTIVE_LOGIN_MODES else DEFAULT_INTERACTIVE_LOGIN_MODE


class LoginAttemptState:
    """Remembers the outcome of the most recent interactive login per tenant in ~/.britive."""

    def __init__(self) -> None:
        home = os.getenv('PYBRITIVE_HOME_DIR', str(Path.home()))
        self.path = Path(home) / '.britive' / 'pybritive.login-attempts'

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp_path = self.path.with_name(f'{self.path.name}.{os.getpid()}.tmp')
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(data, f)
            os.replace(tmp_path, self.path)
        except OSError:
            with contextlib.suppress(OSError):
                tmp_path.unlink()

    def record(self, tenant: str, outcome: str) -> None:
        data = self._load()
        data[tenant.lower()] = {'outcome': outcome, 'timestamp': time.time()}
        self._save(data)

    def seconds_since_timeout(self, tenant: str) -> Optional[float]:
        """Seconds since the last attempt if it timed out, otherwise None."""
        entry = self._load().get(tenant.lower())
        if not isinstance(entry, dict) or entry.get('outcome') != OUTCOME_TIMEOUT:
            return None
        try:
            return max(0.0, time.time() - float(entry['timestamp']))
        except (KeyError, TypeError, ValueError):
            return None


def check_interactive_login_allowed(
    tenant: str,
    mode: str,
    explicit: bool = False,
    state: Optional[LoginAttemptState] = None,
    cooldown_seconds: int = LOGIN_TIMEOUT_COOLDOWN_SECONDS,
) -> None:
    """Raise InteractiveLoginNotAllowed with a user facing reason when an interactive login should not start."""
    if mode == 'always':
        return

    run_login = f'Run `pybritive login -t {tenant}` in a terminal, then retry.'

    if mode == 'never' and not explicit:
        raise InteractiveLoginNotAllowed(
            f'Britive session for tenant {tenant} is missing or expired and automatic browser login is disabled '
            f'({INTERACTIVE_LOGIN_ENV_VAR}/interactive_login is set to never). {run_login}'
        )

    if not has_attended_terminal():
        raise InteractiveLoginNotAllowed(
            f'Britive session for tenant {tenant} is missing or expired and no one is at a terminal to complete a '
            f'browser login. {run_login} To allow browser logins without a terminal, set '
            f'{INTERACTIVE_LOGIN_ENV_VAR}=always.'
        )

    if explicit:
        return

    since_timeout = (state or LoginAttemptState()).seconds_since_timeout(tenant)
    if since_timeout is not None and since_timeout < cooldown_seconds:
        retry_in = int(cooldown_seconds - since_timeout)
        raise InteractiveLoginNotAllowed(
            f'The last browser login for tenant {tenant} was not completed. Not opening another one for '
            f'{retry_in}s. {run_login}'
        )
