import sys, glob, os
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
from shyfem_ui.services.parser_str import StrParser
from shyfem_ui.services.str_validator import validate_str
for f in sorted(glob.glob("*.str")):
    msgs = validate_str(StrParser.parse_file(f).sections)
    errs = [m.message for m in msgs if m.level == "error"]
    print(f"{f:26s} validator errors={len(errs)} {[e[:70] for e in errs[:2]]}")
