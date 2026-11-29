"""Linux isolation for the local document parser subprocess."""
import ctypes
import errno
import os
from pathlib import Path
import platform
from shutil import which
import sys

from app.ingestion.structured_document import DocumentReadError


_EXECUTE = 1
_WRITE_FILE = 1 << 1
_READ_FILE = 1 << 2
_READ_DIRECTORY = 1 << 3
_READ = _READ_FILE | _READ_DIRECTORY


class _PathRule(ctypes.Structure):
    _pack_ = 1
    _fields_ = [('access', ctypes.c_uint64), ('fd', ctypes.c_int32)]


def isolate_parser(source: Path) -> None:
    """Block new network connections and allow reads only from parser inputs and runtimes."""
    if platform.machine() not in {'x86_64', 'aarch64'}:
        raise DocumentReadError('Structured extraction isolation is unavailable on this worker.')
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
            raise OSError(ctypes.get_errno(), 'prctl')
        _block_network()
        _restrict_files(libc, source)
    except OSError as exc:
        raise DocumentReadError('Structured extraction isolation is unavailable on this worker.') from exc


def _block_network() -> None:
    seccomp = ctypes.CDLL('libseccomp.so.2')
    seccomp.seccomp_init.argtypes = [ctypes.c_uint32]
    seccomp.seccomp_init.restype = ctypes.c_void_p
    seccomp.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    seccomp.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    seccomp.seccomp_load.argtypes = [ctypes.c_void_p]
    seccomp.seccomp_release.argtypes = [ctypes.c_void_p]

    allow, deny = 0x7fff0000, 0x00050000 | errno.EPERM
    context = seccomp.seccomp_init(allow)
    if not context:
        raise OSError('seccomp_init')
    try:
        for name in ('socket', 'socketpair', 'socketcall', 'io_uring_setup', 'ptrace',
                     'process_vm_readv', 'process_vm_writev', 'pidfd_getfd', 'setsid', 'setpgid'):
            syscall = seccomp.seccomp_syscall_resolve_name(name.encode())
            if syscall >= 0 and seccomp.seccomp_rule_add(context, deny, syscall, 0) != 0:
                raise OSError('seccomp_rule_add')
        if seccomp.seccomp_load(context) != 0:
            raise OSError('seccomp_load')
    finally:
        seccomp.seccomp_release(context)


def _restrict_files(libc, source: Path) -> None:
    # Landlock syscall numbers on the supported worker architectures.
    create, add, restrict = 444, 445, 446
    abi = libc.syscall(create, None, 0, 1)
    if abi < 3:
        raise OSError('Landlock ABI 3 is required')
    # ABI 3 covers truncation. The null device is the only writable path.
    rights = ctypes.c_uint64((1 << 15) - 1)
    rules = libc.syscall(create, ctypes.byref(rights), ctypes.sizeof(rights), 0)
    if rules < 0:
        raise OSError(ctypes.get_errno(), 'landlock_create_ruleset')

    def allow(path, access):
        descriptor = os.open(path, os.O_PATH | os.O_CLOEXEC)
        try:
            rule = _PathRule(access, descriptor)
            if libc.syscall(add, rules, 1, ctypes.byref(rule), 0) != 0:
                raise OSError(ctypes.get_errno(), 'landlock_add_rule')
        finally:
            os.close(descriptor)

    try:
        allow(source, _READ_FILE)
        allow('/dev/null', _READ_FILE | _WRITE_FILE)
        app_dir = Path(__file__).resolve().parents[1]
        for directory in {Path(sys.prefix), Path(sys.base_prefix), app_dir, Path('/usr/lib'), Path('/lib64')}:
            if directory.is_dir():
                allow(directory, _READ | _EXECUTE if directory != app_dir else _READ)
        for directory in ('/usr/share/tesseract-ocr', '/usr/share/fonts', '/etc/fonts', '/var/cache/fontconfig',
                          os.environ.get('TESSDATA_PREFIX')):
            if directory and Path(directory).is_dir():
                allow(directory, _READ)
        for filename in ('/etc/ld.so.cache', '/dev/urandom'):
            if Path(filename).exists():
                allow(filename, _READ_FILE)
        executable = os.environ.get('TESSERACT_EXECUTABLE') or which('tesseract')
        if executable:
            allow(executable, _READ_FILE | _EXECUTE)
        if libc.syscall(restrict, rules, 0) != 0:
            raise OSError(ctypes.get_errno(), 'landlock_restrict_self')
    finally:
        os.close(rules)
