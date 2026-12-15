import sys, ast
sys.path.insert(0, "/home/razinka/wt-review-1215/shyfem-ui")
src = open("/home/razinka/wt-review-1215/shyfem-ui/shyfem_ui/services/simulation_logic.py").read()
from shyfem_ui.services.simulation_logic import generate_template
tree = ast.parse(src)
names = []
for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef) and node.name == "generate_template":
        for sub in ast.walk(node):
            if isinstance(sub, ast.Dict):
                for k in sub.keys:
                    if isinstance(k, ast.Constant) and isinstance(k.value, str): names.append(k.value)
                break
for n in names:
    open(f"{n}.str", "w").write(generate_template(n))
print(" ".join(names))
