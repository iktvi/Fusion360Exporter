import sys
from pathlib import Path
sys.path.append(Path(__file__).parent)

from unittest.mock import Mock, MagicMock

sys.modules['adsk'] = Mock()
sys.modules['adsk.core'] = Mock()
sys.modules['adsk.drawing'] = Mock()
sys.modules['adsk.fusion'] = Mock()

from typing import List, Any
from dataclasses import dataclass
import os

import Exporter

Exporter.log = lambda *args: print(' '.join(str(a) for a in args).encode('ascii', errors='backslashreplace').decode('ascii'))
Exporter.init_directory = Mock()
Exporter.init_logging = Mock()
Exporter.output_path_exists = Mock(return_value=False)
Exporter.unhide_all_in_document = Mock()
# the STL writer performs a real file write; nop it out in the pipeline test
# (the binary format is verified separately below with a real temp path)
_real_stl_writer = Exporter._write_mesh_body_as_stl
Exporter._write_mesh_body_as_stl = Mock()

class RecordSetMtimes:
    def __init__(self):
        self.saves = []

    def set_mtime(self, path, mtime):
        self.saves.append(path)

    def reset(self):
        self.saves.clear()

g_record_set_mtimes = RecordSetMtimes()
Exporter.set_mtime = g_record_set_mtimes.set_mtime

class RecordOsReplace:
    def __init__(self):
        self.renames = []

    def replace(self, src, dst):
        self.renames.append((src, dst))

    def reset(self):
        self.renames.clear()

g_record_os_replace = RecordOsReplace()
os.replace = g_record_os_replace.replace

@property
def LazyDocument_rootComponent(self):
    return self._document._file.rootComponent

Exporter.LazyDocument.rootComponent = LazyDocument_rootComponent
# LazyDocument.design returns a mock because it calls adsk. ... .cast
# this is convenient b/c .exportManager gets mocked too

Path.mkdir = Mock()

@dataclass
class Documents:
    def open(self, file):
        return Document(_file=file)

@dataclass
class App:
    documents: Documents

@dataclass
class Sketch:
    name: str

    def saveAsDXF(self, path):
        pass

@dataclass
class Point3D:
    x: float
    y: float
    z: float

@dataclass
class Mesh:
    nodeCoordinates: List[Point3D]
    triangleNodeIndices: List[int]

@dataclass
class MeshBody:
    name: str
    mesh: Mesh
    isLightBulbOn: bool = True

@dataclass
class Body:
    name: str
    isLightBulbOn: bool = True

@dataclass
class Component:
    name: str
    sketches: List[Sketch]
    components: List['Component'] = ()
    meshBodies: List[MeshBody] = ()
    bRepBodies: List[Body] = ()
    isBodiesFolderLightBulbOn: bool = True

    # I'm not confident about how occurrences actually works, I thought it was
    # the sub-components but not entirely sure
    @property
    def occurrences(self):
        return [Occurrence(component=c) for c in self.components]

@dataclass
class Occurrence:
    component: Component
    isLightBulbOn: bool = True

    @property
    def name(self):
        return self.component.name

@dataclass
class File:
    name: str
    versionNumber: int
    fileExtension: str
    rootComponent: Component
    parentFolder: 'Folder' = None

    def with_version(self, version: int):
        return File(
            name=self.name,
            fileExtension=self.fileExtension,
            rootComponent=self.rootComponent,
            versionNumber=version,
        )

    def close(self, arg):
        pass

    @property
    def versions(self):
        return [self.with_version(i) for i in range(self.versionNumber, 0, -1)]

    @property
    def dateModified(self):
        None

@dataclass
class Document:
    _file: File

    def close(self, save_changes):
        pass

    def activate(self):
        pass

    @property
    def name(self):
        return self._file.name

@dataclass
class Folder:
    name: str
    dataFiles: Any
    dataFolders: Any
    parentFolder: 'Folder' = None

class Collection:
    def __init__(self, items):
        self._items = list(items)

    @property
    def count(self):
        return len(self._items)

    def item(self, index):
        return self._items[index]

    def __iter__(self):
        return iter(self._items)

ctx = Exporter.Ctx(
    app=App(
        documents=Documents(),
    ),
    folder=Path('/tmp'),
    formats=[Exporter.Format.F3D, Exporter.Format.STEP],
    projects_folders={},
    use_active_folder=False,
    unhide_all=Exporter.UnhideAll.YES,
    save_sketches=True,
    save_mesh_bodies=True,
    num_versions=-1,
    export_non_design_files=True,
)
file1 = File(
    name='file1',
    fileExtension='f3d',
    versionNumber=3,
    rootComponent=Component(
        name='component1',
        sketches=[
            Sketch(
                name='sketch1',
            ),
        ],
        components=[
            Component(
                name='component1a',
                sketches=[],
            ),
        ],
        meshBodies=[
            MeshBody(
                name='mesh1',
                mesh=Mesh(
                    nodeCoordinates=[Point3D(0, 0, 0), Point3D(10, 0, 0), Point3D(0, 10, 0)],
                    triangleNodeIndices=[0, 1, 2],
                ),
            ),
        ],
    ),
)
folder = Folder(
    name='folder1',
    dataFiles=Collection([
        file1,
    ]),
    dataFolders=Collection([]),
)
file1.parentFolder = folder

def run(ctx, folder):
    g_record_set_mtimes.reset()
    g_record_os_replace.reset()
    counter = Exporter.visit_folder(ctx, folder, None)
    saves = g_record_set_mtimes.saves
    renames = g_record_os_replace.renames
    return counter, saves, renames

counter, saves, renames = run(ctx, folder)
print('counter', counter)
for file in saves:
    print('saved', file)
for src, dst in renames:
    print('renamed', src, '->', dst)

# --- BOTH mode checks ---
print()
print('checking unhide no/yes/both export logic...')
from dataclasses import replace

def both_ctx_factory():
    return Exporter.Ctx(
        app=App(documents=Documents()),
        folder=Path('/tmp'),
        formats=[Exporter.Format.STEP],
        projects_folders={},
        use_active_folder=False,
        unhide_all=Exporter.UnhideAll.BOTH,
        save_sketches=False,
        save_mesh_bodies=False,
        num_versions=0,
        export_non_design_files=True,
    )

def both_run(hidden_body_on):
    both_ctx = both_ctx_factory()
    body = MeshBody(name='mesh1', mesh=Mesh(nodeCoordinates=[], triangleNodeIndices=[]), isLightBulbOn=hidden_body_on)
    fc = File(
        name='file3',
        fileExtension='f3d',
        versionNumber=3,
        rootComponent=Component(name='component1', sketches=[], meshBodies=[body]),
    )
    folder3 = Folder(name='folder3', dataFiles=Collection([fc]), dataFolders=Collection([]))
    fc.parentFolder = folder3
    g_record_os_replace.reset()
    counter = Exporter.visit_folder(both_ctx, folder3, None)
    return counter, g_record_os_replace.renames

# hidden body -> as-is + suffixed export
counter, renames = both_run(hidden_body_on=False)
print('hidden body case:', counter)
assert counter.saved == 2, f'expected 2 saves (as-is + all_bodies), got {counter.saved}'
suffixed = [r for r in renames if 'all_bodies' in str(r[1])]
assert len(suffixed) == 1, f'expected one _all_bodies rename, got {suffixed}'
assert str(suffixed[0][1]).endswith('file3_v3_all_bodies.step'), f'unexpected suffixed name: {suffixed[0][1]}'
print('  hidden body: 2 saves, one _all_bodies rename OK')

# visible body -> as-is only
counter, renames = both_run(hidden_body_on=True)
print('visible body case:', counter)
suffixed = [r for r in renames if 'all_bodies' in str(r[1])]
assert counter.saved == 1, f'expected 1 save when nothing is hidden, got {counter.saved}'
assert suffixed == [], f'expected no _all_bodies rename, got {suffixed}'
print('  visible body: 1 save, no suffixed rename OK')

# --- subfolder-per-model check ---
print()
print('checking subfolder_per_model...')
sf_ctx = Exporter.Ctx(
    app=App(documents=Documents()),
    folder=Path('/tmp'),
    formats=[Exporter.Format.STEP],
    projects_folders={},
    use_active_folder=False,
    unhide_all=Exporter.UnhideAll.YES,
    save_sketches=False,
    save_mesh_bodies=False,
    num_versions=0,
    export_non_design_files=True,
    subfolder_per_model=True,
)
fc2 = File(
    name='file4',
    fileExtension='f3d',
    versionNumber=3,
    rootComponent=Component(name='component1', sketches=[]),
)
folder4 = Folder(name='folder4', dataFiles=Collection([fc2]), dataFolders=Collection([]))
fc2.parentFolder = folder4
g_record_os_replace.reset()
counter = Exporter.visit_folder(sf_ctx, folder4, None)
print('subfolder per model:', counter)
assert counter.saved == 1, f'expected 1 save, got {counter.saved}'
renames4 = [str(r[1]).replace('\\', '/') for r in g_record_os_replace.renames]
print('  renames:', renames4)
assert renames4, 'expected rename paths'
for path in renames4:
    # every path must include the model subfolder <folder4>/<file4>/
    assert '/file4/' in path, f'path must include the model subfolder: {path}'
    assert path.endswith('file4_v3.step'), f'unexpected path: {path}'
print('  subfolder-per-model OK')


# --- binary STL format check (real file, real temp dir) ---
print()
print('checking _write_mesh_body_as_stl binary format...')
import tempfile
import struct

with tempfile.TemporaryDirectory() as tmpdir:
    stl_path = Path(tmpdir) / 'check.stl'
    test_mesh = Mesh(
        nodeCoordinates=[Point3D(1, 2, 3), Point3D(4, 5, 6), Point3D(7, 8, 9)],
        triangleNodeIndices=[0, 1, 2, 0, 2, 1, 1, 2, 0],
    )
    real_mesh_body = MeshBody(name='check', mesh=test_mesh)
    _real_stl_writer(real_mesh_body, stl_path)

    data = stl_path.read_bytes()
    header, count_bytes = data[:80], data[80:84]
    tri_count = struct.unpack('<I', count_bytes)[0]
    size = len(data)
    expected_size = 80 + 4 + tri_count * 50

    assert header == b'\x00' * 80, 'header must be 80 zero bytes'
    assert tri_count == 3, f'triangle count should be 3, got {tri_count}'
    assert size == expected_size, f'STL size should be {expected_size}, got {size}'
    # vertex 1 of triangle 0 in cm (0 -> 10mm later? No: writer converts cm->mm, input is already used as mm-scaled)
    # input coordinates (1,2,3)->(10,20,30) mm
    normal = struct.unpack('<3f', data[84:96])
    v1 = struct.unpack('<3f', data[96:108])
    v2 = struct.unpack('<3f', data[108:120])
    v3 = struct.unpack('<3f', data[120:132])
    assert v1 == (10.0, 20.0, 30.0), f'v1 should be (10,20,30)mm, got {v1}'
    assert v2 == (40.0, 50.0, 60.0), f'v2 should be (40,50,60)mm, got {v2}'
    assert v3 == (70.0, 80.0, 90.0), f'v3 should be (70,80,90)mm, got {v3}'
    # attribute byte count at the end of first triangle must be 2 bytes
    attr = struct.unpack('<H', data[132:134])[0]
    assert attr == 0, f'attribute byte count should be 0, got {attr}'
    print('  header OK, triangle count OK, size OK, vertices OK')

print()
print('all checks passed (pipeline counter:', counter, ')')
