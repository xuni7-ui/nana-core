"""Approved local project input, independent of planning and execution."""

import hashlib
import os
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import Field

from ...contracts import CoreError, DTO


_RELOCATED_DOCUMENTS = {
    'README.md': 'examples/project-materials/core-overview-baseline.md',
    'docs/bridge_node_rebuild.md': 'examples/project-materials/bridge-node.md',
    'docs/nana_h2_perception_ingress_v1_frontend_contract.md': 'examples/project-materials/perception-ingress.md',
    'docs/nana_h2_live_real_screen_v1_frontend_contract.md': 'examples/project-materials/controlled-display.md',
    'docs/nana_provider_capability_routing_v1_frontend_contract.md': 'examples/project-materials/provider-routing.md',
    'docs/nana_persistent_person_self_v1_quickstart.md': 'examples/project-materials/subject-quickstart.md',
}


class ProjectMaterial(DTO):
    material_id: str = Field(pattern=r'^[a-z][a-z0-9_-]{0,47}$')
    relative_path: str = Field(min_length=1, max_length=240)
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    privacy_class: str = 'PROJECT'
    task_type: Literal['PYTHON_API','MARKDOWN_OUTLINE'] = 'PYTHON_API'


def read_material_bytes(root, relative_path, *, task_type="PYTHON_API"):
    """Read one explicit task-typed .py/.md file before computing manifest digest."""
    rel = PurePosixPath(relative_path)
    if rel.is_absolute() or '..' in rel.parts or not rel.parts or rel.suffix != {'PYTHON_API':'.py','MARKDOWN_OUTLINE':'.md'}.get(task_type):
        raise CoreError('PROJECT_MANIFEST_DENIED')
    root = Path(root).absolute()
    if root != root.resolve():raise CoreError('PROJECT_ROOT_SYMLINK')
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in rel.parts[:-1]:
            new = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = new
        filefd = os.open(rel.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        import stat
        with os.fdopen(filefd, 'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):raise CoreError('PROJECT_REGULAR_FILE_REQUIRED')
            raw = stream.read(6145)
    except OSError:
        raise CoreError('PROJECT_SOURCE_UNAVAILABLE') from None
    finally:
        os.close(fd)
    if not raw or len(raw)>6144:raise CoreError('PROJECT_SOURCE_BOUND')
    return raw


def read_material(root, material):
    if material.privacy_class != 'PROJECT':raise CoreError('PROJECT_MANIFEST_DENIED')
    relocated = _RELOCATED_DOCUMENTS.get(material.relative_path) if material.task_type == 'MARKDOWN_OUTLINE' else None
    try:
        raw = read_material_bytes(root, material.relative_path, task_type=material.task_type)
    except CoreError as exc:
        if not relocated or exc.code != 'PROJECT_SOURCE_UNAVAILABLE':
            raise
        raw = read_material_bytes(root, relocated, task_type=material.task_type)
    else:
        if relocated and hashlib.sha256(raw).hexdigest() != material.sha256:
            try:
                raw = read_material_bytes(root, relocated, task_type=material.task_type)
            except CoreError as exc:
                if exc.code != 'PROJECT_SOURCE_UNAVAILABLE':
                    raise
    if hashlib.sha256(raw).hexdigest() != material.sha256:raise CoreError('PROJECT_SOURCE_CHANGED')
    return {'filename': material.relative_path, 'sha256': material.sha256, 'source': raw.decode('utf-8')}


def material_for(repo, relative_path):
    # Caller supplies one explicit approved repository file; never auto-discover.
    task_type='MARKDOWN_OUTLINE' if Path(relative_path).suffix=='.md' else 'PYTHON_API'
    raw=read_material_bytes(repo,relative_path,task_type=task_type)
    material=ProjectMaterial(task_type=task_type,material_id='m'+hashlib.sha256(relative_path.encode()+raw).hexdigest()[:20],relative_path=relative_path,sha256=hashlib.sha256(raw).hexdigest())
    read_material(repo,material)
    return material
