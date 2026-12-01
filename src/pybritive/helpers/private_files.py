import os
import stat
import sys
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

import click

if os.name == 'nt':
    from . import windows_permissions
elif sys.platform == 'darwin':
    from . import macos_permissions


def storage_dir():
    return Path(os.environ.get('PYBRITIVE_HOME_DIR', Path.home())) / '.britive'


def _check_parent(path):
    """Reject foreign-owned or publicly writable, non-sticky POSIX parents."""
    if os.name == 'nt':
        return
    parent = Path(path).absolute().parent
    resolved = parent.resolve()
    for directory in dict.fromkeys((parent, *parent.parents, resolved, *resolved.parents)):
        try:
            info = directory.stat()
        except FileNotFoundError:
            continue
        if info.st_uid not in (0, os.geteuid()) or (info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX):
            raise click.ClickException(f'Cannot secure {path}: untrusted parent directory {directory}.')


def check_path(path, mode=0o600, *, directory=False):
    """Check an existing path without following links. Return False if absent."""
    path = Path(path)
    expected = f'{mode:04o}' if os.name != 'nt' else 'a private Windows ACL'
    try:
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        valid_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
        if not valid_type or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('unexpected file type or link')
        if os.name == 'nt':
            if not windows_permissions.repair(path, directory):
                return True
            previous = 'a different Windows ACL'
        else:
            if not directory and info.st_nlink != 1:
                raise ValueError('refusing to modify a multiply linked file')
            if info.st_uid != os.geteuid():
                raise ValueError('not owned by the current user')
            previous = f'{stat.S_IMODE(info.st_mode):04o}'
            extended_acl = sys.platform == 'darwin' and macos_permissions.has_acl(path)
            if stat.S_IMODE(info.st_mode) == mode and not extended_acl:
                return True
            if extended_acl:
                macos_permissions.remove_acl(path)
                previous += ' with extended ACL'
            os.chmod(path, mode, follow_symlinks=False)
            verified = path.lstat()
            if not os.path.samestat(info, verified) or stat.S_IMODE(verified.st_mode) != mode:
                raise ValueError('permission reset could not be verified')
    except (OSError, ValueError, NotImplementedError) as exc:
        raise click.ClickException(f'Cannot secure {path}: expected {expected}; {exc}') from exc
    click.echo(f'Warning: reset permissions on {path} from {previous} to {expected}.', err=True)
    return True


def check_destination(path, mode=0o600):
    _check_parent(path)
    return check_path(path, mode)


def private_directory(path):
    path = Path(path)
    if not check_path(path, 0o700, directory=True):
        try:
            if os.name == 'nt':
                windows_permissions.create_directory(path)
            else:
                path.mkdir(mode=0o700)
        except FileExistsError:
            pass  # another invocation created it
        check_path(path, 0o700, directory=True)
    return path


def prepare_storage():
    root = storage_dir()
    _check_parent(root)
    root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    return private_directory(root)


def audit_storage():
    root = storage_dir()
    _check_parent(root)
    if not check_path(root, 0o700, directory=True):
        return
    for name in ('pybritive.config', 'pybritive.credentials', 'pybritive.credentials.encrypted', 'pybritive.cache'):
        check_path(root / name)
    for name, patterns in (
        ('locks', ('*.lock',)),
        ('ssh', ('*.pem', '[0-9a-f]' * 32)),
        ('pybritive-gcloud-key-files', ('*.json',)),
        ('kube', ('config',)),
    ):
        folder = root / name
        if check_path(folder, 0o700, directory=True):
            # iterdir reports permission errors; glob can silently suppress them.
            for entry in folder.iterdir():
                if any(entry.match(pattern) for pattern in (*patterns, '.pybritive-*.tmp')):
                    check_path(entry, 0o400 if name == 'ssh' and entry.suffix == '.pem' else 0o600)
    for entry in root.iterdir():
        if entry.match('.pybritive-*.tmp'):
            check_path(entry)


def check_startup_permissions():
    try:
        audit_storage()
    except (click.ClickException, OSError) as exc:
        sys.exit(f'Error: unable to secure pybritive storage: {exc}')


def create_private_file(path, mode=0o600):
    """Open a new owner-only file exclusively, returning its OS descriptor."""
    if os.name == 'nt':
        fd = windows_permissions.create_file(path)
    else:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, mode)
    try:
        if os.name == 'nt':
            check_path(path)
        else:
            os.fchmod(fd, mode)
    except BaseException:
        os.close(fd)
        raise
    return fd


def ensure_file(path):
    if not check_path(path):
        try:
            os.close(create_private_file(path))
        except FileExistsError:
            check_path(path)


@contextmanager
def _staging_directory(parent):
    if sys.platform == 'darwin' and macos_permissions.has_acl(parent):
        # External output directories may grant inherited access. Leave the
        # user's directory alone and remove inheritance before creating the file.
        with tempfile.TemporaryDirectory(dir=parent, prefix='.pybritive-') as directory:
            yield private_directory(directory)
    else:
        yield parent


@contextmanager
def private_writer(path, *, binary=False, mode=0o600):
    """Publish a complete private file by replacing the destination on the same filesystem."""
    path = Path(path)
    check_destination(path, mode)
    with _staging_directory(path.parent) as staging:
        suffix = '.pem' if mode == 0o400 else '.tmp'
        temporary = staging / f'.pybritive-{uuid.uuid4().hex}{suffix}'
        fd = create_private_file(temporary, mode)
        try:
            with os.fdopen(fd, 'wb' if binary else 'w', encoding=None if binary else 'utf-8') as stream:
                yield stream
            if os.name == 'nt' and mode == 0o400:
                windows_permissions.replace_ssh_key(temporary, path)
            else:
                os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
