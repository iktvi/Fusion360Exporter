import adsk.core
import adsk.drawing
import adsk.fusion
import traceback
from pathlib import Path
from datetime import datetime, timedelta
from typing import NamedTuple, List, Set, Dict
from enum import Enum, StrEnum
from dataclasses import dataclass
import hashlib
import re
from collections import defaultdict
import itertools
import json
import os
from contextlib import contextmanager
from functools import partial
import zipfile
import base64
import signal
import sys
import time
from threading import Lock
import gc
import pickle
import struct
import math
import shutil

# ==================== НАСТРОЙКИ ====================
overwrite_existing = False
cache_enabled = True
cache_auto_detect = True
cache_file_name = 'export_cache.pkl'
force_cache_rebuild = False
max_retries = 2
retry_delay = 0.5
log_retention_days = 7
log_file_glob = '20??_??_??_??_??.txt'
show_progress = True
progress_interval = 50
gc_interval = 100
max_open_documents = 10
update_f3d_thumbnail = True
log_saved_paths = False
log_folder_visits = True

# ==================== ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ ====================
total_files_in_fusion = 0
processed_files = 0
skipped_files = []
skipped_folders = []
file_errors = []
folder_errors = []
count_folder_errors = []
exported_files = []
expected_paths = set()
visited_dirs = set()
orphan_files = []
orphan_dirs = []
update_existing_file_times = False
VERSION_SEPARATOR = '_'
log_file = None
log_fh = None
log_lock = Lock()
file_counter = 0
open_documents = []
doc_lock = Lock()
handlers = []
project_folders_d = {}
last_settings_path = Path(__file__).parent / 'last_settings.json'

# ==================== GRACEFUL EXIT ====================
class GracefulExiter:
    def __init__(self):
        self.should_exit = False
        signal.signal(signal.SIGINT, self.exit_gracefully)
        signal.signal(signal.SIGTERM, self.exit_gracefully)
    def exit_gracefully(self, signum, frame):
        log(f'⚠️ Сигнал {signum}, выхожу...')
        self.should_exit = True
    def check(self):
        if self.should_exit:
            log('🛑 Запрошен выход...')
            return True
        return False
exiter = GracefulExiter()

# ==================== ЛОГИРОВАНИЕ ====================
def log(*args):
    message = ' '.join(str(a) for a in args)
    with log_lock:
        stream = log_fh if log_fh is not None else sys.stdout
        if stream is sys.stdout:
            safe_message = message.encode('ascii', errors='backslashreplace').decode('ascii')
            stream.write(safe_message + '\n')
        else:
            stream.write(message + '\n')
        if hasattr(stream, 'flush'):
            stream.flush()

def init_logging(directory):
    global log_file, log_fh
    directory.mkdir(exist_ok=True, parents=True)
    try:
        cutoff_date = datetime.now() - timedelta(days=log_retention_days)
        for old_log in directory.glob(log_file_glob):
            if datetime.fromtimestamp(old_log.stat().st_mtime) < cutoff_date:
                old_log.unlink()
    except Exception as e:
        log(f'⚠️ Очистка старых логов пропущена: {e}')
    log_file = directory / '{:%Y_%m_%d_%H_%M}.txt'.format(datetime.now())
    log_fh = open(log_file, 'a', encoding="utf-8")
    log('=' * 80)
    log(f'🚀 Лог начат в {datetime.now()}')
    log('=' * 80)

def log_json(level, message, **kwargs):
    entry = {'timestamp': datetime.now().isoformat(), 'level': level, 'message': message, **kwargs}
    log(json.dumps(entry))

def log_run_config(ctx):
    config = ctx.to_dict()
    project_count = len(config['projects_folders'])
    selected_folders = sum(len(v) for v in config['projects_folders'].values())
    log_json(
        'INFO',
        'Экспорт начат',
        folder=config['folder'],
        formats=config['formats'],
        use_active_folder=config['use_active_folder'],
        unhide_all=config['unhide_all'],
        save_sketches=config['save_sketches'],
        save_mesh_bodies=config['save_mesh_bodies'],
        subfolder_per_model=config['subfolder_per_model'],
        num_versions=config['num_versions'],
        export_non_design_files=config['export_non_design_files'],
        projects=project_count,
        selected_folders=selected_folders,
    )

# ==================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ====================
class Format(Enum):
    F3D = 'f3d'; STEP = 'step'; STL = 'stl'; IGES = 'igs'; SAT = 'sat'; SMT = 'smt'; TMF = '3mf'; PDF = 'pdf'
FormatFromName = {x.value: x for x in Format}
DEFAULT_SELECTED_FORMATS = {Format.F3D.value, Format.STEP.value}

class UnhideAll(StrEnum):
    NO = 'no'     # export only what is visible, don't unhide anything
    YES = 'yes'   # unhide all bodies in the single export
    BOTH = 'both' # export twice: once as-is and once (suffixed) with all bodies unhidden

UnhideAllFromName = {x.value: x for x in UnhideAll}

# appended to the version number of the additional export made in UnhideAll.BOTH mode,
# ie `model_v3_all_bodies.stp` alongside the as-is `model_v3.stp`
UNHIDDEN_EXPORT_SUFFIX = '_all_bodies'

# extensions the orphan check recognises as script-made artifacts (the same set
# prune_old_version_files deletes from); non-design file extensions seen during
# the run are added on top (see visit_file)
ORPHAN_FILE_EXTS = {x.value for x in Format} | {'dxf'}
orphan_file_exts = set(ORPHAN_FILE_EXTS)

# (mode, label shown in the UI dropdown)
UNHIDE_ALL_CHOICES = [
    (UnhideAll.NO, '[Нет] Не снимать скрытие'),
    (UnhideAll.YES, '[Да] Экспортировать со всеми снятыми скрытиями'),
    (UnhideAll.BOTH, '[Оба] Плюс отдельный экспорт со всеми снятыми скрытиями (если есть скрытые)'),
]
UNHIDE_ALL_LABEL_TO_VALUE = {label: mode.value for mode, label in UNHIDE_ALL_CHOICES}

class Ctx(NamedTuple):
    app: adsk.core.Application; folder: Path; formats: List[Format]; projects_folders: Dict[str, List[str]]
    use_active_folder: bool; unhide_all: UnhideAll; save_sketches: bool; num_versions: int; export_non_design_files: bool
    save_mesh_bodies: bool = False
    subfolder_per_model: bool = False  # keep defaulted so settings saved before this option still load
    delete_old_versions: bool = False  # keep defaulted so settings saved before this option still load
    def extend(self, other): return self._replace(folder=self.folder / other)
    def to_dict(self):
        d = self._asdict(); d.pop('app'); d['folder'] = str(d['folder']); d['formats'] = [x.value for x in d['formats']]
        d['projects_folders'] = {k: list(v) for k, v in d['projects_folders'].items()}; d['unhide_all'] = d['unhide_all'].value
        return d
    def dumps(self): return json.dumps(self.to_dict(), indent=2)

@dataclass
class Counter:
    saved: int = 0; skipped: int = 0; errored: int = 0
    def __add__(self, other):
        return Counter(self.saved + other.saved, self.skipped + other.skipped, self.errored + other.errored)
    def __iadd__(self, other):
        self.saved += other.saved; self.skipped += other.skipped; self.errored += other.errored; return self

def sanitize_filename(name):
    clean = re.sub(r'[:\\/*?<>|"]', ' ', name)
    if clean == name:
        return name
    digest = hashlib.sha256(name.encode('utf-8')).hexdigest()[:8]
    return f'{clean}_{digest}'
def timestamp(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if hasattr(value, 'timestamp'):
        return value.timestamp()
    try:
        return float(value)
    except Exception:
        return None
def set_mtime(path, time):
    ts = timestamp(time)
    if ts is not None:
        os.utime(path, (ts, ts))

@contextmanager
def atomic_write(dst):
    # keep the real extension last: Fusion's exporters append their own extension
    # when the path doesn't already end in one (foo.step.tmp -> foo.step.tmp.stp)
    tmp = dst.with_name(f'{dst.stem}.tmp{dst.suffix}')
    try:
        yield tmp
        tmp.replace(dst)
    finally:
        tmp.unlink(missing_ok=True)

def init_directory(name): Path(name).mkdir(exist_ok=True, parents=True); return Path(name)

def load_last_settings():
    if not last_settings_path.exists(): return {}
    with open(last_settings_path, encoding='utf-8') as f: return json.load(f)
def save_last_settings(d):
    with open(last_settings_path, 'w', encoding='utf-8') as f: json.dump(d, f, indent=2)

def get_cache_path(ctx): return ctx.folder / cache_file_name

def load_cache(ctx):
    if not cache_enabled or force_cache_rebuild: return None
    cache_path = get_cache_path(ctx)
    if not cache_path.exists(): return None
    try:
        with open(cache_path, 'rb') as f:
            cache = pickle.load(f)
            if isinstance(cache, dict) and cache.get('version') == 1:
                files_set = cache.get('files')
                if isinstance(files_set, set):
                    log(f'📦 Кэш загружен: {len(files_set)} файлов')
                    return files_set
    except Exception as e:
        log(f'⚠️ Кэш не загрузился, пересобираю: {e}')
    return None

def save_cache(ctx, cache_data):
    if not cache_enabled: return
    try:
        cache = {'version': 1, 'timestamp': datetime.now().isoformat(), 'files': cache_data}
        with open(get_cache_path(ctx), 'wb') as f: pickle.dump(cache, f)
        log(f'💾 Кэш сохранён: {len(cache_data)} файлов')
    except Exception as e:
        log(f'⚠️ Кэш не сохранился: {e}')

def count_folder_files(folder, recurse=True):
    global count_folder_errors
    count = folder.dataFiles.count
    if not recurse:
        return count
    for i in range(folder.dataFolders.count):
        try:
            count += count_folder_files(folder.dataFolders.item(i), recurse=True)
        except Exception as e:
            name = "unknown"
            try: name = folder.dataFolders.item(i).name
            except Exception: pass
            count_folder_errors.append(f'⚠️ Нет доступа к «{name}» в «{folder.name}»')
            log(count_folder_errors[-1])
    return count

def count_total_files(ctx):
    global count_folder_errors
    count_folder_errors = []
    total = 0
    try:
        if ctx.use_active_folder:
            total = count_folder_files(ctx.app.data.activeFolder, recurse=True)
        else:
            for pid, fids in ctx.projects_folders.items():
                proj = ctx.app.data.dataProjects.itemById(pid)
                if fids == []:
                    total += count_folder_files(proj.rootFolder, recurse=True)
                else:
                    for fid in fids:
                        if fid == proj.rootFolder.id:
                            total += count_folder_files(proj.rootFolder, recurse=False)
                            break
                        for f in proj.rootFolder.dataFolders:
                            if f.id == fid:
                                total += count_folder_files(f, recurse=True); break
    except Exception as e: log(f'⚠️ Ошибка подсчёта: {e}')
    return total

def get_file_path(file):
    folders = []
    df = file
    while True:
        if not df.parentFolder: break
        folders.append(df.parentFolder.name)
        df = df.parentFolder
    folders.reverse()
    return '/'.join(folders)

def get_folder_path(folder):
    folders = []
    f = folder
    while True:
        if not f.parentFolder: break
        folders.append(f.parentFolder.name)
        f = f.parentFolder
    folders.reverse()
    return '/'.join(folders) + '/' + folder.name if folders else folder.name

def output_path_exists(path, file):
    if overwrite_existing:
        if path.exists(): log(f'    {path} будет перезаписан')
        return False
    if path.exists():
        source_mtime = timestamp(file.dateModified)
        if source_mtime is None:
            return True
        local_mtime = path.stat().st_mtime
        if local_mtime + 1 >= source_mtime:
            if update_existing_file_times: set_mtime(path, file.dateModified)
            return True
        log(f'    {path} устарел, будет обновлён')
        return False
    for ext in ['.zip', '.rar', '.gz', '.tar.gz', '.tar.bz2', '.tar.xz']:
        archive_path = path.with_name(path.name + ext)
        if archive_path.exists():
            source_mtime = timestamp(file.dateModified)
            if source_mtime is None or archive_path.stat().st_mtime + 1 >= source_mtime:
                return True
    return False

def output_path_exists_with_cache(ctx, path, file, cache):
    path_str = str(path)
    # every output path this run produces or verifies is a known artifact;
    # anything pattern-matching on disk that is NOT here is an orphan candidate
    expected_paths.add(path_str)
    # The cache is only a hint. Always verify the filesystem timestamp so a
    # deleted or stale export cannot be silently skipped.
    result = output_path_exists(path, file)
    if result and cache is not None: cache.add(path_str)
    elif cache is not None: cache.discard(path_str)
    return result

def export_filename(ctx, file, format=None, suffix=''):
    ext = file.fileExtension if format is None else format.value
    return ctx.folder / f'{sanitize_filename(file.name)}{VERSION_SEPARATOR}v{file.versionNumber}{suffix}.{ext}'

def design_from_document(document): return adsk.fusion.FusionDocument.cast(document).design

def show(item, attr='isLightBulbOn'):
    # Some items can't be changed (eg in externally referenced components),
    # so log and keep going instead of letting one failure stop the document's exports
    try:
        # only write when hidden: each write is a change to the design that Fusion has to process, and most
        # things are already visible
        if not getattr(item, attr):
            setattr(item, attr, True)
    except Exception as e:
        log(f'⚠️ Не удалось задать {attr} для `{getattr(item, "name", item)}`: {e}')

def unhide_all_in_document(document): unhide_all_in_component(design_from_document(document).rootComponent)
def is_hidden(item, attr='isLightBulbOn') -> bool:
    try:
        return not getattr(item, attr)
    except Exception:
        # if the state can't be read (eg externally referenced components), assume hidden so
        # we still produce the unhidden variant rather than silently dropping hidden bodies
        log(f'Не удалось прочитать {attr} для `{getattr(item, "name", item)}`, считаю скрытым\n{traceback.format_exc()}')
        return True

def has_hidden_bodies(component) -> bool:
    bodies = list(component.bRepBodies) + list(component.meshBodies)
    if bodies and is_hidden(component, 'isBodiesFolderLightBulbOn'):
        return True
    if any(is_hidden(body) for body in bodies):
        return True
    for occurrence in component.occurrences:
        if is_hidden(occurrence) or has_hidden_bodies(occurrence.component):
            return True
    return False

def unhide_all_in_component(component):
    show(component, 'isBodiesFolderLightBulbOn'); show(component, 'isSketchFolderLightBulbOn')
    for brep in component.bRepBodies: show(brep)
    for body in component.meshBodies: show(body)
    for occurrence in component.occurrences:
        show(occurrence); unhide_all_in_component(occurrence.component)

def manage_documents():
    global open_documents
    if max_open_documents == 0: return
    with doc_lock:
        while len(open_documents) > max_open_documents:
            try:
                doc = open_documents.pop(0)
                if doc and doc.isValid: doc.close(False)
            except: pass

class LazyDocument:
    def __init__(self, ctx, file):
        self._ctx = ctx; self._document = None; self.file = file; self.unhidden = False
    def open(self):
        if self._document is not None: return
        self._document = retry_on_error(self._ctx.app.documents.open, self.file)
        self._document.activate()
        with doc_lock:
            if self._document not in open_documents:
                open_documents.append(self._document)
        manage_documents()
    def unhide_all(self):
        if self.unhidden: return
        unhide_all_in_document(self._document); self.unhidden = True
    def close(self):
        if self._document is None: return
        self._document.close(False)
        with doc_lock:
            if self._document in open_documents: open_documents.remove(self._document)
        self._document = None
    @property
    def design(self): return design_from_document(self._document)
    @property
    def rootComponent(self): return self.design.rootComponent
    def __enter__(self): return self
    def __exit__(self, *args): self.close()

def retry_on_error(func, *args, **kwargs):
    delay = retry_delay
    for attempt in range(max_retries):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            if attempt == max_retries - 1: raise
            log(f'    Попытка {attempt+1} не удалась, повтор через {delay}с...')
            time.sleep(delay); delay *= 2

def tree_gen(folder):
    # builds the path of the parent folders of `folder` (platform separator),
    # sanitized the same way visit_folder sanitizes the root folder name
    folders = []
    df = folder
    while True:
        if not df.parentFolder: break
        folders.append(df.parentFolder.name)
        df = df.parentFolder
    folders.reverse()
    return Path(*(sanitize_filename(name) for name in folders))

# ==================== ЭКСПОРТ ====================
def export_sketch(ctx, doc, component, sketch, cache):
    path = ctx.folder / f'{sanitize_filename(sketch.name)}.dxf'
    if output_path_exists_with_cache(ctx, path, doc.file, cache): return Counter(skipped=1)
    log(f'  Экспорт эскиза {sketch.name}')
    path.parent.mkdir(exist_ok=True, parents=True)
    with atomic_write(path) as tmp:
        retry_on_error(sketch.saveAsDXF, str(tmp))
    set_mtime(path, doc.file.dateModified)
    if cache is not None: cache.add(str(path))
    return Counter(saved=1)

def _write_mesh_body_as_stl(mesh_body, path):
    """Write a MeshBody to a binary STL file.

    createSTLExportOptions does not accept a MeshBody as the export entity
    (it silently produces no file), so we write the STL directly from the
    mesh geometry. mesh_body.mesh returns a PolygonMesh whose properties are
    nodeCoordinates (list of Point3D, internal units = cm) and
    triangleNodeIndices (flat list of vertex indices, 3 per triangle).
    """
    mesh = mesh_body.mesh  # adsk.fusion.PolygonMesh
    coords = mesh.nodeCoordinates
    tri_idx = mesh.triangleNodeIndices

    # Fusion's internal unit is cm; STL has no unit metadata and the de-facto
    # convention (FreeCAD, PrusaSlicer, etc.) is mm, so scale by 10.
    CM_TO_MM = 10.0
    verts = [(c.x * CM_TO_MM, c.y * CM_TO_MM, c.z * CM_TO_MM) for c in coords]
    tri_count = len(tri_idx) // 3

    with open(path, 'wb') as f:
        f.write(b'\x00' * 80)                          # 80-byte header
        f.write(struct.pack('<I', tri_count))           # triangle count (uint32 LE)
        for i in range(tri_count):
            i1 = tri_idx[i * 3]
            i2 = tri_idx[i * 3 + 1]
            i3 = tri_idx[i * 3 + 2]
            p1, p2, p3 = verts[i1], verts[i2], verts[i3]
            # Face normal via cross product of two edges
            ux, uy, uz = p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]
            vx, vy, vz = p3[0] - p1[0], p3[1] - p1[1], p3[2] - p1[2]
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            nlen = math.hypot(nx, ny, nz)
            if nlen > 1e-12:
                nx, ny, nz = nx / nlen, ny / nlen, nz / nlen
            f.write(struct.pack('<3f', nx, ny, nz))    # normal
            f.write(struct.pack('<3f', *p1))           # vertex 1
            f.write(struct.pack('<3f', *p2))           # vertex 2
            f.write(struct.pack('<3f', *p3))           # vertex 3
            f.write(struct.pack('<H', 0))              # attribute byte count

def export_mesh_body(ctx, doc, component, mesh_body, cache):
    path = ctx.folder / f'{sanitize_filename(mesh_body.name)}{VERSION_SEPARATOR}v{doc.file.versionNumber}.stl'
    if output_path_exists_with_cache(ctx, path, doc.file, cache): return Counter(skipped=1)
    log(f'  Экспорт тела-сетки {mesh_body.name} из {component.name}')
    path.parent.mkdir(exist_ok=True, parents=True)
    with atomic_write(path) as tmp:
        _write_mesh_body_as_stl(mesh_body, tmp)
    set_mtime(path, doc.file.dateModified)
    if log_saved_paths:
        log(f'  ✅ Сохранено: {path}')
    if cache is not None: cache.add(str(path))
    return Counter(saved=1)

def visit_mesh_bodies(ctx, doc, component, cache):
    counter = Counter()
    for mesh_body in component.meshBodies:
        if exiter.check(): return counter
        try: counter += export_mesh_body(ctx, doc, component, mesh_body, cache)
        except Exception: log(traceback.format_exc()); counter.errored += 1
    for occ in component.occurrences:
        if exiter.check(): return counter
        counter += visit_mesh_bodies(ctx.extend(sanitize_filename(occ.name)), doc, occ.component, cache)
    return counter

def visit_sketches(ctx, doc, component, cache):
    counter = Counter()
    for sketch in component.sketches:
        if exiter.check(): return counter
        try: counter += export_sketch(ctx, doc, component, sketch, cache)
        except: log(traceback.format_exc()); counter.errored += 1
    for occ in component.occurrences:
        if exiter.check(): return counter
        counter += visit_sketches(ctx.extend(sanitize_filename(occ.name)), doc, occ.component, cache)
    return counter

def export_file(ctx, format, doc, cache, suffix=''):
    global exported_files
    path = export_filename(ctx, doc.file, format, suffix)
    if output_path_exists_with_cache(ctx, path, doc.file, cache): return Counter(skipped=1)
    doc.open()
    design = doc.design
    em = design.exportManager
    path.parent.mkdir(exist_ok=True, parents=True)
    with atomic_write(path) as tmp:
        ps = str(tmp)
        if format == Format.F3D: opts = em.createFusionArchiveExportOptions(ps)
        elif format == Format.STL: opts = em.createSTLExportOptions(design.rootComponent, ps)
        elif format == Format.TMF: opts = em.createC3MFExportOptions(design.rootComponent, ps)
        elif format == Format.STEP: opts = em.createSTEPExportOptions(ps)
        elif format == Format.IGES: opts = em.createIGESExportOptions(ps)
        elif format == Format.SAT: opts = em.createSATExportOptions(ps)
        elif format == Format.SMT: opts = em.createSMTExportOptions(ps)
        else: raise Exception(f'Неизвестный формат {format}')
        if ctx.unhide_all == UnhideAll.YES and format != Format.F3D: doc.unhide_all()
        retry_on_error(em.execute, opts)
    if log_saved_paths:
        log(f'    ✅ Сохранено: {path}')
    exported_files.append(str(path))
    if cache is not None: cache.add(str(path))
    if format == Format.F3D and update_f3d_thumbnail:
        try:
            thumb = design.rootComponent.createThumbnail(256, 256, 'PNG').getAsBase64String()
            with zipfile.ZipFile(path, 'a') as zf:
                with zf.open('FusionAssetName[Active]/Previews/small.png', 'w') as fh:
                    fh.write(base64.b64decode(thumb))
        except Exception as e:
            log(f'    ⚠️ Thumbnail update skipped: {e}')
    set_mtime(path, doc.file.dateModified)
    return Counter(saved=1)

def export_file_with_retry(ctx, format, doc, cache, suffix=''):
    try: return retry_on_error(export_file, ctx, format, doc, cache, suffix)
    except Exception as e:
        log(f'    ❌ Ошибка: {e}')
        return Counter(errored=1)

def export_drawing(ctx, format, doc, cache):
    global exported_files
    path = export_filename(ctx, doc.file, format)
    if output_path_exists_with_cache(ctx, path, doc.file, cache): return Counter(skipped=1)
    doc.open()
    drawing = adsk.drawing.Drawing.cast(ctx.app.activeProduct)
    em = drawing.exportManager
    path.parent.mkdir(exist_ok=True, parents=True)
    with atomic_write(path) as tmp:
        opts = em.createPDFExportOptions(str(tmp))
        retry_on_error(em.execute, opts)
    set_mtime(path, doc.file.dateModified)
    if log_saved_paths:
        log(f'  ✅ Сохранено: {path}')
    exported_files.append(str(path))
    if cache is not None: cache.add(str(path))
    return Counter(saved=1)

# ==================== ОЧИСТКА СТАРЫХ ВЕРСИЙ ====================
# Only files/folders matching this script's own naming pattern are touched —
# never anything the script didn't create.
def sibling_version_numbers(folder, base_name):
    """Version numbers of dataFiles in `folder` that share `base_name` with the model.

    Returns None when the folder contents cannot be read reliably, so callers skip
    cleanup rather than delete artifacts they cannot verify.
    """
    try:
        count = folder.dataFiles.count
    except Exception as e:
        log(f'    ⚠️ Не удалось прочитать dataFiles «{base_name}»: {e}')
        return None
    try:
        protected = set()
        for i in range(count):
            try:
                other = folder.dataFiles.item(i)
                if sanitize_filename(other.name) == base_name:
                    try:
                        protected.add(other.versionNumber)
                    except Exception as e:
                        log(f'    ⚠️ Не удалось прочитать versionNumber соседнего dataFile «{other.name}»: {e}')
                        return None
            except Exception as e:
                log(f'    ⚠️ Не удалось прочитать dataFile с индексом {i} в «{base_name}»: {e}')
                return None
        return protected
    except Exception:
        log(f'    ⚠️ Не удалось проверить соседние версии «{base_name}»: {traceback.format_exc()}')
        return None

def prune_old_version_files(ctx, base_name, kept_versions, allow_exts, protected_versions=None):
    """Delete old-version artifacts of a model left in the export folder.

      - <base_name><sep>v<N>.<ext>  (known export extensions only) -> unlinked
      - <base_name><sep>v<N>/        (sketch/STL version folders) -> rmtree
    Kept versions (N in kept_versions) and versions in protected_versions
    (sibling dataFiles still present in the folder) are left alone.
    """
    min_kept = min(kept_versions) if kept_versions else None
    if min_kept is None: return
    protected = set(protected_versions or ())
    pat_file = re.compile(r'^' + re.escape(base_name) + re.escape(VERSION_SEPARATOR) + r'v(\d+)(?:_all_bodies)?\.([^.]+)$')
    pat_dir = re.compile(r'^' + re.escape(base_name) + re.escape(VERSION_SEPARATOR) + r'v(\d+)$')
    if not ctx.folder.exists():
        return
    for entry in ctx.folder.iterdir():
        try:
            is_file = entry.is_file()
            is_dir = entry.is_dir()
        except Exception:
            continue
        if is_file:
            m = pat_file.match(entry.name)
            if not m: continue
            n, ext = int(m.group(1)), m.group(2).lower()
            if n < min_kept and n not in protected and ext in allow_exts:
                try:
                    entry.unlink()
                    log(f'  🗑️ Удалён устаревший файл версии {entry.name} (старше сохраняемой v{min_kept})')
                except Exception as e:
                    log(f'  ⚠️ Не удалось удалить {entry.name}: {e}')
            continue
        if is_dir:
            m = pat_dir.match(entry.name)
            if not m: continue
            n = int(m.group(1))
            if n < min_kept and n not in protected:
                try:
                    shutil.rmtree(entry)
                    log(f'  🗑️ Удалена устаревшая папка версии {entry.name} (старше сохраняемой v{min_kept})')
                except Exception as e:
                    log(f'  ⚠️ Не удалось удалить {entry.name}: {e}')

# ==================== ВИЗИТ ФАЙЛОВ ====================
def visit_file(ctx, file, cache):
    global file_counter, skipped_files, file_errors
    if exiter.check(): return Counter()
    file_counter += 1
    fp = get_file_path(file)
    log(f'📄 [{file_counter}] {file.name} v{file.versionNumber} ({fp})')
    counter = Counter()

    # all versions and formats of a model (and its sketches) go together in <folder>/<model name>/
    if ctx.subfolder_per_model:
        ctx = ctx.extend(sanitize_filename(file.name))
        visited_dirs.add(str(ctx.folder))
    if file.fileExtension not in ['f3d', 'f2d']:
        if not ctx.export_non_design_files:
            log(f'  Пропуск не-дизайн файла')
            counter.skipped += 1
            return counter
        orphan_file_exts.add(file.fileExtension)
        try:
            path = export_filename(ctx, file)
            if output_path_exists_with_cache(ctx, path, file, cache):
                counter.skipped += 1
                return counter
            path.parent.mkdir(exist_ok=True, parents=True)
            with atomic_write(path) as tmp:
                retry_on_error(file.download, str(tmp), None)
            set_mtime(path, file.dateModified)
            if log_saved_paths:
                log(f'  ✅ Сохранено: {path}')
            exported_files.append(str(path))
            if cache is not None: cache.add(str(path))
            counter.saved += 1
        except Exception as e:
            counter.errored += 1
            file_errors.append(f'❌ {fp}/{file.name}: {str(e)}')
            log(traceback.format_exc())
        return counter
    with LazyDocument(ctx, file) as doc:
        sketch_folder = f'{sanitize_filename(file.name)}{VERSION_SEPARATOR}v{file.versionNumber}'
        if ctx.save_sketches and file.fileExtension != 'f2d':
            doc.open()
            counter += visit_sketches(ctx.extend(sketch_folder).extend(sanitize_filename(doc.rootComponent.name)), doc, doc.rootComponent, cache)
        if ctx.save_mesh_bodies and file.fileExtension != 'f2d':
            doc.open()
            counter += visit_mesh_bodies(ctx.extend(sketch_folder).extend(sanitize_filename(doc.rootComponent.name)), doc, doc.rootComponent, cache)
        if file.fileExtension == 'f2d' and Format.PDF in ctx.formats:
            try: counter += export_drawing(ctx, Format.PDF, doc, cache)
            except Exception as e:
                counter.errored += 1
                file_errors.append(f'❌ {fp}/{file.name}: {str(e)}')
                log(traceback.format_exc())
        elif file.fileExtension == 'f3d':
            formats = [f for f in ctx.formats if f != Format.PDF]
            non_f3d_formats = [f for f in formats if f != Format.F3D]

            def do_export(format, suffix=''):
                nonlocal counter
                try: counter += export_file_with_retry(ctx, format, doc, cache, suffix)
                except Exception as e:
                    counter.errored += 1
                    file_errors.append(f'❌ {fp}/{file.name} ({format.value}): {str(e)}')
                    log(traceback.format_exc())

            if ctx.unhide_all == UnhideAll.BOTH and non_f3d_formats:
                # unhiding is a one-way mutation of the open document, so all as-is exports
                # (and f3d, which includes hidden bodies and whose thumbnail is taken while
                # still hidden) must happen before the unhide, then the unhidden variants after
                for format in formats:
                    if format == Format.F3D:
                        do_export(format)
                for format in non_f3d_formats:
                    do_export(format)
                doc.open()
                # only pay for the unhidden variants when there is actually something hidden
                if has_hidden_bodies(doc.rootComponent):
                    doc.unhide_all()
                    for format in non_f3d_formats:
                        do_export(format, UNHIDDEN_EXPORT_SUFFIX)
                else:
                    log(f'{file.name} v{file.versionNumber}: скрытых тел нет, дополнительный экспорт не нужен')
            else:
                for format in formats:
                    do_export(format)
    return counter

def file_versions(file, num_versions):
    if num_versions == 0:
        yield file
        return
    versions = sorted(file.versions, key=lambda x: x.versionNumber, reverse=True)
    if not versions:
        yield file
        return
    if versions[0].versionNumber != file.versionNumber:
        raise Exception('Version mismatch')
    if num_versions == -1: versions = versions[1:]
    else: versions = versions[1:num_versions+1]
    yield file
    prev = file.versionNumber
    for v in versions:
        if prev - v.versionNumber != 1: raise Exception('Versions not contiguous')
        yield v
        prev = v.versionNumber

# ==================== ОСНОВНАЯ ЛОГИКА ====================
def visit_folder(ctx, folder, cache, recurse=True):
    global processed_files, skipped_files, skipped_folders, file_errors, folder_errors
    if exiter.check(): return Counter()
    fp = get_folder_path(folder)
    if log_folder_visits:
        log(f'📁 Обход папки {fp}')
    new_ctx = ctx.extend(sanitize_filename(folder.name))
    visited_dirs.add(str(new_ctx.folder))
    counter = Counter()
    total = folder.dataFiles.count
    if show_progress and total > 0: log(f'  Обработка {total} файлов')
    for i in range(total):
        if exiter.check(): return counter
        if show_progress and i > 0 and i % progress_interval == 0:
            log(f'  Прогресс: {i}/{total}')
        try:
            file = folder.dataFiles.item(i)
            processed_files += 1
        except Exception as e:
            log(f'  ❌ Не удалось получить файл с индексом {i}: {e}')
            skipped_files.append(f'📄 [index {i}] in "{fp}"')
            file_errors.append(f'❌ {fp}/[index {i}]: {str(e)}')
            counter.errored += 1
            continue
        kept_versions = []
        cleanup_ok = True
        try:
            for fv in file_versions(file, ctx.num_versions):
                if exiter.check(): return counter
                kept_versions.append(fv.versionNumber)
                counter += visit_file(new_ctx, fv, cache)
        except Exception as e:
            log(f'  ❌ Ошибка при обработке {file.name}: {e}')
            skipped_files.append(f'📄 {fp}/{file.name}')
            file_errors.append(f'❌ {fp}/{file.name}: {str(e)}')
            counter.errored += 1
            cleanup_ok = False
        # old-version cleanup: only when the model was fully processed — a failed model
        # must never lose its artifacts
        if cleanup_ok and ctx.delete_old_versions and kept_versions:
            base_name = sanitize_filename(file.name)
            allow_exts = {x.value for x in Format} if file.fileExtension in ('f3d', 'f2d') else {file.fileExtension}
            model_ctx = new_ctx.extend(base_name) if new_ctx.subfolder_per_model else new_ctx
            # Never delete artifacts of a version that is itself a dataFile still present
            # in the folder (e.g. Model-A v1 alongside Model-A v2) -- it will be exported
            # again anyway, so deleting it would just cause a re-download every run.
            protected = sibling_version_numbers(folder, base_name)
            if protected is None:
                log(f'  ⚠️ Очистка старых версий пропущена для {file.name}: не удалось проверить соседние версии в «{fp}»')
            else:
                try:
                    prune_old_version_files(model_ctx, base_name, kept_versions, allow_exts, protected)
                except Exception as e:
                    log(f'  ⚠️ Очистка старых версий не удалась для {file.name}: {e}')
        if i > 0 and i % gc_interval == 0: gc.collect()
    if show_progress and total > 0: log(f'  ✅ Готово: {total} файлов')
    if recurse:
        for i in range(folder.dataFolders.count):
            if exiter.check(): return counter
            try:
                sub = folder.dataFolders.item(i)
                counter += visit_folder(new_ctx, sub, cache)
            except Exception as e:
                name = "unknown"
                try: name = folder.dataFolders.item(i).name
                except: pass
                log(f'  ❌❌❌ КРИТИЧНО: не удалось получить доступ к «{name}»: {e}')
                log(f'  ⚠️ ВСЕ ФАЙЛЫ В ЭТОЙ ПАПКЕ ПРОПУЩЕНЫ!')
                skipped_folders.append(f'📁 "{fp}/{name}"')
                folder_errors.append(f'❌ {fp}/{name}: {str(e)}')
                counter.errored += 1
                continue
    return counter

# ==================== ПОИСК СИРОТ ====================
# An orphan is an artifact this script created in an earlier run (versioned name
# `<base><sep>v<N>[<suffix>].<ext>` or a `<base><sep>v<N>` version folder) that has
# no counterpart among the files processed this run — typically a model deleted or
# renamed in the cloud whose export stayed behind in the backup. Only files inside
# folders visited this run are checked, and only the script's own naming pattern is
# considered — anything else on disk is left alone (same rule as prune_old_version_files).
def find_orphans(root, visited_dirs, expected_paths, file_exts):
    orphan_files, orphan_dirs = [], []
    sep = re.escape(VERSION_SEPARATOR)
    suff = re.escape(UNHIDDEN_EXPORT_SUFFIX)
    file_pat = re.compile(r'^(.+)' + sep + r'v(\d+)(?:' + suff + r')?\.([^.]+)$')
    dir_pat = re.compile(r'^(.+)' + sep + r'v(\d+)$')
    for dirpath, dirnames, filenames in os.walk(root):
        d = Path(dirpath)
        if str(d) in visited_dirs:
            for name in sorted(filenames):
                p = d / name
                m = file_pat.match(name)
                if not m or m.group(3) not in file_exts: continue
                if str(p) not in expected_paths: orphan_files.append(str(p))
            for name in sorted(dirnames):
                if not dir_pat.match(name): continue
                vd = d / name
                if any(str(p).startswith(str(vd) + os.sep) for p in expected_paths): continue
                orphan_dirs.append(str(vd))
    return orphan_files, orphan_dirs

def check_orphans(ctx):
    global orphan_files, orphan_dirs
    orphan_files, orphan_dirs = find_orphans(ctx.folder, visited_dirs, expected_paths, orphan_file_exts)
    log('')
    log('🧹 ПРОВЕРКА СИРОТ (артефакты бэкапа без двойника в облаке):')
    if orphan_files or orphan_dirs:
        log(f'   ⚠️ Сирот: {len(orphan_files)} файл(ов), {len(orphan_dirs)} папок версий — '
            f'модель удалена/переименована в Fusion, либо старая версия, которую этот прогон не создаёт:')
        for f in orphan_files[:20]: log(f'   ⚠️ {f}')
        if len(orphan_files) > 20: log(f'   ... и ещё {len(orphan_files)-20}')
        for d in orphan_dirs[:20]: log(f'   ⚠️ {d}/')
        if len(orphan_dirs) > 20: log(f'   ... и ещё {len(orphan_dirs)-20}')
    else:
        log('   ✅ Сирот не найдено.')

# ==================== ВЕРИФИКАЦИЯ ====================
def verify_export(ctx, counter):
    global total_files_in_fusion, processed_files, skipped_files, skipped_folders, file_errors, folder_errors, count_folder_errors
    log('')
    log('=' * 80)
    log('🔍 ПРОВЕРКА ЦЕЛОСТНОСТИ ЭКСПОРТА...')
    log('=' * 80)
    expected = total_files_in_fusion
    actual = processed_files
    export_errors = counter.errored > 0 or skipped_files or skipped_folders or file_errors or folder_errors
    count_warnings = bool(count_folder_errors)
    log('')
    log('📊 ИТОГИ:')
    log(f'   Ожидалось: {expected}')
    log(f'   Обработано: {actual}')
    log(f'   Пропущено: {max(expected - actual, 0)}')
    if actual > expected and count_warnings:
        log(f'   Примечание: {actual - expected} файл(ов) обработано после предупреждения доступа при предскане.')
    log(f'   Экспортировано: {len(exported_files)}')
    log(f'   Ошибок: {counter.errored}')
    check_orphans(ctx)
    log('')
    log('=' * 80)
    if export_errors:
        log('⚠️⚠️⚠️ ВНИМАНИЕ: ОБНАРУЖЕНЫ ОШИБКИ!')
        if count_warnings:
            log('📋 ПРЕДУПРЕЖДЕНИЯ ПРЕДСКАНА:')
            for f in count_folder_errors[:20]: log(f'   ⚠️ {f}')
            if len(count_folder_errors) > 20: log(f'   ... и ещё {len(count_folder_errors)-20}')
        if skipped_folders:
            log('📁 ПРОПУЩЕНЫ ЦЕЛЫЕ ПАПКИ:')
            for f in skipped_folders: log(f'   ❌ {f}')
        if skipped_files:
            log(f'📄 ПРОПУЩЕННЫЕ ФАЙЛЫ ({len(skipped_files)}):')
            for f in skipped_files[:20]: log(f'   ⚠️ {f}')
            if len(skipped_files) > 20: log(f'   ... и ещё {len(skipped_files)-20}')
        log('🚨 Резервная копия НЕПОЛНАЯ! НЕ удаляй старую копию!')
        log('🚨 Проверь пропущенные элементы в Fusion 360 и запусти снова.')
        report = ctx.folder / 'EXPORT_ERROR_REPORT.txt'
        with open(report, 'w', encoding='utf-8') as f:
            f.write(f'ОТЧЁТ ОБ ОШИБКАХ ЭКСПОРТА\n{datetime.now()}\n{"="*80}\n')
            f.write(f'Ожидалось: {expected}, Обработано: {actual}, Пропущено: {max(expected-actual, 0)}\n\n')
            if count_folder_errors:
                f.write('ПРЕДУПРЕЖДЕНИЯ ПРЕДСКАНА:\n')
                for item in count_folder_errors[:50]: f.write(f'{item}\n')
            if skipped_folders:
                f.write('ПРОПУЩЕННЫЕ ПАПКИ:\n')
                for item in skipped_folders: f.write(f'{item}\n')
            if skipped_files:
                f.write('\nПРОПУЩЕННЫЕ ФАЙЛЫ:\n')
                for item in skipped_files[:50]: f.write(f'{item}\n')
            if file_errors:
                f.write('\nОШИБКИ ФАЙЛОВ:\n')
                for item in file_errors[:50]: f.write(f'{item}\n')
        return False
    else:
        if count_warnings:
            log('📋 ПРЕДУПРЕЖДЕНИЯ ПРЕДСКАНА:')
            for f in count_folder_errors[:20]: log(f'   ⚠️ {f}')
            if len(count_folder_errors) > 20: log(f'   ... и ещё {len(count_folder_errors)-20}')
            log('ℹ️ Предскан дал примерный счёт, но экспорт прошёл без пропусков и ошибок.')
        log('✅✅✅ ВСЕ ФАЙЛЫ ОБРАБОТАНЫ УСПЕШНО!')
        log('✅ Резервная копия ПОЛНАЯ!')
        return True

# ==================== MAIN ====================
def main(ctx):
    global total_files_in_fusion, processed_files, skipped_files, skipped_folders, file_errors, folder_errors, exported_files, file_counter
    processed_files = 0; skipped_files = []; skipped_folders = []; file_errors = []; folder_errors = []; exported_files = []; file_counter = 0
    expected_paths.clear(); visited_dirs.clear(); orphan_files.clear(); orphan_dirs.clear()
    orphan_file_exts.clear(); orphan_file_exts.update(ORPHAN_FILE_EXTS)
    init_directory(ctx.folder)
    init_logging(ctx.folder)
    log('📊 Подсчёт файлов...')
    total_files_in_fusion = count_total_files(ctx)
    log(f'📊 Всего файлов: {total_files_in_fusion}')
    log_run_config(ctx)
    cache = load_cache(ctx)
    if cache is None: cache = set(); log('📦 Создание нового кэша')
    use_cache = True
    if cache_auto_detect and cache is not None:
        try:
            total = total_files_in_fusion
            if total > 0 and len(cache) >= total * 0.9:
                log(f'🔍 В кэше {len(cache)} из ~{total} — кэш оставлен включённым')
        except Exception as e:
            log(f'⚠️ Автопроверка кэша пропущена: {e}')
    counter = Counter()
    try:
        if ctx.use_active_folder:
            root = ctx.app.data.activeFolder
            counter += visit_folder(ctx.extend(tree_gen(root)), root, cache if use_cache else None)
        else:
            for pid, fids in ctx.projects_folders.items():
                if exiter.check(): break
                proj = ctx.app.data.dataProjects.itemById(pid)
                if fids == []:
                    counter += visit_folder(ctx, proj.rootFolder, cache if use_cache else None)
                elif set(fids) == {proj.rootFolder.id}:
                    counter += visit_folder(ctx, proj.rootFolder, cache if use_cache else None, recurse=False)
                else:
                    for f in proj.rootFolder.dataFolders:
                        if f.id in fids:
                            counter += visit_folder(ctx, f, cache if use_cache else None)
    except Exception as e:
        log(f'❌ Фатальная ошибка: {e}'); log(traceback.format_exc()); counter.errored += 1
    if use_cache and cache is not None: save_cache(ctx, cache)
    verify_export(ctx, counter)
    return counter
    # ==================== UI ====================
def message_box_traceback():
    adsk.core.Application.get().userInterface.messageBox(traceback.format_exc())

class I(StrEnum):
    directory = 'directory'; file_types = 'file_types'; use_active_folder = 'use_active_folder'
    show_folders = 'show_folders'; projects = 'projects'; unhide_all = 'unhide_all'
    version_count = 'version_count'; all_versions = 'all_versions'; save_sketches = 'save_sketches'
    save_mesh_bodies = 'save_mesh_bodies'
    subfolder_per_model = 'subfolder_per_model'
    delete_old_versions = 'delete_old_versions'
    version_separator_is_space = 'version_separator_is_space'; export_non_design_files = 'export_non_design_files'

def populate_data_projects_list(dropdown, show_folders=False, selected=None):
    app = adsk.core.Application.get()
    dropdown.listItems.clear()
    project_folders_d.clear()
    if selected is None: selected = []
    if show_folders:
        for project in app.data.dataProjects:
            for folder in itertools.chain([project.rootFolder], project.rootFolder.dataFolders):
                name = f'{project.name}/{folder.name}'
                project_folders_d[name] = (project.id, folder.id)
                dropdown.listItems.add(name, name in selected)
    else:
        for project in app.data.dataProjects:
            project_folders_d[project.name] = (project.id, None)
            dropdown.listItems.add(project.name, project.name in selected)

class ExporterCommandInputChangedHandler(adsk.core.InputChangedEventHandler):
    def notify(self, args):
        try:
            inputs = args.inputs
            if args.input.id == I.all_versions:
                inputs.itemById(I.version_count).isEnabled = not args.input.value
            elif args.input.id == I.use_active_folder:
                inputs.itemById(I.projects).isEnabled = not args.input.value
                inputs.itemById(I.show_folders).isEnabled = not args.input.value
            elif args.input.id == I.show_folders:
                populate_data_projects_list(inputs.itemById(I.projects), args.input.value)
        except: message_box_traceback()

class ExporterCommandCreatedEventHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        try:
            cmd = args.command
            cmd.isExecutedWhenPreEmpted = False
            onExecute = ExporterCommandExecuteHandler()
            onDestroy = ExporterCommandDestroyHandler()
            onInputChanged = ExporterCommandInputChangedHandler()
            cmd.execute.add(onExecute); cmd.destroy.add(onDestroy); cmd.inputChanged.add(onInputChanged)
            handlers.extend([onExecute, onDestroy, onInputChanged])
            inputs = cmd.commandInputs
            last_settings = load_last_settings()
            inputs.addStringValueInput(I.directory, 'Папка для экспорта', last_settings.get(I.directory, str(Path.home() / 'Desktop/Fusion360Export')))
            drop = inputs.addDropDownCommandInput(I.file_types, 'Форматы экспорта', adsk.core.DropDownStyles.CheckBoxDropDownStyle)
            for fmt in Format: drop.listItems.add(fmt.value, fmt.value in last_settings.get(I.file_types, DEFAULT_SELECTED_FORMATS))
            use_active = last_settings.get(I.use_active_folder, False)
            inputs.addBoolValueInput(I.use_active_folder, 'Экспортировать открытую папку', True, '', use_active)
            show_folders = last_settings.get(I.show_folders, False)
            inputs.addBoolValueInput(I.show_folders, 'Показывать папки проектов', True, '', show_folders)
            inputs.itemById(I.show_folders).isEnabled = not use_active
            drop = inputs.addDropDownCommandInput(I.projects, 'Проекты для экспорта', adsk.core.DropDownStyles.CheckBoxDropDownStyle)
            populate_data_projects_list(drop, show_folders=show_folders, selected=last_settings.get(I.projects))
            inputs.itemById(I.projects).isEnabled = not use_active
            unhide_all = last_settings.get(I.unhide_all, UnhideAll.YES.value)
            if isinstance(unhide_all, bool):
                # settings saved before the 3-way choice stored a bool
                unhide_all = UnhideAll.YES.value if unhide_all else UnhideAll.NO.value
            drop = inputs.addDropDownCommandInput(I.unhide_all, 'Снятие скрытия со всех тел', adsk.core.DropDownStyles.TextListDropDownStyle)
            for mode, label in UNHIDE_ALL_CHOICES:
                drop.listItems.add(label, mode.value == unhide_all)
            group = inputs.addGroupCommandInput('group_versions', 'Версии')
            group.children.addIntegerSpinnerCommandInput(I.version_count, 'Число предыдущих версий', 0, 2**16-1, 1, last_settings.get(I.version_count, 0))
            group.children.addBoolValueInput(I.all_versions, 'Сохранять ВСЕ версии', True, '', last_settings.get(I.all_versions, False))
            inputs.itemById(I.version_count).isEnabled = not last_settings.get(I.all_versions, False)
            inputs.addBoolValueInput(I.save_sketches, 'Сохранять эскизы как DXF', True, '', last_settings.get(I.save_sketches, False))
            inputs.addBoolValueInput(I.save_mesh_bodies, 'Сохранять тела-сетки как STL', True, '', last_settings.get(I.save_mesh_bodies, False))
            inputs.addBoolValueInput(I.subfolder_per_model, 'Отдельная подпапка на модель', True, '', last_settings.get(I.subfolder_per_model, False))
            inputs.addBoolValueInput(I.delete_old_versions, 'Удалять старые версии', True, '', last_settings.get(I.delete_old_versions, True))
            inputs.addBoolValueInput(I.version_separator_is_space, 'Разделитель версии — пробел', True, '', last_settings.get(I.version_separator_is_space, VERSION_SEPARATOR == ' '))
            inputs.addBoolValueInput(I.export_non_design_files, 'Экспортировать не-дизайн файлы', True, '', last_settings.get(I.export_non_design_files, False))
        except: message_box_traceback()

class ExporterCommandDestroyHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        try: adsk.terminate()
        except: message_box_traceback()

def selected(inputs): return [it.name for it in inputs if it.isSelected]
def make_projects_folders(inputs):
    ret = defaultdict(set)
    for it in inputs.itemById(I.projects).listItems:
        if it.isSelected:
            pid, fid = project_folders_d[it.name]
            if fid is None: ret[pid] = []
            else: ret[pid].add(fid)
    return ret

def run_main(ctx):
    try:
        start = time.time()
        counter = main(ctx)
        elapsed = time.time() - start
        has_errors = counter.errored > 0 or skipped_files or skipped_folders
        orphan_info = ''
        if orphan_files or orphan_dirs:
            orphan_info = f'\n🧹 Сироты: {len(orphan_files)} файл(ов), {len(orphan_dirs)} папок версий'
            for f in orphan_files[:10]: orphan_info += f'\n  ⚠️ {os.path.relpath(f, ctx.folder)}'
            if len(orphan_files) > 10: orphan_info += f'\n  ... и ещё {len(orphan_files)-10}'
            for d in orphan_dirs[:10]: orphan_info += f'\n  ⚠️ {os.path.relpath(d, ctx.folder)}/'
            if len(orphan_dirs) > 10: orphan_info += f'\n  ... и ещё {len(orphan_dirs)-10}'
        if has_errors:
            summary = f'⚠️ ЭКСПОРТ С ОШИБКАМИ!\nВремя: {elapsed:.1f}s ({elapsed/60:.1f}m)\nСохранено: {counter.saved}\nПропущено: {counter.skipped}\nОшибок: {counter.errored}\nПропущено папок: {len(skipped_folders)}\nНЕ УДАЛЯЙ СТАРУЮ КОПИЮ!' + orphan_info + f'\nЛог: {log_file}'
            log(summary)
            adsk.core.Application.get().userInterface.messageBox(summary, '⚠️ Внимание')
        else:
            summary = f'✅ ЭКСПОРТ ЗАВЕРШЁН!\nВремя: {elapsed:.1f}s ({elapsed/60:.1f}m)\nСохранено: {counter.saved}\nПропущено: {counter.skipped}\nОшибок: {counter.errored}\nРЕЗЕРВНАЯ КОПИЯ ПОЛНАЯ!' + orphan_info + f'\nЛог: {log_file}'
            log(summary)
            adsk.core.Application.get().userInterface.messageBox(summary, '✅ Успех')
    except:
        tb = traceback.format_exc()
        adsk.core.Application.get().userInterface.messageBox(f'❌ Фатальная ошибка!\nЛог: {log_file}\n\n{tb}')
    finally:
        if log_fh: log_fh.close()

def input_value(inputs, name): return inputs.itemById(name).value
def input_selected(inputs, name): return selected(inputs.itemById(name).listItems)

class ExporterCommandExecuteHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        try:
            inputs = args.command.commandInputs
            iv = partial(input_value, inputs); isel = partial(input_selected, inputs)
            selected_unhide_all = isel(I.unhide_all)
            save_last_settings({
                I.directory: iv(I.directory), I.file_types: isel(I.file_types),
                I.use_active_folder: iv(I.use_active_folder), I.show_folders: iv(I.show_folders),
                I.projects: isel(I.projects), I.unhide_all: UNHIDE_ALL_LABEL_TO_VALUE[selected_unhide_all[0]] if selected_unhide_all else UnhideAll.YES.value,
                I.save_sketches: iv(I.save_sketches), I.save_mesh_bodies: iv(I.save_mesh_bodies),
                I.subfolder_per_model: iv(I.subfolder_per_model),
                I.delete_old_versions: iv(I.delete_old_versions),
                I.version_count: iv(I.version_count),
                I.all_versions: iv(I.all_versions),
                I.version_separator_is_space: iv(I.version_separator_is_space),
                I.export_non_design_files: iv(I.export_non_design_files),
            })
            if iv(I.version_separator_is_space):
                global VERSION_SEPARATOR; VERSION_SEPARATOR = ' '
            ctx = Ctx(
                app=adsk.core.Application.get(), folder=Path(iv(I.directory)),
                formats=[FormatFromName[x] for x in isel(I.file_types)],
                use_active_folder=iv(I.use_active_folder),
                projects_folders=make_projects_folders(inputs),
                unhide_all=UnhideAllFromName[UNHIDE_ALL_LABEL_TO_VALUE[selected_unhide_all[0]] if selected_unhide_all else UnhideAll.YES.value], save_sketches=iv(I.save_sketches),
                save_mesh_bodies=iv(I.save_mesh_bodies),
                subfolder_per_model=iv(I.subfolder_per_model),
                delete_old_versions=iv(I.delete_old_versions),
                num_versions=-1 if iv(I.all_versions) else iv(I.version_count),
                export_non_design_files=iv(I.export_non_design_files),
            )
            run_main(ctx)
        except: message_box_traceback()

def run(context):
    ui = None
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface
        cmd_defs = ui.commandDefinitions

        CMD_DEF_ID = 'aconz2_Exporter'
        cmd_def = cmd_defs.itemById(CMD_DEF_ID)
        if cmd_def:
            cmd_def.deleteMe()

        cmd_def = cmd_defs.addButtonDefinition(
            CMD_DEF_ID,
            'Экспортировать всё',
            'Массовый экспорт всех файлов из облака Fusion в резервную копию',
        )

        cmd_created = ExporterCommandCreatedEventHandler()
        cmd_def.commandCreated.add(cmd_created)
        handlers.append(cmd_created)

        cmd_def.execute()

        adsk.autoTerminate(False)
    except:
        if ui:
            ui.messageBox('Ошибка:\n{}'.format(traceback.format_exc()))
           
