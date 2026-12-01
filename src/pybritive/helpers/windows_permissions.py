"""Native Windows file creation and DACL verification for private storage."""

import msvcrt
import os
import stat

import ntsecuritycon
import pywintypes
import win32api
import win32con
import win32file
import win32security as security


def _descriptor(directory):
    token = security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        user, _ = security.GetTokenInformation(token, security.TokenUser)
    finally:
        token.Close()
    sid = security.ConvertSidToStringSid(user)
    flags = 'OICI' if directory else ''
    return security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        f'O:{sid}D:P(A;{flags};FA;;;{sid})', security.SDDL_REVISION_1
    )


def _attributes(directory):
    attributes = pywintypes.SECURITY_ATTRIBUTES()
    attributes.bInheritHandle = False
    attributes.SECURITY_DESCRIPTOR = _descriptor(directory)
    return attributes


def create_directory(path):
    try:
        win32file.CreateDirectory(str(path), _attributes(True))
    except pywintypes.error as exc:
        if exc.winerror == 183:
            raise FileExistsError(str(path)) from exc
        raise OSError(f'Cannot create private directory {path}: {exc.strerror}') from exc


def create_file(path):
    try:
        handle = win32file.CreateFile(
            str(path),
            win32con.GENERIC_READ | win32con.GENERIC_WRITE,
            win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE,
            _attributes(False),
            win32con.CREATE_NEW,
            win32con.FILE_ATTRIBUTE_NORMAL,
            None,
        )
    except pywintypes.error as exc:
        if exc.winerror in (80, 183):
            raise FileExistsError(str(path)) from exc
        raise OSError(f'Cannot create private file {path}: {exc.strerror}') from exc
    return msvcrt.open_osfhandle(handle.Detach(), os.O_RDWR | os.O_BINARY)


def _repair(handle, directory):
    # On Windows, path.stat() may omit the link count for an open file.
    # Check and repair the same object even if another writer replaces it.
    info = win32file.GetFileInformationByHandle(handle)
    if info[0] & stat.FILE_ATTRIBUTE_REPARSE_POINT or bool(info[0] & stat.FILE_ATTRIBUTE_DIRECTORY) != directory:
        raise ValueError('unexpected file type or link')
    if not directory and info[7] != 1:
        raise ValueError('refusing to modify a multiply linked file')
    desired = _descriptor(directory)
    user = desired.GetSecurityDescriptorOwner()
    flags = security.OWNER_SECURITY_INFORMATION | security.DACL_SECURITY_INFORMATION

    def matches():
        actual = security.GetSecurityInfo(handle, security.SE_FILE_OBJECT, flags)
        if actual.GetSecurityDescriptorOwner() != user:
            raise ValueError('not owned by the current user')
        control, _ = actual.GetSecurityDescriptorControl()
        acl = actual.GetSecurityDescriptorDacl()
        if not (control & security.SE_DACL_PROTECTED) or acl is None or acl.GetAceCount() != 1:
            return False
        return acl.GetAce(0) == desired.GetSecurityDescriptorDacl().GetAce(0)

    if matches():
        return False
    security.SetSecurityInfo(
        handle,
        security.SE_FILE_OBJECT,
        security.DACL_SECURITY_INFORMATION | security.PROTECTED_DACL_SECURITY_INFORMATION,
        None,
        None,
        desired.GetSecurityDescriptorDacl(),
        None,
    )
    if not matches():
        raise ValueError('could not verify owner-only Windows ACL')
    return True


def repair(path, directory):
    try:
        handle = win32file.CreateFile(
            str(path),
            win32con.READ_CONTROL | win32con.WRITE_DAC | ntsecuritycon.FILE_READ_ATTRIBUTES,
            win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE,
            None,
            win32con.OPEN_EXISTING,
            win32con.FILE_FLAG_BACKUP_SEMANTICS | win32file.FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        try:
            return _repair(handle, directory)
        finally:
            handle.Close()
    except pywintypes.error as exc:
        raise OSError(f'Windows ACL error {exc.winerror}: {exc.strerror}') from exc


def replace_ssh_key(temporary, path):
    # Older CLI releases set the Windows read-only attribute on PEM files.
    # It blocks replacement even after the owner-only ACL is in place.
    # Retire this in a future major release once users have regenerated those keys.
    try:
        readonly = path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
    except FileNotFoundError:
        readonly = False
    if readonly:
        os.chmod(path, stat.S_IWRITE)
    try:
        os.replace(temporary, path)
    except OSError:
        if readonly:
            os.chmod(path, stat.S_IREAD)
        raise
