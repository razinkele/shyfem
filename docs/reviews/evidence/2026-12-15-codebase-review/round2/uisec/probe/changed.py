import ast, re, subprocess, sys
R = "/home/razinka/wt-review-1215"
targets = {
 "shyfem-ui/shyfem_ui/components/str_editor.py": ["_handle_save"],
 "shyfem-ui/shyfem_ui/pages/compare.py": ["_generate_comparison_report"],
 "shyfem-ui/shyfem_ui/pages/ensemble.py": ["_submit_ensemble", "_combo_label", "_copy_fixed_inputs"],
 "shyfem-ui/shyfem_ui/pages/grid_prep.py": ["_run_shypre", "_run_shybas"],
 "shyfem-ui/shyfem_ui/pages/home.py": ["_create_project", "_create_tutorial_project", "_do_import_grid", "_do_clone", "_do_import_project", "_do_export", "_do_share"],
 "shyfem-ui/shyfem_ui/pages/files.py": ["_handle_upload", "_do_delete", "_seed_tutorial", "_download"],
 "shyfem-ui/shyfem_ui/pages/partitioning.py": ["_run_shyparts"],
 "shyfem-ui/shyfem_ui/pages/postprocess.py": ["_run_shyelab", "_batch_run", "_batch_convert", "_run_preset"],
 "shyfem-ui/shyfem_ui/pages/run.py": ["_submit_job", "_launch_workflow"],
 "shyfem-ui/shyfem_ui/pages/boxmodel.py": ["_save_manifest", "_build", "_cancel"],
 "shyfem-ui/shyfem_ui/pages/mesh_builder.py": ["_on_save"],
 "shyfem-ui/shyfem_ui/pages/simulation.py": ["_confirm_save"],
 "shyfem-ui/shyfem_ui/pages/physics.py": ["save_file", "save_into_other_file"],
 "shyfem-ui/shyfem_ui/services/file_service.py": ["upload_file", "delete_file", "seed_tutorial_files"],
}
for f, names in targets.items():
    diff = subprocess.run(["git","-C",R,"diff","-U0","d011fd9f","3b98f241","--",f],capture_output=True,text=True).stdout
    changed=set()
    for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        s=int(m.group(1)); n=int(m.group(2) or 1)
        changed.update(range(s, s+max(n,1)))
    tree = ast.parse(open(f"{R}/{f}").read())
    for node in ast.walk(tree):
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name in names:
            rng = set(range(node.lineno, node.end_lineno+1))
            print(f"{f.split('shyfem_ui/')[1]}:{node.lineno} {node.name}: {'CHANGED' if rng & changed else 'unchanged'} ({len(rng & changed)} lines)")
