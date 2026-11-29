"""Files only their owner can open, as verity-dbtool writes them (server/src/tools/OwnerOnlyFile.cpp): on POSIX made
anew with O_EXCL and mode 0600; on Windows, where a mode means nothing, made with a protected access list that allows
the current user alone, so the folder's inherited entries do not apply. A file is always made anew, so it never keeps
an old file's rules. No dependency beyond ctypes."""

import os

if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    TOKEN_QUERY = 0x0008
    TOKEN_USER = 1
    ACL_REVISION = 2
    FILE_ALL_ACCESS = 0x001F01FF
    SECURITY_DESCRIPTOR_REVISION = 1
    SE_DACL_PROTECTED = 0x1000
    GENERIC_WRITE = 0x40000000
    CREATE_NEW = 1
    FILE_ATTRIBUTE_NORMAL = 0x80
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    SE_FILE_OBJECT = 1
    DACL_SECURITY_INFORMATION = 0x4
    ACCESS_ALLOWED_ACE_TYPE = 0

    class SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                    ("bInheritHandle", wintypes.BOOL)]

    class ACL(ctypes.Structure):
        _fields_ = [("AclRevision", ctypes.c_ubyte), ("Sbz1", ctypes.c_ubyte), ("AclSize", wintypes.WORD),
                    ("AceCount", wintypes.WORD), ("Sbz2", wintypes.WORD)]

    def _fn(dll, name, restype, *argtypes):
        function = getattr(dll, name)
        function.restype = restype
        function.argtypes = argtypes
        return function

    _GetCurrentProcess = _fn(_kernel, "GetCurrentProcess", wintypes.HANDLE)
    _CloseHandle = _fn(_kernel, "CloseHandle", wintypes.BOOL, wintypes.HANDLE)
    _LocalFree = _fn(_kernel, "LocalFree", ctypes.c_void_p, ctypes.c_void_p)
    _CreateFileW = _fn(_kernel, "CreateFileW", wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       ctypes.POINTER(SECURITY_ATTRIBUTES), wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    _OpenProcessToken = _fn(_advapi, "OpenProcessToken", wintypes.BOOL, wintypes.HANDLE, wintypes.DWORD,
                            ctypes.POINTER(wintypes.HANDLE))
    _GetTokenInformation = _fn(_advapi, "GetTokenInformation", wintypes.BOOL, wintypes.HANDLE, ctypes.c_int,
                               ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    _GetLengthSid = _fn(_advapi, "GetLengthSid", wintypes.DWORD, ctypes.c_void_p)
    _EqualSid = _fn(_advapi, "EqualSid", wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p)
    _InitializeAcl = _fn(_advapi, "InitializeAcl", wintypes.BOOL, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD)
    _AddAccessAllowedAce = _fn(_advapi, "AddAccessAllowedAce", wintypes.BOOL, ctypes.c_void_p, wintypes.DWORD,
                               wintypes.DWORD, ctypes.c_void_p)
    _InitializeSecurityDescriptor = _fn(_advapi, "InitializeSecurityDescriptor", wintypes.BOOL, ctypes.c_void_p,
                                        wintypes.DWORD)
    _SetSecurityDescriptorDacl = _fn(_advapi, "SetSecurityDescriptorDacl", wintypes.BOOL, ctypes.c_void_p,
                                     wintypes.BOOL, ctypes.c_void_p, wintypes.BOOL)
    _SetSecurityDescriptorControl = _fn(_advapi, "SetSecurityDescriptorControl", wintypes.BOOL, ctypes.c_void_p,
                                        wintypes.WORD, wintypes.WORD)
    _GetSecurityDescriptorControl = _fn(_advapi, "GetSecurityDescriptorControl", wintypes.BOOL, ctypes.c_void_p,
                                        ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD))
    _GetNamedSecurityInfoW = _fn(_advapi, "GetNamedSecurityInfoW", wintypes.DWORD, wintypes.LPCWSTR, ctypes.c_int,
                                 wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                 ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
    _GetAce = _fn(_advapi, "GetAce", wintypes.BOOL, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))

    def _current_user():
        """The current user's TOKEN_USER, in a buffer the caller keeps; its first member points at the SID."""
        token = wintypes.HANDLE()
        if not _OpenProcessToken(_GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)):
            raise OSError(ctypes.get_last_error(), "cannot read the current user's token")
        try:
            size = wintypes.DWORD(0)
            _GetTokenInformation(token, TOKEN_USER, None, 0, ctypes.byref(size))
            buffer = ctypes.create_string_buffer(size.value)
            if not _GetTokenInformation(token, TOKEN_USER, buffer, size, ctypes.byref(size)):
                raise OSError(ctypes.get_last_error(), "cannot read the current user's token")
        finally:
            _CloseHandle(token)
        return buffer, ctypes.c_void_p.from_buffer(buffer).value

    def _create(path: str):
        keep, sid = _current_user()
        # one entry: the current user, every right; protected, so the folder's inherited entries do not apply
        size = ctypes.sizeof(ACL) + 12 + _GetLengthSid(sid)  # ACCESS_ALLOWED_ACE is 12 bytes before the SID's own
        acl = ctypes.create_string_buffer(size)
        descriptor = ctypes.create_string_buffer(64)  # SECURITY_DESCRIPTOR: 40 bytes on 64-bit, 20 on 32-bit
        if not (_InitializeAcl(acl, size, ACL_REVISION) and
                _AddAccessAllowedAce(acl, ACL_REVISION, FILE_ALL_ACCESS, sid) and
                _InitializeSecurityDescriptor(descriptor, SECURITY_DESCRIPTOR_REVISION) and
                _SetSecurityDescriptorDacl(descriptor, True, acl, False) and
                _SetSecurityDescriptorControl(descriptor, SE_DACL_PROTECTED, SE_DACL_PROTECTED)):
            raise OSError(ctypes.get_last_error(), f"cannot make an owner-only access list for {path}")
        attributes = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), ctypes.addressof(descriptor), False)
        handle = _CreateFileW(path, GENERIC_WRITE, 0, ctypes.byref(attributes), CREATE_NEW, FILE_ATTRIBUTE_NORMAL,
                              None)
        if handle is None or handle == INVALID_HANDLE_VALUE:
            raise OSError(ctypes.get_last_error(), f"cannot create {path}")
        del keep
        return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)

    def is_owner_only(path: str) -> bool:
        """True when the file's access list is protected and allows the current user alone."""
        dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
        if _GetNamedSecurityInfoW(os.path.abspath(path), SE_FILE_OBJECT, DACL_SECURITY_INFORMATION, None, None,
                                  ctypes.byref(dacl), None, ctypes.byref(descriptor)) != 0:
            return False
        try:
            keep, sid = _current_user()
            control, revision = wintypes.WORD(), wintypes.DWORD()
            if not dacl.value or not _GetSecurityDescriptorControl(descriptor, ctypes.byref(control),
                                                                   ctypes.byref(revision)):
                return False
            count = ACL.from_address(dacl.value).AceCount
            if not control.value & SE_DACL_PROTECTED or count == 0:
                return False
            for index in range(count):
                ace = ctypes.c_void_p()
                if not _GetAce(dacl, index, ctypes.byref(ace)):
                    return False
                if ctypes.c_ubyte.from_address(ace.value).value == ACCESS_ALLOWED_ACE_TYPE:
                    if not _EqualSid(ace.value + 8, sid):  # SidStart follows the header and the mask
                        return False
            del keep
            return True
        finally:
            _LocalFree(descriptor)

else:
    import stat

    def _create(path: str):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_CLOEXEC", 0), 0o600)
        os.fchmod(fd, 0o600)  # the umask can only narrow it; set it exactly
        return fd

    def is_owner_only(path: str) -> bool:
        """True when only the file's owner, the current user, has any access to it."""
        info = os.stat(path)
        return info.st_uid == os.geteuid() and not stat.S_IMODE(info.st_mode) & 0o077


def write_owner_only(path: str, data: bytes) -> None:
    """Writes `data` to `path`, made anew (an old file at `path` is removed first) so only its owner can open it."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    if os.path.lexists(path):
        os.remove(path)
    with os.fdopen(_create(path), "wb") as handle:
        handle.write(data)
