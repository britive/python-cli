import hashlib
import json
import os
import sys
from contextlib import contextmanager
from importlib import import_module

import click

from .credentials import CredentialManager
from .private_files import storage_dir


@contextmanager
def _keyring_operation(action):
    try:
        yield
    except Exception as exc:
        # Native providers raise different exceptions. Do not print arguments
        # from their exceptions: they may contain credential material.
        raise click.ClickException(
            f'Cannot {action} the native pybritive keyring ({type(exc).__name__}). '
            'Check that the OS credential store is available and unlocked.'
        ) from None


def _native_keyring():
    # Instantiate only the selected platform's native store, never an
    # auto-discovered third-party, plaintext, or null backend.
    providers = {
        'darwin': ('macOS', 'Keyring'),
        'win32': ('Windows', 'WinVaultKeyring'),
        'linux': ('SecretService', 'Keyring'),
    }
    if sys.platform not in providers:
        raise click.ClickException(f'No native keyring backend for {sys.platform}.')
    module, name = providers[sys.platform]
    with _keyring_operation('open'):
        return getattr(import_module(f'keyring.backends.{module}'), name)()


class KeyringCredentialManager(CredentialManager):
    def __init__(self, tenant_name, tenant_alias, cli, **kwargs):
        self.store = _native_keyring()
        identity = json.dumps([os.path.normcase(str(storage_dir().resolve())), tenant_name.lower(), tenant_alias])
        self.service = f'pybritive:{hashlib.sha256(identity.encode()).hexdigest()}'
        super().__init__(tenant_name, tenant_alias, cli, **kwargs)

    def load(self, full=False):
        with _keyring_operation('read'):
            value = self.store.get_password(self.service, self.alias)
            return json.loads(value) if value is not None else None

    def save(self, credentials):
        record = {field: credentials[field] for field in ('accessToken', 'safeExpirationTime')}
        payload = json.dumps(record, separators=(',', ':'))
        # WinVaultKeyring stores strings as UTF-16; CredWrite caps a generic
        # credential blob at CRED_MAX_CREDENTIAL_BLOB_SIZE (2560 bytes).
        if sys.platform == 'win32' and len(payload.encode('utf-16-le')) > 2560:
            raise click.ClickException(
                'This session is too large for Windows Credential Manager. '
                'Select encrypted-file explicitly to store it there instead.'
            )
        with _keyring_operation('write'):
            self.store.set_password(self.service, self.alias, payload)
        self.credentials = record

    def delete(self):
        with _keyring_operation('clear'):
            if self.store.get_password(self.service, self.alias) is not None:
                self.store.delete_password(self.service, self.alias)
        self.credentials = None
