"""A STR save whose write fails part-way (a stand-in for ENOSPC: RLIMIT_FSIZE -> EFBIG)."""
import resource, signal, sys, shutil
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
from pathlib import Path
from shyfem_ui.services.parser_str import StrParser
P = Path(__file__).resolve().parent / "strsave"
shutil.copy(P / "orig.str", P / "user.str")
size0 = (P / "user.str").stat().st_size
s = StrParser.parse_file(P / "user.str")
s.sections["para"].parameters  # noqa
s.set_param("para", "ilytyp", 1)
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
resource.setrlimit(resource.RLIMIT_FSIZE, (1000, resource.RLIM_INFINITY))
try:
    StrParser.save(s, P / "user.str")
    print("saved")
except OSError as e:
    print("save raised:", e)
resource.setrlimit(resource.RLIMIT_FSIZE, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
text = (P / "user.str").read_text()
print(f"user.str before: {size0} bytes; after the failed save: {len(text)} bytes; has $end of the last section: {text.rstrip().endswith('$end')}")
