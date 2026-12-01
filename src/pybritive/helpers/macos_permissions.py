import ctypes
import errno
import os
import subprocess

# Darwin extended ACLs can grant access even when the POSIX mode is 0600.
_libc = ctypes.CDLL(None, use_errno=True)
_libc.acl_get_link_np.argtypes = (ctypes.c_char_p, ctypes.c_int)
_libc.acl_get_link_np.restype = ctypes.c_void_p
_libc.acl_free.argtypes = (ctypes.c_void_p,)
_ACL_TYPE_EXTENDED = 0x100


def has_acl(path):
    acl = _libc.acl_get_link_np(os.fsencode(path), _ACL_TYPE_EXTENDED)
    if acl:
        _libc.acl_free(acl)
        return True
    error = ctypes.get_errno()
    # Darwin returns ENOENT for a file without an extended ACL.
    if error in (errno.ENOENT, errno.ENOTSUP):
        return False
    raise OSError(error, os.strerror(error), path)


def remove_acl(path):
    result = subprocess.run(
        ['/bin/chmod', '-h', '-N', os.path.abspath(path)], capture_output=True, text=True, check=False
    )
    if result.returncode or has_acl(path):
        raise OSError(result.stderr.strip() or 'unable to remove extended ACL')
