import sys
from pathlib import Path
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
from shyfem_ui.pages.ensemble import _combo_label, _apply_param_combo
from shyfem_ui.services.parser_str import StrParser
from shyfem_ui.services.str_validator import validate_str
src = Path("/home/razinka/wt-review-1215/testcases/examples/mar_menor/mm_hyd_00.str")
base = StrParser.parse_file(src)
combo = {("para", "/data/shyfem/bob/loot"): "1"}
label = _combo_label(combo, 0)
work = Path("/data/shyfem/alice/proj/sweep")
print("label:", repr(label))
print("run_dir:", work / label)
variant = _apply_param_combo(base, combo)
msgs = validate_str(variant.sections)
print("validate errors:", [m.message for m in msgs if m.level == "error"])
print("validate warnings:", [m.message for m in msgs if m.level == "warning"][:3])
text = StrParser.generate(variant)
print("generated line:", [l for l in text.splitlines() if "loot" in l])
member = validate_str(StrParser.parse(text).sections)
print("member errors:", [m.message for m in member if m.level == "error"])
