"""Prepare ERB replacements off the live VM, retaining unselected sources and active frames."""
from collections import defaultdict, deque
from .config1824 import boolean
from .console import Console
from .data import GameData
from .jsonl_api import ProtocolError
from .program import Program
from .runtime import VM


def prepare(vm, options, action, paths, output):
    old = vm.program
    root = old.root
    sources = {}
    for row in old.files:
        name = row["file"]
        sources[root/name] = old.original_source[name], row
    recursive = boolean(vm.data.config.get("SearchSubdirectory", "NO"))
    def files(folder):
        return folder.rglob("*") if recursive else folder.iterdir()

    if action == "reload_all":
        folder = next((p for p in root.iterdir() if p.is_dir() and p.name.upper()=="ERB"), None)
        candidates = files(folder) if folder else sources
        selected = {p for p in candidates if p.is_file() and p.suffix.upper()==".ERB"}
        for path in list(sources):
            if path.suffix.upper()==".ERB" and path not in selected:
                del sources[path]
    elif action == "reload_folder":
        selected = {p for p in files(paths[0]) if p.is_file() and p.suffix.upper()==".ERB"}
    else:
        selected = set(paths)
    if not selected:
        raise ProtocolError("invalid_path","No ERB files selected")
    for path in selected:
        if not path.resolve().is_relative_to(root):
            raise ProtocolError("invalid_path","ERB leaves game root")
        sources[path] = None
    sources = dict(sorted(sources.items(),key=lambda item:str(item[0]).casefold()))
    program = Program(root, options.encoding, options.debug, source_snapshot=sources)
    program.strict_uncalled_guard = old.strict_uncalled_guard
    if program.load_errors:
        raise program.load_errors[0]
    # Active call frames keep their prior Function and variables. Keep UIDs
    # stable for registered functions and assign disjoint UIDs to new ones.
    old_ids = defaultdict(deque)
    next_uid = 0
    for group in old.functions.values():
        for fn in group:
            old_ids[fn.name,fn.location.path].append(fn.uid)
            next_uid = max(next_uid, fn.uid+1)
    for group in program.functions.values():
        for fn in group:
            ids = old_ids[fn.name,fn.location.path]
            if ids:
                fn.uid = ids.popleft()
            else:
                fn.uid = next_uid
                next_uid += 1
    candidate = VM(program, GameData(root,options.encoding), Console(inputs=(), output=output),
                   options.seed, options.max_steps, options.max_frames, expression_backend=vm.expression_backend)
    from .load_registration import require_executable
    require_executable(candidate)
    candidate.replaced_sources = {p.relative_to(root).as_posix() for p in selected}
    return candidate


def install(vm, candidate):
    # Keep a live static/legacy variable only when its declaration is compatible.
    for new,old in ((candidate.static,vm.static),(candidate.legacy,vm.legacy)):
        for key,scope in new.items():
            previous = old.get(key,{})
            for name,var in list(scope.items()):
                prior = previous.get(name)
                if prior is not None and var is not None and prior.dims == var.dims and prior.string == var.string:
                    scope[name] = prior
    for frame in vm.frames:
        caller = frame.function
        if caller.location.path in candidate.replaced_sources and not hasattr(caller, "bound_calls"):
            caller.bound_calls = vm.program.functions
    vm.program = candidate.program
    vm.legacy,vm.static,vm.declarations = candidate.legacy,candidate.static,candidate.declarations
    vm.static_initial,vm.legacy_initial = candidate.static_initial,candidate.legacy_initial
    vm.invalidate_execution_cache()

