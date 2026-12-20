"""UI half: what does the Physics page write when the user picks a wave model?
Uses the page's own collect function with a stand-in for the browser inputs."""
import sys
from pathlib import Path
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
from shiny.types import SilentException
from shyfem_ui.pages import physics
from shyfem_ui.services.parser_str import StrParser

src = Path("/home/razinka/wt-review-1215/testcases/examples/mar_menor/mm_hyd_00.str")
sf = StrParser.parse_file(src)

class Inputs:                      # every input "never rendered" except the wave select
    def __getitem__(self, input_id):
        if input_id == "iwave":
            return lambda: "1"
        def never(): raise SilentException()
        return never

errors, purged = physics._collect_panel_values(Inputs(), sf)
print("errors:", errors)
out = Path("ui_saved.str")
StrParser.save(sf, out)
print(out.read_text())
