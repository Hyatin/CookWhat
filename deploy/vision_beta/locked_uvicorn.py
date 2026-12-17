"""Start the private Beta process only with unswappable memory and no core files."""
import ctypes
import os
import resource
import sys

resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
libc = ctypes.CDLL(None, use_errno=True)
if libc.prctl(4, 0, 0, 0, 0) != 0:  # Linux PR_SET_DUMPABLE
    raise OSError(ctypes.get_errno(), "Could not disable process dumps")
if libc.mlockall(1 | 2) != 0:  # Linux MCL_CURRENT | MCL_FUTURE
    raise OSError(ctypes.get_errno(), "Could not lock current and future process memory")

from uvicorn.main import main

sys.argv[0] = "uvicorn"
main()
