"""Select complete native package membership without an editable badge registry."""
from pathlib import Path
from .metadata import document, require


def members(root, patterns, excluded, filename):
    require(isinstance(patterns, list) and patterns and len(patterns) <= 128
            and isinstance(excluded, list), 'Native workspace membership must be a bounded array')
    result = set(); omitted = set()
    for values, destination in ((patterns, result), (excluded, omitted)):
        for pattern in values:
            require(isinstance(pattern, str) and pattern and not Path(pattern).is_absolute()
                    and '..' not in Path(pattern).parts and '**' not in pattern,
                    'Native workspace membership requires bounded relative patterns')
            matches = sorted(Path(root).glob(pattern))
            require(matches or destination is omitted, 'Declared native workspace member is missing')
            for path in matches:
                relative = (path / filename).relative_to(root).as_posix()
                document(root, relative)
                destination.add(relative)
                require(len(result) <= 128 and len(omitted) <= 128, 'Native workspace membership exceeds its bound')
    return sorted(result - omitted)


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
    packages = catalogue.get('packages'); public = catalogue.get('badge_packages', [])
    directories = catalogue.get('package_dirs', {})
    require(isinstance(packages, list) and isinstance(public, list) and isinstance(directories, dict)
            and all(isinstance(name, str) and name for name in public)
            and len(public) == len(set(public)) and set(public) <= set(packages),
            'Python public badge selection must use distinct native catalogue packages')
    selected = members(root, [directories.get(name, 'packages/' + name) for name in public], [], 'pyproject.toml') if public else []
    require(set(selected) <= set(manifests), 'Python public selection differs from discovered packages')
    return selected
