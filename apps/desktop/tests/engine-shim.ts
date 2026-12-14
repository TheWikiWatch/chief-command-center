/**
 * A sitecustomize.py for tests that run the real backup engine (backup/chief_backup) with faults it can't inject
 * itself, passed in its PYTHONPATH. Inert unless one of these is set in its environment:
 * - CHIEF_TEST_DISK_FULL=N: every write fails with ENOSPC once N bytes are down (a full disk).
 * - CHIEF_TEST_DIE_AFTER_REPLACE=N: the process dies (exit 9) right after its N-th os.replace (a crash or power cut).
 * - CHIEF_TEST_HELD=text: os.replace of a path containing `text` is refused as Windows refuses a folder with a file in
 *   it open in another program.
 */
export const SITECUSTOMIZE = `
import builtins, errno, io, os
_left = os.environ.get("CHIEF_TEST_DISK_FULL")
if _left is not None:
    _room = [int(_left)]
    _open = io.open

    class _Filling:
        def __init__(self, handle):
            self._handle = handle

        def write(self, data):
            if len(data) > _room[0]:
                if _room[0]:
                    self._handle.write(data[: _room[0]])
                _room[0] = 0
                raise OSError(errno.ENOSPC, "No space left on device")
            _room[0] -= len(data)
            return self._handle.write(data)

        def __getattr__(self, name):
            return getattr(self._handle, name)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._handle.close()

        def __iter__(self):
            return iter(self._handle)

    def _filling_open(file, mode="r", *args, **kwargs):
        handle = _open(file, mode, *args, **kwargs)
        return _Filling(handle) if any(c in mode for c in "wax+") else handle

    builtins.open = io.open = _filling_open

_die = os.environ.get("CHIEF_TEST_DIE_AFTER_REPLACE")
_held = os.environ.get("CHIEF_TEST_HELD")
if _die is not None or _held is not None:
    _replace = os.replace
    _count = [0]

    def _replacing(src, dst, *args, **kwargs):
        if _held and _held in os.fspath(src):
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        _replace(src, dst, *args, **kwargs)
        _count[0] += 1
        if _die is not None and _count[0] == int(_die):
            os._exit(9)

    os.replace = _replacing
`;
