import hashlib
import json
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from .checkout_lock import CheckoutLock
from .encryption import InvalidPassphraseException, StringEncryption
from .private_files import check_path, prepare_storage, private_writer


class Cache:
    def __init__(self, passphrase: Optional[str] = None):
        self.passphrase = passphrase
        self.string_encryptor = StringEncryption(passphrase=self.passphrase)
        self.base_path = str(prepare_storage())
        self.path = str(Path(self.base_path) / 'pybritive.cache')  # handle os specific separators properly
        self.cache = {}
        if not check_path(self.path):
            with CheckoutLock.for_file(self.path):
                if not check_path(self.path):
                    with private_writer(self.path) as stream:
                        json.dump({'profiles': []}, stream)
        self.load()

    def load(self):
        with open(self.path, encoding='utf-8') as f:
            try:
                self.cache = json.loads(f.read())
            except json.decoder.JSONDecodeError:
                self.cache = {}

        self.cache = {'profiles': [], 'awscredentialprocess': {}, 'kube-exec': {}, 'banners': {}, **self.cache}

    @contextmanager
    def _update(self):
        with CheckoutLock.for_file(self.path):
            self.load()
            yield
            with private_writer(self.path) as stream:
                json.dump(self.cache, stream, indent=2, default=str)

    def get_profiles(self):
        return self.cache.get('profiles', [])

    def save_profiles(self, profiles: list):
        with self._update():
            self.cache['profiles'] = list(dict.fromkeys(self.cache['profiles'] + profiles))

    def clear(self):
        # write empty cache file
        with self._update():
            self.cache = {'profiles': [], 'awscredentialprocess': {}, 'kube-exec': {}, 'banners': {}}

    def clear_kubeconfig(self):
        # delete kube config if it exists
        kubeconfig = Path(self.base_path) / 'kube' / 'config'
        with CheckoutLock.for_file(kubeconfig):
            kubeconfig.unlink(missing_ok=True)

    def get_credentials(self, profile_name: str, mode: str = 'awscredentialprocess'):
        try:
            ciphertext = self.cache[mode].get(profile_name.lower())
            if not ciphertext:
                return None
            return json.loads(self.string_encryptor.decrypt(ciphertext))
        except InvalidPassphraseException:  # if we cannot decrypt don't error - just make the API call to get the creds
            return None

    def save_credentials(self, profile_name: str, credentials: dict, mode: str = 'awscredentialprocess'):
        ciphertext = self.string_encryptor.encrypt(json.dumps(credentials, default=str))
        with self._update():
            self.cache[mode][profile_name.lower()] = ciphertext

    def clear_credentials(self, profile_name: str, mode: str = 'awscredentialprocess'):
        with self._update():
            self.cache[mode].pop(profile_name.lower(), None)

    @staticmethod
    def hash_banner(banner: dict) -> str:
        return hashlib.sha512(json.dumps(banner, default=str)).hexdigest()

    def banner_expired(self, tenant: str) -> bool:
        cached_banner_data = self.cache.get('banners', {}).get(tenant)
        expires = 0
        if cached_banner_data is not None:
            expires = cached_banner_data.get('expires', 0)
        return expires < int(time.time())

    def save_banner(self, tenant: str, banner: dict) -> bool:
        # if someone called this then we simply save the banner
        # regardless of whether the cached record has expired yet
        # as we assume the caller knows what they are doing

        new_hash = hashlib.sha512(json.dumps(banner, default=str, sort_keys=True).encode('utf-8')).hexdigest()
        with self._update():
            cached_hash = self.cache['banners'].get(tenant, {}).get('hash', '')
            self.cache['banners'][tenant] = {'hash': new_hash, 'expires': int(time.time()) + (5 * 60)}

        # return True if the hashes have changed, False is they are equal
        return cached_hash != new_hash
