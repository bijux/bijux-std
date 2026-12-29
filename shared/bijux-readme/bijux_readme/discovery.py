"""Select complete native package membership without an editable badge registry."""
from pathlib import Path
from .metadata import document, require


def matching(root, patterns, filename, *, optional=False):
    require(isinstance(patterns, list) and (patterns or optional) and len(patterns) <= 128,
            'Native workspace membership must be a bounded array')
    result = set()
    for pattern in patterns:
        require(isinstance(pattern, str) and pattern and not Path(pattern).is_absolute()
                and '..' not in Path(pattern).parts and '**' not in pattern,
                'Native workspace membership requires bounded relative patterns')
        matches = sorted(Path(root).glob(pattern))
        require(matches or optional, 'Declared native workspace member is missing')
        for path in matches:
            result.add((path / filename).relative_to(root).as_posix())
            require(len(result) <= 128, 'Native workspace membership exceeds its bound')
    return result


def members(root, patterns, excluded, filename):
    result = matching(root, patterns, filename) - matching(root, excluded, filename, optional=True)
    for relative in result:
        document(root, relative)
    return sorted(result)


def rust_path_members(root, initial, workspace, excluded):
    """Include Cargo's in-workspace path dependencies without running Cargo."""
    inherited = workspace.get('dependencies', {})
    require(isinstance(inherited, dict), 'Cargo workspace dependencies must be an object')
    omitted = matching(root, excluded, 'Cargo.toml', optional=True)
    found = set(initial); pending = list(initial)
    while pending:
        manifest = pending.pop()
        value = document(root, manifest)
        sections = [value]
        targets = value.get('target', {})
        require(isinstance(targets, dict) and all(isinstance(item, dict) for item in targets.values()),
                'Cargo target dependencies must be objects')
        sections.extend(targets.values())
        for section in sections:
            for kind in ('dependencies', 'dev-dependencies', 'build-dependencies'):
                dependencies = section.get(kind, {})
                require(isinstance(dependencies, dict), 'Cargo dependencies must be an object')
                for name, spec in dependencies.items():
                    if not isinstance(spec, dict):
                        continue
                    base = root / Path(manifest).parent
                    if spec.get('workspace') is True:
                        require('path' not in spec and name in inherited, 'Cargo workspace dependency is unavailable')
                        spec = inherited[name]; base = root
                        if not isinstance(spec, dict):
                            continue
                    path = spec.get('path')
                    if path is None:
                        continue
                    require(isinstance(path, str) and path and not Path(path).is_absolute(),
                            'Cargo path dependency must be a relative path')
                    escaped = False
                    for part in Path(path).parts:
                        base = base.parent if part == '..' else base / part
                        if not base.is_relative_to(root):
                            escaped = True
                            continue
                        require(not escaped, 'Cargo path dependency cannot leave and re-enter the workspace')
                        require(not base.is_symlink(), 'Cargo path dependencies cannot traverse aliases')
                    if not escaped:
                        relative = (base / 'Cargo.toml').relative_to(root).as_posix()
                        if relative in omitted or relative in found:
                            continue
                        document(root, relative)
                        found.add(relative); pending.append(relative)
                        require(len(found) <= 128, 'Native workspace membership exceeds its bound')
    return sorted(found)


def discover(root, kind, *, workspace_key=None):
    root = Path(root).absolute()
    if kind == 'docs':
        return []
    filename = 'Cargo.toml' if kind == 'rust' else 'pyproject.toml'
    source = document(root, filename); result = []
    if kind == 'rust':
        workspace = source.get('workspace', {})
        require(isinstance(workspace, dict), 'Cargo workspace metadata must be an object')
        if workspace.get('members'):
            result = members(root, workspace['members'], workspace.get('exclude', []), filename)
        if 'package' in source:
            result.append(filename)
        if result and 'workspace' in source:
            result = rust_path_members(root, result, workspace, workspace.get('exclude', []))
    else:
        tool = source.get('tool', {})
        require(isinstance(tool, dict), 'Python tool metadata must be an object')
        if workspace_key is not None:
            catalogue = tool.get(workspace_key)
            require(isinstance(catalogue, dict) and isinstance(catalogue.get('packages'), list),
                    'Existing Python package catalogue is unavailable')
            directories = catalogue.get('package_dirs', {})
            require(isinstance(directories, dict), 'Existing Python package directories are malformed')
            result = members(root, [directories.get(name, 'packages/' + name)
                for name in catalogue['packages']], [], filename)
        else:
            uv = tool.get('uv', {}); require(isinstance(uv, dict), 'Python uv metadata must be an object')
            workspace = uv.get('workspace', {}); require(isinstance(workspace, dict), 'Python workspace must be an object')
            if workspace.get('members'):
                result = members(root, workspace['members'], workspace.get('exclude', []), filename)
            if 'project' in source and uv.get('package') is not False:
                result.append(filename)
    require(result and len(result) == len(set(result)), 'Native package membership is missing or duplicated')
    return sorted(result)


def python_public(root, manifests, workspace_key):
    """Use the existing catalogue's badge selection; do not infer publication."""
    if workspace_key is None:
        return []
    source = document(root, 'pyproject.toml')
    catalogue = source.get('tool', {}).get(workspace_key)
    require(isinstance(catalogue, dict), 'Existing Python package catalogue is unavailable')
    packages = catalogue.get('packages')
    public = catalogue.get('badge_packages', catalogue.get('badge_target_packages'))
    if public is None:
        docs_package = catalogue.get('docs_package')
        public = [name for name in packages if name != docs_package] if isinstance(packages, list) and docs_package in packages else []
    directories = catalogue.get('package_dirs', {})
    require(isinstance(packages, list) and isinstance(public, list) and isinstance(directories, dict)
            and all(isinstance(name, str) and name for name in public)
            and len(public) == len(set(public)) and set(public) <= set(packages),
            'Python public badge selection must use distinct native catalogue packages')
    selected = members(root, [directories.get(name, 'packages/' + name) for name in public], [], 'pyproject.toml') if public else []
    require(set(selected) <= set(manifests), 'Python public selection differs from discovered packages')
    return selected
