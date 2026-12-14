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

# --- tree_gen: portable path separator (upstream 6b328f5) ---
print()
print('checking tree_gen...')
top = Folder(name='Top Level', dataFiles=Collection([]), dataFolders=Collection([]))
mid = Folder(name='Mid>Folder', dataFiles=Collection([]), dataFolders=Collection([]), parentFolder=top)
root = Folder(name='Root Folder', dataFiles=Collection([]), dataFolders=Collection([]), parentFolder=mid)

p = Exporter.tree_gen(root)
assert isinstance(p, Path), f'tree_gen should return a Path, got {type(p)}'
expected_mid = Exporter.sanitize_filename('Mid>Folder')
expected_top = Exporter.sanitize_filename('Top Level')
assert p.parts == (expected_top, expected_mid), f'unexpected parts: {p.parts}'
for part in p.parts:
    assert '/' not in part and '\\' not in part, f'part contains a separator: {part!r}'
print('  parents joined with platform separator, sanitized: OK')

standalone = Folder(name='Standalone', dataFiles=Collection([]), dataFolders=Collection([]))
p2 = Exporter.tree_gen(standalone)
assert p2 == Path('.'), f'expected empty path for no parent folders, got {p2}'
print('  empty parent chain -> empty path OK')

# --- delete_old_versions: stale-version cleanup (unit) ---
print()
print('checking delete_old_versions (unit)...')

with tempfile.TemporaryDirectory() as tdir:
    base = Path(tdir)
    (base / 'file9_v1.step').write_bytes(b'v1')
    (base / 'file9_v2.step').write_bytes(b'v2')
    (base / 'file9_v3.step').write_bytes(b'v3')  # current — kept
    (base / 'file9_v1.txt').write_bytes(b'unknown ext keep')
    (base / 'other.step').write_bytes(b'not ours keep')
    (base / 'file9_v5.step').write_bytes(b'newer than latest keep')
    old_folder = base / 'file9_v1'
    os.makedirs(old_folder / 'component1')
    (old_folder / 'component1' / 'sketch9.dxf').write_bytes(b'old sketch')
    (base / 'file9_v1_all_bodies.step').write_bytes(b'stale suffixed')
    (base / 'file9_v3_all_bodies.step').write_bytes(b'kept suffixed')
    new_folder = base / 'file9_v3'
    os.makedirs(new_folder / 'component1')
    (new_folder / 'component1' / 'sketch9.dxf').write_bytes(b'kept sketch')

    ctx0 = Exporter.Ctx(
        app=App(documents=Documents()), folder=base, formats=[Exporter.Format.STEP],
        projects_folders={}, use_active_folder=False, unhide_all=Exporter.UnhideAll.YES,
        save_sketches=False, save_mesh_bodies=False, num_versions=0,
        export_non_design_files=False, delete_old_versions=True,
    )
    Exporter.prune_old_version_files(ctx0, 'file9', [3], {'step'})

    assert not (base / 'file9_v1.step').exists(), 'stale v1 file not deleted'
    assert not (base / 'file9_v2.step').exists(), 'stale v2 file not deleted'
    assert (base / 'file9_v3.step').exists(), 'current v3 file deleted!'
    assert (base / 'file9_v1.txt').exists(), 'unknown-extension file deleted!'
    assert (base / 'other.step').exists(), 'unrelated file deleted!'
    assert (base / 'file9_v5.step').exists(), 'newer-than-latest file deleted!'
    assert not (base / 'file9_v1_all_bodies.step').exists(), 'stale suffixed file not deleted'
    assert (base / 'file9_v3_all_bodies.step').exists(), 'kept suffixed file deleted!'
    assert not old_folder.exists(), 'stale version folder not deleted'
    assert new_folder.exists(), 'current version folder deleted!'
    print('  unit: stale files/folders deleted; kept/unknown-ext/unrelated/newer untouched OK')

    # space separator variant
    sep_saved = Exporter.VERSION_SEPARATOR
    try:
        Exporter.VERSION_SEPARATOR = ' '
        (base / 'file9 v1.step').write_bytes(b'space sep')
        Exporter.prune_old_version_files(ctx0, 'file9', [3], {'step'})
        assert not (base / 'file9 v1.step').exists(), 'space-separator stale file not deleted'
        print('  unit: space separator OK')
    finally:
        Exporter.VERSION_SEPARATOR = sep_saved

    # empty kept list — no-op
    (base / 'file9_v1.step').write_bytes(b'v1')
    Exporter.prune_old_version_files(ctx0, 'file9', [], {'step'})
    assert (base / 'file9_v1.step').exists(), 'kept=[] should not delete anything'
    print('  unit: empty kept list is a no-op OK')

# --- delete_old_versions: sibling-version protection (unit) ---
print()
print('checking delete_old_versions (sibling protection)...')

with tempfile.TemporaryDirectory() as tdir2:
    base2 = Path(tdir2)
    (base2 / 'file9_v1.step').write_bytes(b'v1 sibling')
    (base2 / 'file9_v2.step').write_bytes(b'v2 stale')
    (base2 / 'file9_v3.step').write_bytes(b'v3 kept')
    old_folder2 = base2 / 'file9_v1'
    os.makedirs(old_folder2)
    new_folder2 = base2 / 'file9_v3'
    os.makedirs(new_folder2)

    ctx2 = Exporter.Ctx(
        app=App(documents=Documents()), folder=base2, formats=[Exporter.Format.STEP],
        projects_folders={}, use_active_folder=False, unhide_all=Exporter.UnhideAll.YES,
        save_sketches=False, save_mesh_bodies=False, num_versions=0,
        export_non_design_files=False, delete_old_versions=True,
    )
    Exporter.prune_old_version_files(ctx2, 'file9', [3], {'step'}, protected_versions={1})

    assert (base2 / 'file9_v1.step').exists(), 'sibling v1 file deleted!'
    assert not (base2 / 'file9_v2.step').exists(), 'stale v2 file not deleted'
    assert (base2 / 'file9_v3.step').exists(), 'kept v3 file deleted!'
    assert old_folder2.exists(), 'sibling v1 folder deleted!'
    assert new_folder2.exists(), 'kept v3 folder deleted!'
    print('  unit: protected sibling version kept; stale and kept versions handled OK')

# --- sibling_version_numbers helper ---
print()
print('checking sibling_version_numbers...')
sib1 = File(name='Model-A', fileExtension='f3d', versionNumber=2, rootComponent=Component(name='c', sketches=[]))
sib2 = File(name='Model-A', fileExtension='f3d', versionNumber=1, rootComponent=Component(name='c', sketches=[]))
sib3 = File(name='other', fileExtension='f3d', versionNumber=2, rootComponent=Component(name='c', sketches=[]))
sib_folder = Folder(name='folderX', dataFiles=Collection([sib1, sib2, sib3]), dataFolders=Collection([]))
protected = Exporter.sibling_version_numbers(sib_folder, 'Model-A')
assert protected == {1, 2}, f'expected {{1, 2}}, got {protected}'
print('  helper: same-name dataFiles collected, others ignored OK')

# --- delete_old_versions: sibling dataFile protection through the pipeline ---
print()
print('checking delete_old_versions (pipeline, sibling versions)...')

with tempfile.TemporaryDirectory() as tmpdir2:
    sub2 = Path(tmpdir2) / 'folder1'
    os.makedirs(sub2)
    (sub2 / 'file1_v1.step').write_bytes(b'v1 sibling')
    (sub2 / 'file1_v3.step').write_bytes(b'kept current')

    sibling_ctx = Exporter.Ctx(
        app=App(documents=Documents()),
        folder=Path(tmpdir2),
        formats=[Exporter.Format.STEP],
        projects_folders={},
        use_active_folder=False,
        unhide_all=Exporter.UnhideAll.YES,
        save_sketches=False,
        save_mesh_bodies=False,
        num_versions=0,
        export_non_design_files=True,
        delete_old_versions=True,
    )
    file_cur = File(name='file1', fileExtension='f3d', versionNumber=3,
                    rootComponent=Component(name='component1', sketches=[]))
    file_old = File(name='file1', fileExtension='f3d', versionNumber=1,
                    rootComponent=Component(name='component1', sketches=[]))
    folder2 = Folder(name='folder1', dataFiles=Collection([file_cur, file_old]), dataFolders=Collection([]))
    file_cur.parentFolder = folder2
    file_old.parentFolder = folder2
    orig_exists2 = Exporter.output_path_exists
    # everything "already exported" -> exports skipped, cleanup is what we are testing
    Exporter.output_path_exists = Mock(return_value=True)
    try:
        sibling_counter = Exporter.visit_folder(sibling_ctx, folder2, None)
    finally:
        Exporter.output_path_exists = orig_exists2
    print('pipeline sibling-protection:', sibling_counter)
    assert (sub2 / 'file1_v1.step').exists(), 'sibling v1 file deleted by current-version cleanup!'
    assert (sub2 / 'file1_v3.step').exists(), 'current v3 file deleted!'
    print('pipeline sibling-protection OK')

# --- delete_old_versions: stale cleanup through the pipeline ---
print()
print('checking delete_old_versions (pipeline)...')
with tempfile.TemporaryDirectory() as tmpdir:
    sub = Path(tmpdir) / 'folder1'
    os.makedirs(sub)
    (sub / 'file1_v1.step').write_bytes(b'old')
    (sub / 'file1_v2.step').write_bytes(b'old')
    (sub / 'file1_v3.step').write_bytes(b'kept current')
    (sub / 'keep_me.step').write_bytes(b'keep')
    fs_old = sub / 'file1_v1'
    os.makedirs(fs_old / 'component1')
    (fs_old / 'component1' / 'sketch1.dxf').write_bytes(b'old sketch')
    fs_new = sub / 'file1_v3'
    os.makedirs(fs_new / 'component1')
    (fs_new / 'component1' / 'sketch1.dxf').write_bytes(b'kept sketch')

    del_ctx = Exporter.Ctx(
        app=App(documents=Documents()),
        folder=Path(tmpdir),
        formats=[Exporter.Format.STEP],
        projects_folders={},
        use_active_folder=False,
        unhide_all=Exporter.UnhideAll.YES,
        save_sketches=False,
        save_mesh_bodies=False,
        num_versions=0,
        export_non_design_files=True,
        delete_old_versions=True,
    )
    file5 = File(
        name='file1',
        fileExtension='f3d',
        versionNumber=3,
        rootComponent=Component(name='component1', sketches=[]),
    )
    folder5 = Folder(name='folder1', dataFiles=Collection([file5]), dataFolders=Collection([]))
    file5.parentFolder = folder5
    g_record_os_replace.reset()
    # file1_v3.step already exists on disk -> export should be skipped
    orig_exists = Exporter.output_path_exists
    Exporter.output_path_exists = Mock(return_value=True)
    try:
        del_counter = Exporter.visit_folder(del_ctx, folder5, None)
    finally:
        Exporter.output_path_exists = orig_exists
    print('pipeline delete_old_versions:', del_counter)
    assert del_counter.skipped == 1 and del_counter.saved == 0, f'unexpected counter: {del_counter}'
    assert (sub / 'file1_v3.step').exists(), 'current v3 file deleted!'
    assert not (sub / 'file1_v1.step').exists(), 'stale v1 file kept'
    assert not (sub / 'file1_v2.step').exists(), 'stale v2 file kept'
    assert not fs_old.exists(), 'stale sketch folder kept'
    assert fs_new.exists(), 'current sketch folder deleted!'
    assert (sub / 'keep_me.step').exists(), 'unrelated file deleted!'
    print('pipeline delete_old_versions OK')

# --- find_orphans: backup artifacts without a cloud counterpart (unit) ---
print()
print('checking find_orphans (unit)...')

# size formatting used by the orphan report
assert Exporter.fmt_size(0) == '0 B', Exporter.fmt_size(0)
assert Exporter.fmt_size(1023) == '1023 B'
assert Exporter.fmt_size(1024) == '1.0 KB'
assert Exporter.fmt_size(1536) == '1.5 KB'
assert Exporter.fmt_size(1048576) == '1.0 MB'
assert Exporter.fmt_size(1024 ** 3) == '1.0 GB'
print('  fmt_size OK')

with tempfile.TemporaryDirectory() as tmpdir3:
    base3 = Path(tmpdir3)
    visited3 = Path(tmpdir3) / 'folder1'
    os.makedirs(visited3)
    unvisited3 = Path(tmpdir3) / 'folder2'
    os.makedirs(unvisited3)
    (visited3 / 'file1_v3.step').write_bytes(b'current')
    (visited3 / 'file1_v1.step').write_bytes(b'stale version')
    (visited3 / 'file1_v3_all_bodies.step').write_bytes(b'suffixed current')
    (visited3 / 'file1_v1_all_bodies.step').write_bytes(b'suffixed stale')
    (visited3 / 'gone_v2.f3d').write_bytes(b'deleted model')
    (visited3 / 'gone_v2.step').write_bytes(b'deleted model')
    (visited3 / 'keep_me.step').write_bytes(b'no version pattern')
    (visited3 / 'notes.txt').write_bytes(b'not an export ext')
    vdir = visited3 / 'file1_v3'
    os.makedirs(vdir / 'component1')
    (vdir / 'component1' / 'sketch1.dxf').write_bytes(b'expected sketch')
    vdir2 = visited3 / 'gone_v2'
    os.makedirs(vdir2)
    (vdir2 / 'sketch2.dxf').write_bytes(b'leftover sketch')
    (unvisited3 / 'fileX_v1.step').write_bytes(b'folder not visited this run')
    (base3 / '2026_12_14_09_48.txt').write_bytes(b'log')
    (base3 / 'export_cache.pkl').write_bytes(b'cache')

    expected3 = {
        str(visited3 / 'file1_v3.step'),
        str(visited3 / 'file1_v3_all_bodies.step'),
        str(vdir / 'component1' / 'sketch1.dxf'),
    }
    files3, dirs3 = Exporter.find_orphans(base3, {str(visited3)}, expected3, Exporter.ORPHAN_FILE_EXTS)
    files3_names = {os.path.basename(f) for f in files3}
    dirs3_names = {os.path.basename(d) for d in dirs3}
    assert files3_names == {'file1_v1.step', 'file1_v1_all_bodies.step', 'gone_v2.f3d', 'gone_v2.step'}, \
        f'unexpected orphan files: {files3_names}'
    assert dirs3_names == {'gone_v2'}, f'unexpected orphan dirs: {dirs3_names}'
    print('  unit: stale versions + deleted model + leftover version folder found; '
          'expected/unvisited/unrelated kept OK')

    # space separator variant
    sep_saved3 = Exporter.VERSION_SEPARATOR
    try:
        Exporter.VERSION_SEPARATOR = ' '
        (visited3 / 'file5 v1.step').write_bytes(b'space sep orphan')
        files3b, _ = Exporter.find_orphans(base3, {str(visited3)}, expected3, Exporter.ORPHAN_FILE_EXTS)
        assert 'file5 v1.step' in {os.path.basename(f) for f in files3b}, 'space-separator orphan not found'
        print('  unit: space separator OK')
    finally:
        Exporter.VERSION_SEPARATOR = sep_saved3

# --- find_orphans through the pipeline: cloud-deleted model detection ---
print()
print('checking find_orphans (pipeline)...')

with tempfile.TemporaryDirectory() as tmpdir4:
    sub4 = Path(tmpdir4) / 'folder1'
    os.makedirs(sub4)
    (sub4 / 'file1_v3.step').write_bytes(b'kept current')
    (sub4 / 'deleted_model_v1.step').write_bytes(b'leftover of a cloud-deleted model')

    orphan_ctx = Exporter.Ctx(
        app=App(documents=Documents()),
        folder=Path(tmpdir4),
        formats=[Exporter.Format.STEP],
        projects_folders={},
        use_active_folder=False,
        unhide_all=Exporter.UnhideAll.YES,
        save_sketches=False,
        save_mesh_bodies=False,
        num_versions=0,
        export_non_design_files=True,
    )
    file_pipe = File(name='file1', fileExtension='f3d', versionNumber=3,
                     rootComponent=Component(name='component1', sketches=[]))
    folder_pipe = Folder(name='folder1', dataFiles=Collection([file_pipe]), dataFolders=Collection([]))
    file_pipe.parentFolder = folder_pipe
    orig_exists4 = Exporter.output_path_exists
    # everything "already exported" -> exports skipped, but paths are registered as expected
    Exporter.output_path_exists = Mock(return_value=True)
    try:
        Exporter.visit_folder(orphan_ctx, folder_pipe, None)
    finally:
        Exporter.output_path_exists = orig_exists4
    Exporter.check_orphans(orphan_ctx)
    names4 = {os.path.basename(f) for f in Exporter.orphan_files}
    assert 'deleted_model_v1.step' in names4, f'cloud-deleted model leftover not found: {names4}'
    assert 'file1_v3.step' not in names4, 'current model file reported as orphan!'
    print('  pipeline find_orphans OK:', sorted(names4))

    # --- EXPORT_ORPHAN_REPORT.txt: full paths, sizes, grouping; never truncated ---
    report4 = Path(tmpdir4) / Exporter.orphan_report_name
    assert report4.exists(), 'orphan report not written'
    text4 = report4.read_text(encoding='utf-8')
    assert str(sub4 / 'deleted_model_v1.step') in text4, 'orphan full path missing from report'
    assert str(sub4) in text4, 'group folder missing from report'
    assert f'|   {Exporter.fmt_size(33)}' in text4, 'size column missing from report'
    assert str(sub4 / 'file1_v3.step') not in text4, 'expected file listed in the report!'
    print('  pipeline orphan report OK')

    # the report is deleted when a run finds no orphans
    orig_find4 = Exporter.find_orphans
    try:
        Exporter.find_orphans = lambda *a, **kw: ([], [])
        Exporter.check_orphans(orphan_ctx)
    finally:
        Exporter.find_orphans = orig_find4
    assert not report4.exists(), 'orphan report not deleted when no orphans found'
    print('  pipeline orphan report deletion OK')

    # Track Orphans off: the check is skipped and a stale report is removed
    Exporter.check_orphans(orphan_ctx)
    assert report4.exists(), 'orphan report not rewritten'
    Exporter.check_orphans(orphan_ctx._replace(track_orphans=False))
    assert not Exporter.orphan_files and not Exporter.orphan_dirs, 'tracking off still collected orphans'
    assert not report4.exists(), 'stale report not removed when tracking is off'
    print('  pipeline track_orphans off OK')

print()
print('all checks passed (pipeline counter:', counter, ')')
