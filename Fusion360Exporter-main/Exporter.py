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
orphan_report_path = None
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

# ==================== ЯЗЫКИ / LANGUAGES ====================
# The plugin UI, progress log, error report and summary window follow the selected
# language. The list mirrors the languages available in Fusion (the UserLanguages
# enum of adsk.core) plus Russian; English is the default. The language is chosen
# with the "Language" dropdown in the plugin dialog and stored in last_settings.json.
DEFAULT_LANGUAGE = 'en'
LANGUAGES = [
    ('en', 'English'),
    ('ru', 'Русский'),
    ('zh-Hans', '简体中文'),
    ('zh-Hant', '繁體中文'),
    ('cs', 'Čeština'),
    ('fr', 'Français'),
    ('de', 'Deutsch'),
    ('hu', 'Magyar'),
    ('it', 'Italiano'),
    ('ja', '日本語'),
    ('ko', '한국어'),
    ('pl', 'Polski'),
    ('pt-BR', 'Português (Brasil)'),
    ('es', 'Español'),
    ('tr', 'Türkçe'),
]
LANG_CODES = [code for code, _name in LANGUAGES]
LANG_NAME_TO_CODE = {name: code for code, name in LANGUAGES}
LANG_CODE_TO_NAME = {code: name for code, name in LANGUAGES}
LANG = DEFAULT_LANGUAGE  # the currently active plugin language

def set_language(code):
    global LANG
    LANG = code if code in LANG_CODES else DEFAULT_LANGUAGE

# key -> (en, ru, zh-Hans, zh-Hant, cs, fr, de, hu, it, ja, ko, pl, pt-BR, es, tr)
_TR_ROWS = {
    # --- command button (Scripts panel) ---
    'btn_name': (
        'Export everything', 'Экспортировать всё', '导出全部', '匯出全部',
        'Exportovat vše', 'Tout exporter', 'Alles exportieren', 'Mindent exportál',
        'Esporta tutto', 'すべてエクスポート', '모두 내보내기', 'Eksportuj wszystko',
        'Exportar tudo', 'Exportar todo', 'Tümünü dışa aktar'),
    'btn_tooltip': (
        'Bulk export of all files from the Fusion cloud into a backup',
        'Массовый экспорт всех файлов из облака Fusion в резервную копию',
        '从 Fusion 云批量导出所有文件到备份', '從 Fusion 雲大量匯出所有檔案到備份',
        'Hromadný export všech souborů z Fusion cloudu do zálohy',
        'Export groupé de tous les fichiers du cloud Fusion vers une sauvegarde',
        'Massenexport aller Dateien aus der Fusion-Cloud in ein Backup',
        'Az összes fájl tömeges exportálása a Fusion felhőből backupba',
        'Export di massa di tutti i file dal cloud Fusion in un backup',
        'Fusion クラウドの全ファイルを一括エクスポートしてバックアップ',
        'Fusion 클라우드의 모든 파일을 대량으로 내보내 백업',
        'Masowy eksport wszystkich plików z chmury Fusion do kopii zapasowej',
        'Exportação em massa de todos os arquivos da nuvem Fusion para um backup',
        'Exportación masiva de todos los archivos de la nube Fusion a una copia de seguridad',
        'Fusion bulutundaki tüm dosyaların yedeğe toplu dışa aktarılması'),
    # --- dialog labels ---
    'lbl_language': (
        'Language', 'Язык', '语言', '語言',
        'Jazyk', 'Langue', 'Sprache', 'Nyelv',
        'Lingua', '言語', '언어', 'Język',
        'Idioma', 'Idioma', 'Dil'),
    'lbl_directory': (
        'Directory', 'Папка для экспорта', '导出文件夹', '匯出資料夾',
        'Výstupní adresář', 'Dossier de destination', 'Exportordner', 'Exportálási mappa',
        'Cartella di esportazione', 'エクスポート先フォルダ', '내보내기 폴더', 'Folder eksportu',
        'Pasta de exportação', 'Carpeta de exportación', 'Dışa aktarma klasörü'),
    'lbl_file_types': (
        'Export Types', 'Форматы экспорта', '导出格式', '匯出格式',
        'Exportní typy', "Types d'export", 'Exportformate', 'Exportális formátumok',
        'Tipi di esportazione', 'エクスポート形式', '내보내기 형식', 'Typy eksportu',
        'Tipos de exportação', 'Tipos de exportación', 'Dışa aktarma türleri'),
    'lbl_use_active_folder': (
        'Download Open Folder', 'Экспортировать открытую папку', '导出打开的文件夹', '匯出開啟的資料夾',
        'Exportovat otevřenou složku', 'Exporter le dossier ouvert', 'Den offenen Ordner exportieren',
        'A megnyitott mappa exportálása', 'Esporta la cartella aperta', '開いているフォルダをエクスポート',
        '열린 폴더 내보내기', 'Eksportuj otwarty folder', 'Exportar a pasta aberta',
        'Exportar la carpeta abierta', 'Açık klasörü dışa aktar'),
    'lbl_show_folders': (
        'Show Project Folders', 'Показывать папки проектов', '显示项目文件夹', '顯示專案資料夾',
        'Zobrazit složky projektů', 'Afficher les dossiers des projets', 'Projektordner anzeigen',
        'Projektmappák megjelenítése', 'Mostra le cartelle dei progetti', 'プロジェクトフォルダを表示',
        '프로젝트 폴더 표시', 'Pokaż foldery projektów', 'Mostrar pastas dos projetos',
        'Mostrar carpetas de proyectos', 'Proje klasörlerini göster'),
    'lbl_projects': (
        'Export Projects', 'Проекты для экспорта', '导出项目', '匯出專案',
        'Exportované projekty', 'Projets à exporter', 'Exportprojekte', 'Exportálandó projektek',
        'Progetti da esportare', 'エクスポートするプロジェクト', '내보낼 프로젝트', 'Projekty do eksportu',
        'Projetos para exportação', 'Proyectos a exportar', 'Dışa aktarılacak projeler'),
    'lbl_unhide_all': (
        'Unhide All Bodies', 'Снятие скрытия со всех тел', '取消隐藏所有实体', '取消隱藏所有實體',
        'Zrušit skrytí všech těles', 'Révéler tous les corps', 'Alle Körper einblenden',
        'Az összes test megjelenítése', 'Mostra tutti i corpi', 'すべてのボディの非表示を解除',
        '모든 바디 숨김 해제', 'Pokaż wszystkie bryły', 'Exibir todos os corpos',
        'Mostrar todos los cuerpos', 'Tüm cisimleri göster'),

    # --- Unhide All Bodies dropdown choices ---
    'unhide_no': (
        '[No] Do not unhide', '[Нет] Не снимать скрытие', '[否] 不取消隐藏', '[否] 不取消隱藏',
        '[Ne] Ne odkrývat', '[Non] Ne pas révéler', '[Nein] Ausgeblendet lassen',
        '[Nem] Rejtve hagy', '[No] Non mostrare', '[いいえ] 非表示のまま',
        '[아니오] 숨김 유지', '[Nie] Zachowaj ukrycie', '[Não] Manter oculto',
        '[No] Mantener oculto', '[Hayır] Gizli bırak'),
    'unhide_yes': (
        '[Yes] Unhide all bodies in the export', '[Да] Экспортировать со всеми снятыми скрытиями',
        '[是] 导出时取消隐藏所有实体', '[是] 匯出時取消隱藏所有實體',
        '[Ano] Odskryt vše při exportu', '[Oui] Tout révéler dans l’export',
        '[Ja] Alle beim Export einblenden', '[Igen] Minden testet megjelenít exportnál',
        '[Sì] Mostra tutto nell’esportazione', '[はい] エクスポート時にすべて表示',
        '[예] 내보낼 때 모두 표시', '[Tak] Odkryj wszystko przy eksporcie',
        '[Sim] Mostrar tudo na exportação', '[Sí] Mostrar todo al exportar',
        '[Evet] Dışa aktarımda tümünü göster'),
    'unhide_both': (
        '[Both] Also save a separate export with all bodies unhidden (if any are hidden)',
        '[Оба] Плюс отдельный экспорт со всеми снятыми скрытиями (если есть скрытые)',
        '[两者] 另外单独导出取消隐藏所有实体的版本（如果有隐藏的）',
        '[兩者] 另外單獨匯出取消隱藏所有實體的版本（若有隱藏）',
        '[Obojí] + samostatný export s odskrytými tělesy (pokud nějaká jsou skrytá)',
        '[Les deux] + export séparé avec tous les corps révélés (s’il y en a de cachés)',
        '[Beides] + separater Export mit allen eingeblendeten Körpern (falls verborgene existieren)',
        '[Mindkettő] + külön export minden megjelenített testtel (ha vannak rejtettek)',
        '[Entrambi] + export separato con tutti i corpi mostrati (se ce ne sono di nascosti)',
        '[両方] + すべて表示の別エクスポート（非表示がある場合）',
        '[둘 다] + 모두 표시한 별도 내보내기 (숨김이 있는 경우)',
        '[Oba] + osobny eksport z odsłoniętymi bryłami (jeśli są ukryte)',
        '[Ambos] + exportação separada com todos os corpos exibidos (se houver ocultos)',
        '[Ambos] + exportación separada con todos los cuerpos mostrados (si hay ocultos)',
        '[İkisi] + gizli cisim varsa tümü gösteren ayrı dışa aktarma'),
    # --- dialog labels (versions & others) ---
    'grp_versions': (
        'Versions', 'Версии', '版本', '版本',
        'Verze', 'Versions', 'Versionen', 'Verziók',
        'Versioni', 'バージョン', '버전', 'Wersje',
        'Versões', 'Versiones', 'Sürümler'),
    'lbl_version_count': (
        'Number of Previous Versions', 'Число предыдущих версий', '前序版本数量', '之前版本數量',
        'Počet předchozích verzí', 'Nombre de versions précédentes', 'Anzahl der vorherigen Versionen',
        'Előző verziók száma', 'Numero di versioni precedenti', '前のバージョン数', '이전 버전 수',
        'Liczba poprzednich wersji', 'Número de versões anteriores', 'Número de versiones anteriores',
        'Önceki sürüm sayısı'),
    'lbl_all_versions': (
        'Save ALL Versions', 'Сохранять ВСЕ версии', '保留所有版本', '保留所有版本',
        'Uchovat VŠE verze', 'Sauvegarder TOUTES les versions', 'ALLE Versionen speichern',
        'MINDEN verzió mentése', 'Salva TUTTE le versioni', '全バージョンを保存', '모든 버전 저장',
        'Zapisz WSZYSTKIE wersje', 'Salvar TODAS as versões', 'Guardar TODAS las versiones',
        'TÜM sürümleri kaydet'),
    'lbl_save_sketches': (
        'Save Sketches as DXF', 'Сохранять эскизы как DXF', '草图保存为 DXF', '草圖儲存為 DXF',
        'Uložit skici jako DXF', 'Enregistrer les croquis en DXF', 'Skizzen als DXF speichern',
        'Vázlatok mentése DXF-ként', 'Salva gli schizzi come DXF', 'スケッチを DXF として保存',
        '스케치를 DXF로 저장', 'Zapisz szkice jako DXF', 'Salvar esboços como DXF',
        'Guardar bocetos como DXF', 'Çizimleri DXF olarak kaydet'),
    'lbl_save_mesh_bodies': (
        'Save Mesh Bodies as STL', 'Сохранять тела-сетки как STL', '网格实体保存为 STL', '網格實體儲存為 STL',
        'Uložit mřížová tělesa jako STL', 'Enregistrer les corps maillés en STL',
        'Mesh-Körper als STL speichern', 'Hálós testek mentése STL-ként',
        'Salva i corpi mesh come STL', 'メッシュボディを STL として保存', '메시 바디를 STL로 저장',
        'Zapisz ciała siatki jako STL', 'Salvar corpos de malha como STL',
        'Guardar cuerpos de malla como STL', 'Ağ cisimlerini STL olarak kaydet'),
    'lbl_subfolder_per_model': (
        'Subfolder Per Model', 'Отдельная подпапка на модель', '每个模型单独子文件夹', '每模型獨立資料夾',
        'Podadresář pro každý model', 'Sous-dossier par modèle', 'Unterordner pro Modell',
        'Mappánként külön almappa', 'Sottocartella per modello', 'モデルごとのサブフォルダ',
        '모델별 하위 폴더', 'Podfolder dla każdego modelu', 'Subpasta por modelo',
        'Subcarpeta por modelo', 'Model başına alt klasör'),
    'lbl_delete_old_versions': (
        'Delete Old Versions', 'Удалять старые версии', '删除旧版本', '刪除舊版本',
        'Smazat staré verze', 'Supprimer les anciennes versions', 'Alte Versionen löschen',
        'Régi verziók törlése', 'Elimina le versioni precedenti', '古いバージョンを削除',
        '이전 버전 삭제', 'Usuń stare wersje', 'Excluir versões antigas',
        'Eliminar versiones antiguas', 'Eski sürümleri sil'),
    'lbl_track_orphans': (
        'Track Orphans', 'Отслеживать сирот', '跟踪孤儿', '追蹤孤兒',
        'Sledovat sirotky', 'Suivre les orphelins', 'Waisen verfolgen',
        'Árvák követése', 'Traccia gli orfani', '孤立チェック',
        '고아 추적', 'Śledź sieroty', 'Rastrear órfãos',
        'Rastrear huérfanos', 'Yetimleri izle'),
    'lbl_version_separator_is_space': (
        'Version Separator is Space', 'Разделитель версии — пробел', '版本分隔符为空格', '版本分隔符為空格',
        'Oddělovač verze je mezera', 'Le séparateur de version est une espace',
        'Versionentrennzeichen ist Leerzeichen', 'A verzióelválasztó szóköz',
        'Il separatore di versione è uno spazio', 'バージョン区切りはスペース', '버전 구분자는 공백',
        'Separatorem wersji jest spacja', 'O separador de versão é espaço',
        'El separador de versión es un espacio', 'Sürüm ayıracı boşluk'),
    'lbl_export_non_design_files': (
        'Export Non-Design Files', 'Экспортировать не-дизайн файлы', '导出非设计文件', '匯出非設計檔案',
        'Exportovat nesignální soubory', 'Exporter les fichiers hors-conception',
        'Nicht-Design-Dateien exportieren', 'Nem-dizájn fájlok exportálása',
        'Esporta i file non-di-progetto', 'デザイン以外のファイルをエクスポート',
        '디자인 이외의 파일 내보내기', 'Eksportuj pliki inne niż projektowe',
        'Exportar arquivos não de projeto', 'Exportar archivos que no son de diseño',
        'Tasarım olmayan dosyaları dışa aktar'),
    'lbl_browse': (
        'Browse…', 'Обзор…', '浏览…', '瀏覽…',
        'Procházet…', 'Parcourir…', 'Durchsuchen…', 'Tallózás…',
        'Sfoglia…', '参照…', '찾아보기…', 'Przeglądaj…',
        'Procurar…', 'Examinar…', 'Gözat…'),
    'dlg_folder_title': (
        'Select export folder', 'Выберите папку для экспорта', '选择导出文件夹', '選擇匯出資料夾',
        'Vyberte výstupní složku', 'Sélectionnez le dossier de destination', 'Exportordner auswählen',
        'Válassza ki az exportálási mappát', 'Seleziona la cartella di esportazione',
        'エクスポート先フォルダを選択', '내보내기 폴더 선택', 'Wybierz folder eksportu',
        'Selecione a pasta de exportação', 'Seleccione la carpeta de exportación',
        'Dışa aktarma klasörünü seçin'),
    'signal_exit': (
        '⚠️ Received signal {signum}, will exit...', '⚠️ Сигнал {signum}, выхожу...',
        '⚠️ 收到信号 {signum}，即将退出...', '⚠️ 收到訊號 {signum}，即將結束...',
        '⚠️ Signál {signum}, ukončuji...', '⚠️ Signal {signum} reçu, sortie...',
        '⚠️ Signal {signum} empfangen, beende...', '⚠️ {signum} jelzés érkezett, kilépek...',
        '⚠️ Segnale {signum} ricevuto, escio...', '⚠️ シグナル {signum}、終了します...',
        '⚠️ 신호 {signum} 받음, 종료합니다...', '⚠️ Odebrano sygnał {signum}, wychodzę...',
        '⚠️ Sinal {signum} recebido, saindo...', '⚠️ Señal {signum} recibida, saliendo...',
        '⚠️ {signum} sinyali alındı, çıkıyorum...'),

    # --- log messages ---
    'exit_requested': (
        '🛑 Exit requested...', '🛑 Запрошен выход...', '🛑 请求退出...', '🛑 結束要求...',
        '🛑 Vyžádáno ukončení...', '🛑 Sortie demandée...', '🛑 Beenden angefordert...',
        '🛑 Kilépés kérelmezve...', '🛑 Uscita richiesta...', '🛑 終了が要求されました...',
        '🛑 종료 요청됨...', '🛑 Wychodzenie żądane...', '🛑 Saída solicitada...',
        '🛑 Salida solicitada...', '🛑 Çıkış istendi...'),
    'log_cleanup_skipped': (
        '⚠️ Log cleanup skipped: {e}', '⚠️ Очистка старых логов пропущена: {e}',
        '⚠️ 旧日志清理已跳过：{e}', '⚠️ 舊記錄清理已跳過：{e}',
        '⚠️ Čištění logů přeskočeno: {e}', '⚠️ Nettoyage des journaux ignoré : {e}',
        '⚠️ Log-Bereinigung übersprungen: {e}', '⚠️ Naplog-takarás kihagyva: {e}',
        '⚠️ Pulizia log saltata: {e}', '⚠️ ログクリーンアップをスキップ：{e}',
        '⚠️ 로그 정리 건너뜀: {e}', '⚠️ Czyszczenie logów pominięto: {e}',
        '⚠️ Limpeza de logs ignorada: {e}', '⚠️ Limpieza de registros omitida: {e}',
        '⚠️ Günlük temizliği atlandı: {e}'),
    'log_started': (
        '🚀 Log started at {ts}', '🚀 Лог начат в {ts}', '🚀 日志开始于 {ts}', '🚀 記錄開始於 {ts}',
        '🚀 Log zahájen v {ts}', '🚀 Journal démarré le {ts}', '🚀 Log gestartet am {ts}',
        '🚀 Naplog kezdete: {ts}', '🚀 Log avviato il {ts}', '🚀 ログ開始：{ts}',
        '🚀 로그 시작: {ts}', '🚀 Log rozpoczęty {ts}', '🚀 Log iniciado em {ts}',
        '🚀 Registro iniciado el {ts}', '🚀 Günlük başlangıcı: {ts}'),
    'export_started': (
        'Export started', 'Экспорт начат', '导出开始', '匯出開始',
        'Export zahájen', 'Export démarré', 'Export gestartet', 'Export megkezdődött',
        'Export avviato', 'エクスポート開始', '내보내기 시작', 'Eksport rozpoczęty',
        'Exportação iniciada', 'Export iniciado', 'Dışa aktarma başladı'),
    'cache_loaded': (
        '📦 Loaded cache with {n} files', '📦 Кэш загружен: {n} файлов',
        '📦 缓存已加载：{n} 个文件', '📦 快取已載入：{n} 個檔案',
        '📦 Cache načtena: {n} souborů', '📦 Cache chargée : {n} fichiers',
        '📦 Cache geladen: {n} Dateien', '📦 Cache betöltve: {n} fájl',
        '📦 Cache caricata: {n} file', '📦 キャッシュ読み込み：{n} ファイル',
        '📦 캐시 로드됨: {n}개 파일', '📦 Cache załadowana: {n} plików',
        '📦 Cache carregada: {n} arquivos', '📦 Cache cargada: {n} archivos',
        '📦 Önbellek yüklendi: {n} dosya'),
    'cache_load_failed': (
        '⚠️ Cache load failed, rebuilding: {e}', '⚠️ Кэш не загрузился, пересобираю: {e}',
        '⚠️ 缓存加载失败，重新构建：{e}', '⚠️ 快取載入失敗，重新建置：{e}',
        '⚠️ Načtení cache selhalo, překládám: {e}', '⚠️ Échec du chargement du cache, reconstruction : {e}',
        '⚠️ Cache-Laden fehlgeschlagen, baue neu auf: {e}', '⚠️ Cache betöltése sikertelen, újrakezdés: {e}',
        '⚠️ Caricamento cache fallito, ricostruisco: {e}', '⚠️ キャッシュ読み込み失敗、再構築：{e}',
        '⚠️ 캐시 로드 실패, 다시 만듦: {e}', '⚠️ Ładowanie cache nie powiodło się, przebudowuję: {e}',
        '⚠️ Falha ao carregar cache, reconstruindo: {e}', '⚠️ Error al cargar la cache, reconstruyendo: {e}',
        '⚠️ Önbellek yüklenemedi, yeniden oluşturuluyor: {e}'),
    'cache_saved': (
        '💾 Saved cache with {n} files', '💾 Кэш сохранён: {n} файлов',
        '💾 缓存已保存：{n} 个文件', '💾 快取已儲存：{n} 個檔案',
        '💾 Cache uložena: {n} souborů', '💾 Cache enregistrée : {n} fichiers',
        '💾 Cache gespeichert: {n} Dateien', '💾 Cache mentve: {n} fájl',
        '💾 Cache salvata: {n} file', '💾 キャッシュ保存：{n} ファイル',
        '💾 캐시 저장됨: {n}개 파일', '💾 Cache zapisana: {n} plików',
        '💾 Cache salva: {n} arquivos', '💾 Cache guardada: {n} archivos',
        '💾 Önbellek kaydedildi: {n} dosya'),
    'cache_save_failed': (
        '⚠️ Cache save failed: {e}', '⚠️ Кэш не сохранился: {e}',
        '⚠️ 缓存保存失败：{e}', '⚠️ 快取儲存失敗：{e}',
        '⚠️ Uložení cache selhalo: {e}', '⚠️ Échec de l’enregistrement du cache : {e}',
        '⚠️ Speichern der Cache fehlgeschlagen: {e}', '⚠️ Cache mentése sikertelen: {e}',
        '⚠️ Salvataggio cache fallito: {e}', '⚠️ キャッシュ保存失敗：{e}',
        '⚠️ 캐시 저장 실패: {e}', '⚠️ Zapis cache nie powiódł się: {e}',
        '⚠️ Falha ao salvar cache: {e}', '⚠️ Error al guardar la cache: {e}',
        '⚠️ Önbellek kaydedilemedi: {e}'),
    'no_access_in': (
        '⚠️ Cannot access "{name}" in "{folder}"', '⚠️ Нет доступа к «{name}» в «{folder}»',
        '⚠️ 无法访问 "{folder}" 中的 "{name}"', '⚠️ 無法存取 "{folder}" 中的 "{name}"',
        '⚠️ Nelze získat přístup k "{name}" v "{folder}"',
        '⚠️ Impossible d’accéder à « {name} » dans « {folder} »',
        '⚠️ Kein Zugriff auf "{name}" in "{folder}"',
        '⚠️ Nincs hozzáférés: "{name}" a(z) "{folder}" mappában',
        '⚠️ Impossibile accedere a "{name}" in "{folder}"',
        '⚠️ 「{folder}」内の「{name}」にアクセスできません',
        '⚠️ "{folder}"의 "{name}"에 접근할 수 없음',
        '⚠️ Brak dostępu do "{name}" w "{folder}"',
        '⚠️ Sem acesso a "{name}" em "{folder}"',
        '⚠️ Sin acceso a "{name}" en "{folder}"',
        '⚠️ "{folder}" içindeki "{name}" erişilemiyor'),
    'count_error': (
        '⚠️ Error counting: {e}', '⚠️ Ошибка подсчёта: {e}', '⚠️ 计数错误：{e}', '⚠️ 計數錯誤：{e}',
        '⚠️ Chyba počítání: {e}', '⚠️ Erreur de comptage : {e}', '⚠️ Zählfehler: {e}',
        '⚠️ Számlálási hiba: {e}', '⚠️ Errore di conteggio: {e}', '⚠️ カウントエラー：{e}',
        '⚠️ 개수 오류: {e}', '⚠️ Błąd liczenia: {e}', '⚠️ Erro na contagem: {e}',
        '⚠️ Error al contar: {e}', '⚠️ Sayım hatası: {e}'),
    'will_be_overwritten': (
        '    {path} will be overwritten', '    {path} будет перезаписан', '    {path} 将被覆盖',
        '    {path} 將被覆寫', '    {path} bude přepsán', '    {path} sera remplacé',
        '    {path} wird überschrieben', '    {path} felülíródik', '    {path} sarà sovrascritto',
        '    {path} は上書きされます', '    {path}이(가) 덮어써집니다', '    {path} zostanie nadpisany',
        '    {path} será sobrescrito', '    {path} será sobrescrito', '    {path} üzerine yazılacak'),
    'stale_refresh': (
        '    {path} is stale and will be refreshed', '    {path} устарел, будет обновлён',
        '    {path} 已过期，将被更新', '    {path} 已過期，將被更新',
        '    {path} je zastaralý a bude obnoven', '    {path} est obsolète et sera actualisé',
        '    {path} ist veraltet und wird aktualisiert', '    {path} elavult, frissítve lesz',
        '    {path} è obsoleto e sarà aggiornato', '    {path} は古く、更新されます',
        '    {path}이(가) 오래되어 갱신됩니다', '    {path} jest przestarzały i zostanie odświeżony',
        '    {path} está desatualizado e será atualizado', '    {path} está obsoleto y se actualizará',
        '    {path} eski ve güncellenecek'),

    # --- show()/is_hidden() warnings ---
    'set_attr_failed': (
        '⚠️ Failed to set {attr} for `{name}`: {e}', '⚠️ Не удалось задать {attr} для `{name}`: {e}',
        '⚠️ 设置 {name} 的 {attr} 失败：{e}', '⚠️ 設定 {name} 的 {attr} 失敗：{e}',
        '⚠️ Nelze nastavit {attr} pro `{name}`: {e}', '⚠️ Échec de définition de {attr} pour `{name}` : {e}',
        '⚠️ {attr} für `{name}` konnte nicht gesetzt werden: {e}', '⚠️ {attr} beállítása sikertelen: `{name}`: {e}',
        '⚠️ Impossibile impostare {attr} per `{name}`: {e}', '⚠️ `{name}` の {attr} 設定に失敗: {e}',
        '⚠️ `{name}`의 {attr} 설정 실패: {e}', '⚠️ Nie udało się ustawić {attr} dla `{name}`: {e}',
        '⚠️ Falha ao definir {attr} para `{name}`: {e}', '⚠️ Error al definir {attr} para `{name}`: {e}',
        '⚠️ `{name}` içinde {attr} ayarlanamadı: {e}'),
    'read_attr_failed': (
        'Failed to read {attr} for `{name}`, treating as hidden\n{tb}',
        'Не удалось прочитать {attr} для `{name}`, считаю скрытым\n{tb}',
        '读取 `{name}` 的 {attr} 失败，视为隐藏\n{tb}', '讀取 `{name}` 的 {attr} 失敗，視為隱藏\n{tb}',
        'Nelze přečíst {attr} pro `{name}`, považováno za skryté\n{tb}',
        'Échec de lecture de {attr} pour `{name}`, considéré comme caché\n{tb}',
        '{attr} für `{name}` konnte nicht gelesen werden, gilt als verborgen\n{tb}',
        'A {attr} beolvasása sikertelen: `{name}`, rejtettnek considered\n{tb}',
        'Lettura {attr} di `{name}` fallita, considerato nascosto\n{tb}',
        '`{name}` の {attr} 読み取りに失敗、非表示とみなします\n{tb}',
        '`{name}`의 {attr} 읽기 실패, 숨김으로 간주\n{tb}',
        'Nie odczytano {attr} dla `{name}`, traktowane jako ukryte\n{tb}',
        'Falha ao ler {attr} de `{name}`, tratado como oculto\n{tb}',
        'Error al leer {attr} de `{name}`, tratado como oculto\n{tb}',
        '`{name}` içindeki {attr} okunamadı, gizli sayılıyor\n{tb}'),
    'retry_log': (
        '    Attempt {attempt} failed, retrying in {delay}s...', '    Попытка {attempt} не удалась, повтор через {delay}с...',
        '    第 {attempt} 次尝试失败，{delay} 秒后重试...', '    第 {attempt} 次嘗試失敗，{delay} 秒後重試...',
        '    Pokus {attempt} selhal, opakování za {delay} s...', '    Tentative {attempt} échouée, nouvel essai dans {delay} s...',
        '    Versuch {attempt} fehlgeschlagen, erneuter Anlauf in {delay} s...', '    {attempt}. prób sikertelen, újrapróbálás {delay} mp múlva...',
        '    Tentativo {attempt} fallito, riprovo tra {delay} s...', '    試行 {attempt} 失敗、{delay} 秒後に再試行...',
        '    {attempt}차 시도 실패, {delay}초 후 재시도...', '    Próba {attempt} nie powiodła się, ponowna próba za {delay} s...',
        '    Tentativa {attempt} falhou, nova tentativa em {delay} s...', '    Intento {attempt} fallido, reintentando en {delay} s...',
        '    {attempt}. deneme başarısız, {delay} sn sonra yeniden...'),

    # --- per-file export logs ---
    'export_sketch_log': (
        '  Exporting sketch {name}', '  Экспорт эскиза {name}', '  导出草图 {name}', '  匯出草圖 {name}',
        '  Exportuji skicu {name}', '  Export du croquis {name}', '  Skizze {name} wird exportiert',
        '  {name} vázlat exportálása', '  Esportazione schizzo {name}', '  スケッチ {name} をエクスポート',
        '  스케치 {name} 내보내기', '  Eksport szkicu {name}', '  Exportando esboço {name}',
        '  Exportando boceto {name}', '  Çizim {name} dışa aktarılıyor'),
    'export_mesh_log': (
        '  Exporting mesh body {name} from {component}', '  Экспорт тела-сетки {name} из {component}',
        '  从 {component} 导出网格实体 {name}', '  從 {component} 匯出網格實體 {name}',
        '  Exportuji mřížové těleso {name} z {component}', '  Export du corps maillé {name} depuis {component}',
        '  Mesh-Körper {name} aus {component} wird exportiert', '  {component} hálós test {name} exportálása',
        '  Esportazione corpo mesh {name} da {component}', '  {component} のメッシュボディ {name} をエクスポート',
        '  {component}의 메시 바디 {name} 내보내기', '  Eksport ciała siatki {name} z {component}',
        '  Exportando corpo de malha {name} de {component}', '  Exportando cuerpo de malla {name} de {component}',
        '  {component} içindeki ağ cismi {name} dışa aktarılıyor'),
    'saved_2': (
        '  ✅ Saved: {path}', '  ✅ Сохранено: {path}', '  ✅ 已保存：{path}', '  ✅ 已儲存：{path}',
        '  ✅ Uloženo: {path}', '  ✅ Enregistré : {path}', '  ✅ Gespeichert: {path}',
        '  ✅ Mentve: {path}', '  ✅ Salvato: {path}', '  ✅ 保存しました: {path}',
        '  ✅ 저장됨: {path}', '  ✅ Zapisano: {path}', '  ✅ Salvo: {path}',
        '  ✅ Guardado: {path}', '  ✅ Kaydedildi: {path}'),
    'saved_4': (
        '    ✅ Saved: {path}', '    ✅ Сохранено: {path}', '    ✅ 已保存：{path}', '    ✅ 已儲存：{path}',
        '    ✅ Uloženo: {path}', '    ✅ Enregistré : {path}', '    ✅ Gespeichert: {path}',
        '    ✅ Mentve: {path}', '    ✅ Salvato: {path}', '    ✅ 保存しました: {path}',
        '    ✅ 저장됨: {path}', '    ✅ Zapisano: {path}', '    ✅ Salvo: {path}',
        '    ✅ Guardado: {path}', '    ✅ Kaydedildi: {path}'),
    'unknown_format': (
        'Unknown format {format}', 'Неизвестный формат {format}', '未知格式 {format}', '未知格式 {format}',
        'Neznámý formát {format}', 'Format inconnu {format}', 'Unbekanntes Format {format}',
        'Ismeretlen formátum {format}', 'Formato sconosciuto {format}', '不明な形式 {format}',
        '알 수 없는 형식 {format}', 'Nieznany format {format}', 'Formato desconhecido {format}',
        'Formato desconocido {format}', 'Bilinmeyen biçim {format}'),
    'export_error': (
        '    ❌ Error: {e}', '    ❌ Ошибка: {e}', '    ❌ 错误：{e}', '    ❌ 錯誤：{e}',
        '    ❌ Chyba: {e}', '    ❌ Erreur : {e}', '    ❌ Fehler: {e}', '    ❌ Hiba: {e}',
        '    ❌ Errore: {e}', '    ❌ エラー: {e}', '    ❌ 오류: {e}', '    ❌ Błąd: {e}',
        '    ❌ Erro: {e}', '    ❌ Error: {e}', '    ❌ Hata: {e}'),

    # --- sibling-version check & old-version cleanup ---
    'datafiles_read_failed': (
        '    ⚠️ Could not read dataFiles «{name}»: {e}', '    ⚠️ Не удалось прочитать dataFiles «{name}»: {e}',
        '    ⚠️ 读取 dataFiles «{name}» 失败：{e}', '    ⚠️ 讀取 dataFiles «{name}» 失敗：{e}',
        '    ⚠️ Nelze přečíst dataFiles «{name}»: {e}', '    ⚠️ Lecture des dataFiles « {name} » impossible : {e}',
        '    ⚠️ dataFiles «{name}» konnten nicht gelesen werden: {e}', '    ⚠️ A(z) «{name}» dataFiles beolvasása sikertelen: {e}',
        '    ⚠️ Lettura dataFiles «{name}» fallita: {e}', '    ⚠️ dataFiles «{name}» の読み取りに失敗: {e}',
        '    ⚠️ dataFiles «{name}» 읽기 실패: {e}', '    ⚠️ Nie odczytano dataFiles «{name}»: {e}',
        '    ⚠️ Falha ao ler dataFiles «{name}»: {e}', '    ⚠️ Error al leer dataFiles «{name}»: {e}',
        '    ⚠️ dataFiles «{name}» okunamadı: {e}'),
    'versionnumber_read_failed': (
        '    ⚠️ Could not read versionNumber of sibling dataFile «{name}»: {e}',
        '    ⚠️ Не удалось прочитать versionNumber соседнего dataFile «{name}»: {e}',
        '    ⚠️ 读取相邻 dataFile «{name}» 的 versionNumber 失败：{e}',
        '    ⚠️ 讀取相鄰 dataFile «{name}» 的 versionNumber 失敗：{e}',
        '    ⚠️ Nelze přečíst versionNumber sousedního dataFile «{name}»: {e}',
        '    ⚠️ Lecture du versionNumber du dataFile voisin « {name} » impossible : {e}',
        '    ⚠️ versionNumber des benachbarten dataFile «{name}» konnte nicht gelesen werden: {e}',
        '    ⚠️ A szomszéd dataFile «{name}» versionNumber beolvasása sikertelen: {e}',
        '    ⚠️ Lettura del versionNumber del dataFile adiacente «{name}» fallita: {e}',
        '    ⚠️ 隣接 dataFile «{name}» の versionNumber 読み取りに失敗: {e}',
        '    ⚠️ 형제 dataFile «{name}»의 versionNumber 읽기 실패: {e}',
        '    ⚠️ Nie odczytano versionNumber sąsiedniego dataFile «{name}»: {e}',
        '    ⚠️ Falha ao ler versionNumber do dataFile irmão «{name}»: {e}',
        '    ⚠️ Error al leer versionNumber del dataFile hermano «{name}»: {e}',
        '    ⚠️ Kardeş dataFile «{name}» versionNumber okunamadı: {e}'),
    'datafile_index_read_failed': (
        '    ⚠️ Could not read dataFile at index {i} in «{base}»: {e}',
        '    ⚠️ Не удалось прочитать dataFile с индексом {i} в «{base}»: {e}',
        '    ⚠️ 读取 «{base}» 中索引 {i} 的 dataFile 失败：{e}',
        '    ⚠️ 讀取 «{base}» 中索引 {i} 的 dataFile 失敗：{e}',
        '    ⚠️ Nelze přečíst dataFile s indexem {i} v «{base}»: {e}',
        '    ⚠️ Lecture du dataFile d’index {i} dans « {base} » impossible : {e}',
        '    ⚠️ dataFile mit Index {i} in «{base}» konnte nicht gelesen werden: {e}',
        '    ⚠️ A(z) «{base}» {i}. indexű dataFile beolvasása sikertelen: {e}',
        '    ⚠️ Lettura del dataFile con indice {i} in «{base}» fallita: {e}',
        '    ⚠️ «{base}» のインデックス {i} の dataFile 読み取りに失敗: {e}',
        '    ⚠️ «{base}»의 인덱스 {i} dataFile 읽기 실패: {e}',
        '    ⚠️ Nie odczytano dataFile z indeksem {i} w «{base}»: {e}',
        '    ⚠️ Falha ao ler dataFile no índice {i} em «{base}»: {e}',
        '    ⚠️ Error al leer dataFile con índice {i} en «{base}»: {e}',
        '    ⚠️ «{base}» içindeki {i}. indeks dataFile okunamadı: {e}'),

    'sibling_check_failed': (
        '    ⚠️ Could not verify sibling versions «{name}»: {tb}',
        '    ⚠️ Не удалось проверить соседние версии «{name}»: {tb}',
        '    ⚠️ 校验相邻版本 «{name}» 失败：{tb}', '    ⚠️ 驗證相鄰版本 «{name}» 失敗：{tb}',
        '    ⚠️ Nelze ověřit sousední verze «{name}»: {tb}',
        '    ⚠️ Vérification des versions voisines « {name} » impossible : {tb}',
        '    ⚠️ Benachbarte Versionen «{name}» konnten nicht geprüft werden: {tb}',
        '    ⚠️ A szomszéd verziók «{name}» ellenőrzése sikertelen: {tb}',
        '    ⚠️ Verifica delle versioni vicine «{name}» fallita: {tb}',
        '    ⚠️ 隣接バージョン «{name}» の検証に失敗: {tb}',
        '    ⚠️ 형제 버전 «{name}» 검증 실패: {tb}',
        '    ⚠️ Nie zweryfikowano sąsiednich wersji «{name}»: {tb}',
        '    ⚠️ Falha ao verificar versões irmãs «{name}»: {tb}',
        '    ⚠️ Error al verificar versiones hermanas «{name}»: {tb}',
        '    ⚠️ Kardeş sürümler «{name}» doğrulanamadı: {tb}'),
    'stale_file_deleted': (
        '  🗑️ Deleted stale version file {name} (older than kept v{min})',
        '  🗑️ Удалён устаревший файл версии {name} (старше сохраняемой v{min})',
        '  🗑️ 已删除过期版本文件 {name}（早于保留的 v{min}）',
        '  🗑️ 已刪除過期版本檔案 {name}（早於保留的 v{min}）',
        '  🗑️ Smazán zastaralý soubor verze {name} (starší než uchované v{min})',
        '  🗑️ Fichier de version obsolète supprimé : {name} (plus ancien que la v{min} conservée)',
        '  🗑️ Veraltete Version-Datei {name} gelöscht (älter als behaltene v{min})',
        '  🗑️ Elavult verziófájl törölve: {name} (a megtartott v{min} régebbi)',
        '  🗑️ File di versione obsoleto eliminato: {name} (anteriore alla v{min} conservata)',
        '  🗑️ 古くなったバージョンファイル {name} を削除（保持する v{min} より古い）',
        '  🗑️ 오래된 버전 파일 {name} 삭제 (유지되는 v{min}보다 이전)',
        '  🗑️ Usunięto przestarzały plik wersji {name} (starszy niż zachowane v{min})',
        '  🗑️ Arquivo de versão desatualizado excluído: {name} (anterior à v{min} mantida)',
        '  🗑️ Archivo de versión obsoleto eliminado: {name} (anterior a la v{min} conservada)',
        '  🗑️ Eski sürüm dosyası silindi: {name} (korunan v{min}\'ten eski)'),
    'delete_failed': (
        '  ⚠️ Could not delete {name}: {e}', '  ⚠️ Не удалось удалить {name}: {e}',
        '  ⚠️ 删除 {name} 失败：{e}', '  ⚠️ 刪除 {name} 失敗：{e}',
        '  ⚠️ Nelze smazat {name}: {e}', '  ⚠️ Impossible de supprimer {name} : {e}',
        '  ⚠️ {name} konnte nicht gelöscht werden: {e}', '  ⚠️ {name} törlése sikertelen: {e}',
        '  ⚠️ Impossibile eliminare {name}: {e}', '  ⚠️ {name} の削除に失敗: {e}',
        '  ⚠️ {name} 삭제 실패: {e}', '  ⚠️ Nie udało się usunąć {name}: {e}',
        '  ⚠️ Falha ao excluir {name}: {e}', '  ⚠️ Error al eliminar {name}: {e}',
        '  ⚠️ {name} silinemedi: {e}'),
    'stale_dir_deleted': (
        '  🗑️ Deleted stale version folder {name} (older than kept v{min})',
        '  🗑️ Удалена устаревшая папка версии {name} (старше сохраняемой v{min})',
        '  🗑️ 已删除过期版本文件夹 {name}（早于保留的 v{min}）',
        '  🗑️ 已刪除過期版本資料夾 {name}（早於保留的 v{min}）',
        '  🗑️ Smazána zastaralá složka verze {name} (starší než uchovaná v{min})',
        '  🗑️ Dossier de version obsolète supprimé : {name} (plus ancien que la v{min} conservée)',
        '  🗑️ Veralteter Versions-Ordner {name} gelöscht (älter als behaltene v{min})',
        '  🗑️ Elavult verziómappa törölve: {name} (a megtartott v{min} régebbi)',
        '  🗑️ Cartella di versione obsoleta eliminata: {name} (anteriore alla v{min} conservata)',
        '  🗑️ 古くなったバージョンフォルダ {name} を削除（保持する v{min} より古い）',
        '  🗑️ 오래된 버전 폴더 {name} 삭제 (유지되는 v{min}보다 이전)',
        '  🗑️ Usunięto przestarzały folder wersji {name} (starszy niż zachowane v{min})',
        '  🗑️ Pasta de versão desatualizada excluída: {name} (anterior à v{min} mantida)',
        '  🗑️ Carpeta de versión obsoleta eliminada: {name} (anterior a la v{min} conservada)',
        '  🗑️ Eski sürüm klasörü silindi: {name} (korunan v{min}\'ten eski)'),

    # --- folder visit & progress ---
    'skip_nondesign': (
        '  Skipping non-design file', '  Пропуск не-дизайн файла', '  跳过非设计文件', '  跳過非設計檔案',
        '  Přeskakuji nesignální soubor', '  Ignoraison du fichier hors-conception',
        '  Nicht-Design-Datei wird übersprungen', '  Nem-dizájn fájl kihagyása',
        '  Salto del file non-di-progetto', '  デザイン以外のファイルをスキップ',
        '  디자인 이외의 파일 건너뜀', '  Pomijanie pliku inne niż projektowy',
        '  Ignorando arquivo não de projeto', '  Omitiendo archivo que no es de diseño',
        '  Tasarım olmayan dosya atlanıyor'),
    'no_hidden_bodies': (
        '{name} v{v}: no hidden bodies, no extra export needed',
        '{name} v{v}: скрытых тел нет, дополнительный экспорт не нужен',
        '{name} v{v}：没有隐藏实体，无需额外导出',
        '{name} v{v}：沒有隱藏實體，無需額外匯出',
        '{name} v{v}: žádná skrytá tělesa, zvláštní export není potřeba',
        '{name} v{v} : aucun corps caché, export supplémentaire inutile',
        '{name} v{v}: keine verborgenen Körper, zusätzlicher Export nicht nötig',
        '{name} v{v}: nincs rejtett test, külön export nem szükséges',
        '{name} v{v}: nessun corpo nascosto, export extra non necessario',
        '{name} v{v}: 非表示のボディなし、追加エクスポートは不要',
        '{name} v{v}: 숨김 바디 없음, 추가 내보내기 불필요',
        '{name} v{v}: brak ukrytych brył, dodatkowy eksport niepotrzebny',
        '{name} v{v}: nenhum corpo oculto, exportação extra desnecessária',
        '{name} v{v}: no hay cuerpos ocultos, no hace falta exportación extra',
        '{name} v{v}: gizli cisim yok, ek dışa aktarma gerekmiyor'),
    'visit_folder_log': (
        '📁 Visiting folder {fp}', '📁 Обход папки {fp}', '📁 遍历文件夹 {fp}', '📁 遍历資料夾 {fp}',
        '📁 Projíchu složce {fp}', '📁 Parcours du dossier {fp}', '📁 Ordner {fp} wird durchsucht',
        '📁 Mappa látogatása: {fp}', '📁 Visita cartella {fp}', '📁 フォルダ {fp} を走査',
        '📁 폴더 {fp} 순회 중', '📁 Odwiedzanie folderu {fp}', '📁 Visitando pasta {fp}',
        '📁 Recorriendo carpeta {fp}', '📁 Klasör inceleniyor: {fp}'),
    'processing_files': (
        '  Processing {total} files', '  Обработка {total} файлов', '  处理 {total} 个文件',
        '  處理 {total} 個檔案', '  Zpracovávám {total} souborů', '  Traitement de {total} fichiers',
        '  Verarbeite {total} Dateien', '  {total} fájl feldolgozása',
        '  Elaborazione di {total} file', '  {total} ファイルを処理中',
        '  파일 {total}개 처리 중', '  Przetwarzanie {total} plików',
        '  Processando {total} arquivos', '  Procesando {total} archivos',
        '  {total} dosya işleniyor'),
    'progress_log': (
        '  Progress: {i}/{total}', '  Прогресс: {i}/{total}', '  进度：{i}/{total}',
        '  進度：{i}/{total}', '  Průběh: {i}/{total}', '  Progression : {i}/{total}',
        '  Fortschritt: {i}/{total}', '  Haladás: {i}/{total}', '  Avanzamento: {i}/{total}',
        '  進捗: {i}/{total}', '  진행: {i}/{total}', '  Postęp: {i}/{total}',
        '  Progresso: {i}/{total}', '  Progreso: {i}/{total}', '  İlerleme: {i}/{total}'),

    'file_index_error': (
        '  ❌ Could not get file at index {i}: {e}', '  ❌ Не удалось получить файл с индексом {i}: {e}',
        '  ❌ 获取索引 {i} 的文件失败：{e}', '  ❌ 取得索引 {i} 的檔案失敗：{e}',
        '  ❌ Nelze získat soubor s indexem {i}: {e}', '  ❌ Impossible d’obtenir le fichier d’index {i} : {e}',
        '  ❌ Datei mit Index {i} konnte nicht abgerufen werden: {e}',
        '  ❌ A(z) {i}. indexű fájl lekérése sikertelen: {e}',
        '  ❌ Impossibile ottenere il file con indice {i}: {e}',
        '  ❌ インデックス {i} のファイル取得に失敗: {e}',
        '  ❌ 인덱스 {i}의 파일을 가져올 수 없음: {e}',
        '  ❌ Nie udało się pobrać pliku z indeksem {i}: {e}',
        '  ❌ Falha ao obter arquivo no índice {i}: {e}',
        '  ❌ Error al obtener archivo con índice {i}: {e}',
        '  ❌ {i}. indeks dosyası alınamadı: {e}'),
    'file_process_error': (
        '  ❌ Error processing {name}: {e}', '  ❌ Ошибка при обработке {name}: {e}',
        '  ❌ 处理 {name} 时出错：{e}', '  ❌ 處理 {name} 時發生錯誤：{e}',
        '  ❌ Chyba při zpracování {name}: {e}', '  ❌ Erreur lors du traitement de {name} : {e}',
        '  ❌ Fehler bei der Verarbeitung von {name}: {e}', '  ❌ {name} feldolgozása közbeni hiba: {e}',
        '  ❌ Errore durante l’elaborazione di {name}: {e}', '  ❌ {name} の処理中にエラー: {e}',
        '  ❌ {name} 처리 중 오류: {e}', '  ❌ Błąd podczas przetwarzania {name}: {e}',
        '  ❌ Erro ao processar {name}: {e}', '  ❌ Error al procesar {name}: {e}',
        '  ❌ {name} işlenirken hata: {e}'),
    'cleanup_skipped_siblings': (
        '  ⚠️ Old-version cleanup skipped for {name}: could not verify sibling versions in «{fp}»',
        '  ⚠️ Очистка старых версий пропущена для {name}: не удалось проверить соседние версии в «{fp}»',
        '  ⚠️ {name} 的旧版本清理已跳过：无法校验 «{fp}» 中的相邻版本',
        '  ⚠️ {name} 的舊版本清理已跳過：無法驗證 «{fp}» 中的相鄰版本',
        '  ⚠️ Čištění starých verzí pro {name} přeskočeno: sousední verze v «{fp}» nebylo možno ověřit',
        '  ⚠️ Nettoyage des anciennes versions de {name} ignoré : versions voisines de « {fp} » non vérifiables',
        '  ⚠️ Alte-Version-Bereinigung für {name} übersprungen: benachbarte Versionen in «{fp}» nicht prüfbar',
        '  ⚠️ {name} régi verzióinak törlése kihagyva: a szomszéd verziók «{fp}» mappában nem ellenőrizhetők',
        '  ⚠️ Pulizia versioni precedenti di {name} saltata: versioni vicine in «{fp}» non verificabili',
        '  ⚠️ {name} の旧バージョン整理をスキップ: «{fp}» 内の隣接バージョンを検証できません',
        '  ⚠️ {name}의 구버전 정리 건너뜀: «{fp}»의 형제 버전을 검증할 수 없음',
        '  ⚠️ Czyszczenie starych wersji dla {name} pominięto: nie zweryfikowano sąsiednich wersji w «{fp}»',
        '  ⚠️ Limpeza de versões antigas de {name} ignorada: versões irmãs em «{fp}» não verificáveis',
        '  ⚠️ Limpieza de versiones antiguas de {name} omitida: no se pudieron verificar las hermanas en «{fp}»',
        '  ⚠️ {name} için eski sürüm temizliği atlandı: «{fp}» içindeki kardeş sürümler doğrulanamadı'),
    'cleanup_failed': (
        '  ⚠️ Old-version cleanup failed for {name}: {e}', '  ⚠️ Очистка старых версий не удалась для {name}: {e}',
        '  ⚠️ {name} 的旧版本清理失败：{e}', '  ⚠️ {name} 的舊版本清理失敗：{e}',
        '  ⚠️ Čištění starých verzí pro {name} selhalo: {e}',
        '  ⚠️ Échec du nettoyage des anciennes versions de {name} : {e}',
        '  ⚠️ Bereinigung alter Versionen für {name} fehlgeschlagen: {e}',
        '  ⚠️ {name} régi verzióinak törlése sikertelen: {e}',
        '  ⚠️ Pulizia delle versioni precedenti di {name} fallita: {e}',
        '  ⚠️ {name} の旧バージョン整理に失敗: {e}',
        '  ⚠️ {name}의 구버전 정리 실패: {e}',
        '  ⚠️ Czyszczenie starych wersji dla {name} nie powiodło się: {e}',
        '  ⚠️ Limpeza de versões antigas de {name} falhou: {e}',
        '  ⚠️ Limpieza de versiones antiguas de {name} falló: {e}',
        '  ⚠️ {name} eski sürüm temizliği başarısız: {e}'),
    'folder_done': (
        '  ✅ Done: {total} files', '  ✅ Готово: {total} файлов', '  ✅ 完成：{total} 个文件',
        '  ✅ 完成：{total} 個檔案', '  ✅ Hotovo: {total} souborů', '  ✅ Terminé : {total} fichiers',
        '  ✅ Fertig: {total} Dateien', '  ✅ Kész: {total} fájl', '  ✅ Fatto: {total} file',
        '  ✅ 完了: {total} ファイル', '  ✅ 완료: 파일 {total}개', '  ✅ Gotowe: {total} plików',
        '  ✅ Concluído: {total} arquivos', '  ✅ Listo: {total} archivos', '  ✅ Tamamlandı: {total} dosya'),

    'critical_folder': (
        '  ❌❌❌ CRITICAL: could not access «{name}»: {e}',
        '  ❌❌❌ КРИТИЧНО: не удалось получить доступ к «{name}»: {e}',
        '  ❌❌❌ 关键错误：无法访问 «{name}»：{e}', '  ❌❌❌ 關鍵錯誤：無法存取 «{name}»：{e}',
        '  ❌❌❌ KRITICKÉ: nelze získat přístup k «{name}»: {e}',
        '  ❌❌❌ CRITIQUE : impossible d’accéder à « {name} » : {e}',
        '  ❌❌❌ KRITISCH: Kein Zugriff auf «{name}»: {e}',
        '  ❌❌❌ KRITIKUS: hozzáférés sikertelen: «{name}»: {e}',
        '  ❌❌❌ CRITICO: impossibile accedere a «{name}»: {e}',
        '  ❌❌❌ 重要: «{name}» にアクセスできません: {e}',
        '  ❌❌❌ 치명적: «{name}»에 접근할 수 없음: {e}',
        '  ❌❌❌ krytyczne: brak dostępu do «{name}»: {e}',
        '  ❌❌❌ crítico: sem acesso a «{name}»: {e}',
        '  ❌❌❌ crítico: sin acceso a «{name}»: {e}',
        '  ❌❌❌ kritik: «{name}» erişilemiyor: {e}'),
    'all_files_skipped': (
        '  ⚠️ ALL FILES IN THIS FOLDER ARE SKIPPED!', '  ⚠️ ВСЕ ФАЙЛЫ В ЭТОЙ ПАПКЕ ПРОПУЩЕНЫ!',
        '  ⚠️ 此文件夹中的所有文件均被跳过！', '  ⚠️ 此資料夾中的所有檔案均被跳過！',
        '  ⚠️ VŠECHNY SOUBORY V TÉTO SLOŽCE JSOU PŘESKOČENY!',
        '  ⚠️ TOUS LES FICHIERS DE CE DOSSIER SONT IGNORÉS !',
        '  ⚠️ ALLE DATEIEN IN DIESEM ORDNER WERDEN ÜBERSPRUNGEN!',
        '  ⚠️ A MAPPA ÖSSZES fájlJA KI VAN HAGYVA!',
        '  ⚠️ TUTTI I FILE DI QUESTA CARTELLA SONO SALTATI!',
        '  ⚠️ このフォルダ内のすべてのファイルがスキップされました！',
        '  ⚠️ 이 폴더의 모든 파일이 건너뛰어집니다!',
        '  ⚠️ WSZYSTKIE PLIKI W TYM FOLDERZIE POMINIĘTE!',
        '  ⚠️ TODOS OS ARQUIVOS DESTA PASTA FORAM IGNORADOS!',
        '  ⚠️ ¡TODOS LOS ARCHIVOS DE ESTA CARPETA SON OMITIDOS!',
        '  ⚠️ BU KLASÖRDEKİ TÜM DOSYALAR ATLANDI!'),
    # --- orphan check ---
    'orphan_check_header': (
        '🧹 ORPHAN CHECK (backup artifacts without a cloud counterpart):',
        '🧹 ПРОВЕРКА СИРОТ (артефакты бэкапа без двойника в облаке):',
        '🧹 孤儿检查（云端没有对应项的备份产物）：', '🧹 孤兒檢查（雲端沒有對應項的備份產物）：',
        '🧹 KONTROLA SIROTKŮ (artefakty zálohy bez protějšku v cloudu):',
        '🧹 VÉRIFICATION DES ORPHELINS (artefacts de sauvegarde sans équivalent dans le cloud) :',
        '🧹 Waisen-Prüfung (Backup-Artefakte ohne Cloud-Gegenstück):',
        '🧹 Árva ellenőrzés (felhőpár nélküli backup-artefaktok):',
        '🧹 Controllo orfani (artefatti del backup senza corrispondente nel cloud):',
        '🧹 孤立チェック（クラウドに対応するもののないバックアップ成果物）：',
        '🧹 고아 확인 (클라우드에 대응물이 없는 백업 산출물):',
        '🧹 KONTROLA SIEROT (artefakty kopii bez odpowiednika w chmurze):',
        '🧹 VERIFICAÇÃO DE ÓRFÃOS (artefatos do backup sem par na nuvem):',
        '🧹 CONTROL DE HUÉRFANOS (artefactos de la copia sin equivalente en la nube):',
        '🧹 YETİM KONTROLÜ (bulutta karşılığı olmayan yedeğe ait artefaktlar):'),

    'orphan_found_header': (
        '   ⚠️ Orphans: {n} file(s), {m} version folder(s) — a model was deleted/renamed in Fusion,'\
        ' or an old version this run does not produce:',
        '   ⚠️ Сирот: {n} файл(ов), {m} папок версий —'\
        ' модель удалена/переименована в Fusion, либо старая версия, которую этот прогон не создаёт:',
        '   ⚠️ 孤儿：{n} 个文件、{m} 个版本文件夹 — 模型已在 Fusion 中删除/重命名，'\
        '或本次运行不再产生的旧版本：',
        '   ⚠️ 孤兒：{n} 個檔案、{m} 個版本資料夾 — 模型已在 Fusion 中刪除/重新命名，'\
        '或本次執行不再產生的舊版本：',
        '   ⚠️ Sirotků: {n} soubor(ů), {m} složek verzí — model byl v Fusion smazán/přejmenován,'\
        ' nebo jde o starší verzi, kterou tento běh nevytváří:',
        '   ⚠️ Orphelins : {n} fichier(s), {m} dossiers de versions — un modèle a été supprimé/'\
        'renommé dans Fusion, ou une ancienne version que cette exécution ne produit pas :',
        '   ⚠️ Waisen: {n} Datei(en), {m} Versions-Ordner — ein Modell wurde in Fusion gelöscht/'\
        'umbenannt, oder eine ältere Version, die dieser Lauf nicht erzeugt:',
        '   ⚠️ Árva: {n} fájl, {m} verziómappa — a modellt Fusionben törölték/átnevezték,'\
        ' vagy régi verzió, amelyet ez a futás nem hoz létre:',
        '   ⚠️ Orfani: {n} file, {m} cartelle di versioni — un modello è stato eliminato/'\
        'rinominato in Fusion, oppure una versione precedente che questa esecuzione non produce:',
        '   ⚠️ 孤立：{n} ファイル、{m} のバージョンフォルダ — Fusion でモデルが削除/リネームされた、'\
        'またはこの実行で作られない古いバージョン：',
        '   ⚠️ 고아: 파일 {n}개, 버전 폴더 {m}개 — Fusion에서 모델이 삭제/이름 변경되었거나,'\
        ' 이번 실행에서 생성되지 않는 이전 버전:',
        '   ⚠️ Sierot: {n} plik(ów), {m} folderów wersji — model usunięto/zmieniono nazwę w Fusion,'\
        ' lub to starsza wersja, której ten przebieg nie tworzy:',
        '   ⚠️ Órfãos: {n} arquivo(s), {m} pastas de versões — um modelo foi excluído/'\
        'renomeado no Fusion, ou uma versão antiga que esta execução não produz:',
        '   ⚠️ Huérfanos: {n} archivo(s), {m} carpetas de versiones — un modelo se eliminó/'\
        'renombró en Fusion, o una versión antigua que esta ejecución no produce:',
        '   ⚠️ Yetim: {n} dosya, {m} sürüm klasörü — model Fusion\'da silindi/yeniden adlandırıldı'\
        ' veya bu çalıştırmada oluşmayan eski bir sürüm:'),
    'orphan_more': (
        '   ... and {n} more', '   ... и ещё {n}', '   ... 还有 {n} 个', '   ... 還有 {n} 個',
        '   ... a dalších {n}', '   ... et {n} de plus', '   ... und {n} weitere',
        '   ... és még {n}', '   ... e altri {n}', '   ... ほか {n} 件',
        '   ... {n}개 더', '   ... i następne {n}', '   ... e mais {n}',
        '   ... y {n} más', '   ... ve {n} tane daha'),

    'orphan_tracking_off': (
        '   🧹 Orphan tracking is off.', '   🧹 Отслеживание сирот выключено.',
        '   🧹 孤儿跟踪已关闭。', '   🧹 孤兒追蹤已關閉。',
        '   🧹 Sledování sirotků je vypnuto.', '   🧹 Suivi des orphelins désactivé.',
        '   🧹 Waisen-Verfolgung ist aus.', '   🧹 Árva követése kikapcsolva.',
        '   🧹 Tracciamento orfani disattivato.', '   🧹 孤立チェックはオフです。',
        '   🧹 고아 추적이 꺼져 있습니다.', '   🧹 Śledzenie sierot wyłączone.',
        '   🧹 Rastreamento de órfãos desativado.', '   🧹 Rastreo de huérfanos desactivado.',
        '   🧹 Yetim izleme kapalı.'),
    'no_orphans': (
        '   ✅ No orphans found.', '   ✅ Сирот не найдено.', '   ✅ 未发现孤儿。', '   ✅ 未發現孤兒。',
        '   ✅ Nebyly nalezeny žádní sirotci.', '   ✅ Aucun orphelin trouvé.',
        '   ✅ Keine Waisen gefunden.', '   ✅ Nem található árva.',
        '   ✅ Nessun orfano trovato.', '   ✅ 孤立は見つかりませんでした。',
        '   ✅ 고아를 찾지 못했습니다.', '   ✅ Nie znaleziono sierotów.',
        '   ✅ Nenhum órfão encontrado.', '   ✅ No se encontraron huérfanos.',
        '   ✅ Yetim bulunamadı.'),
    # --- verify_export report ---
    'verify_header': (
        '🔍 VERIFYING EXPORT INTEGRITY...', '🔍 ПРОВЕРКА ЦЕЛОСТНОСТИ ЭКСПОРТА...',
        '🔍 校验导出完整性...', '🔍 驗證匯出完整性...',
        '🔍 KONTROLA CELISTVOSTI EXPORTU...', '🔍 VÉRIFICATION DE L’INTÉGRITÉ DE L’EXPORT...',
        '🔍 PRÜFUNG DER EXPORT-VOLLSTÄNDIGKEIT...', '🔍 AZ EXPORT ÉPSÉGÉNEK ELLENŐRZÉSE...',
        '🔍 VERIFICA DELL’INTEGRITÀ DELL’EXPORT...', '🔍 エクスポートの完全性を検証中...',
        '🔍 내보내기 무결성 검증 중...', '🔍 WERYFIKACJA SPÓJNOŚCI EKSPORTU...',
        '🔍 VERIFICANDO A INTEGRIDADE DA EXPORTAÇÃO...',
        '🔍 VERIFICANDO LA INTEGRIDAD DE LA EXPORTACIÓN...',
        '🔍 DIŞA AKTARMA BÜTÜNLÜĞÜ DOĞRULANIYOR...'),
    'results_header': (
        '📊 RESULTS:', '📊 ИТОГИ:', '📊 结果：', '📊 結果：',
        '📊 VÝSLEDKY:', '📊 RÉSULTATS :', '📊 ERGEBNISSE:', '📊 EREDMÉNYEK:',
        '📊 RISULTATI:', '📊 結果:', '📊 결과:', '📊 WYNIKI:',
        '📊 RESULTADOS:', '📊 RESULTADOS:', '📊 SONUÇLAR:'),
    'expected_label': (
        '   Expected: {n}', '   Ожидалось: {n}', '   预期：{n}', '   預期：{n}',
        '   Očekáváno: {n}', '   Attendu : {n}', '   Erwartet: {n}', '   Várt: {n}',
        '   Previsto: {n}', '   期待値: {n}', '   예상: {n}개', '   Oczekiwano: {n}',
        '   Esperado: {n}', '   Esperado: {n}', '   Beklenen: {n}'),
    'processed_label': (
        '   Processed: {n}', '   Обработано: {n}', '   已处理：{n}', '   已處理：{n}',
        '   Zpracováno: {n}', '   Traité : {n}', '   Verarbeitet: {n}', '   Feldolgozva: {n}',
        '   Elaborati: {n}', '   処理済み: {n}', '   처리됨: {n}개', '   Przetworzono: {n}',
        '   Processados: {n}', '   Procesados: {n}', '   İşlenen: {n}'),
    'skipped_label': (
        '   Skipped: {n}', '   Пропущено: {n}', '   跳过：{n}', '   跳過：{n}',
        '   Přeskočeno: {n}', '   Ignoré : {n}', '   Übersprungen: {n}', '   Kihagyva: {n}',
        '   Saltati: {n}', '   スキップ: {n}', '   건너뜀: {n}개', '   Pominięto: {n}',
        '   Ignorados: {n}', '   Omitidos: {n}', '   Atlanan: {n}'),

    'count_note': (
        '   Note: {n} file(s) were processed after an access warning during the prescan.',
        '   Примечание: {n} файл(ов) обработано после предупреждения доступа при предскане.',
        '   注意：预扫描出现访问警告后又处理了 {n} 个文件。',
        '   注意：預掃描出現存取警告後又處理了 {n} 個檔案。',
        '   Poznámka: {n} soubor(ů) bylo zpracováno po varování přístupu při předběžné kontrole.',
        '   Note : {n} fichier(s) ont été traités après un avertissement d’accès lors du pré-scan.',
        '   Hinweis: {n} Datei(en) nach Zugrifffwarnung beim Vorscan verarbeitet.',
        '   Megjegyzés: {n} fájlfeldolgozás történt az előzetes ellenőrzés hozzáférési figyelmeztetése után.',
        '   Nota: {n} file processati dopo un avviso di accesso durante il prescan.',
        '   注: 事前スキャン時のアクセス警告後も {n} ファイルを処理しました。',
        '   참고: 사전 스캔의 접근 경고 이후 파일 {n}개가 더 처리되었습니다.',
        '   Uwaga: {n} plik(ów) przetworzono po ostrzeżeniu dostępu przy wstępnym skanie.',
        '   Nota: {n} arquivo(s) processados após aviso de acesso na pré-verificação.',
        '   Nota: {n} archivo(s) procesados tras un aviso de acceso en el preanálisis.',
        '   Not: ön taramadaki erişim uyarısından sonra {n} dosya daha işlendi.'),
    'exported_label': (
        '   Exported: {n}', '   Экспортировано: {n}', '   已导出：{n}', '   已匯出：{n}',
        '   Exportováno: {n}', '   Exportés : {n}', '   Exportiert: {n}', '   Exportálva: {n}',
        '   Esportati: {n}', '   エクスポート済み: {n}', '   내보냄: {n}개', '   Wyeksportowano: {n}',
        '   Exportados: {n}', '   Exportados: {n}', '   Dışa aktarılan: {n}'),
    'errors_label': (
        '   Errors: {n}', '   Ошибок: {n}', '   错误：{n}', '   錯誤：{n}',
        '   Chyb: {n}', '   Erreurs : {n}', '   Fehler: {n}', '   Hibák: {n}',
        '   Errori: {n}', '   エラー: {n}', '   오류: {n}개', '   Błędów: {n}',
        '   Erros: {n}', '   Errores: {n}', '   Hata: {n}'),
    'errors_warning_header': (
        '⚠️⚠️⚠️ WARNING: ERRORS FOUND!', '⚠️⚠️⚠️ ВНИМАНИЕ: ОБНАРУЖЕНЫ ОШИБКИ!',
        '⚠️⚠️⚠️ 注意：发现错误！', '⚠️⚠️⚠️ 注意：發現錯誤！',
        '⚠️⚠️⚠️ POZOR: NALEZENY CHYBY!', '⚠️⚠️⚠️ ATTENTION : ERREURS DÉTECTÉES !',
        '⚠️⚠️⚠️ ACHTUNG: FEHLER GEFUNDEN!', '⚠️⚠️⚠️ FIGYELEM: HIBÁK TALÁLVA!',
        '⚠️⚠️⚠️ ATTENZIONE: ERRORI TROVATI!', '⚠️⚠️⚠️ 警告: エラーを検出！',
        '⚠️⚠️⚠️ 경고: 오류 발견!', '⚠️⚠️⚠️ UWAGA: ZNALEZIONE BŁĘDY!',
        '⚠️⚠️⚠️ ATENÇÃO: ERROS ENCONTRADOS!', '⚠️⚠️⚠️ ATENCIÓN: ¡ERRORES ENCONTRADOS!',
        '⚠️⚠️⚠️ DİKKAT: HATALAR BULUNDU!'),
    'prescan_warnings_header': (
        '📋 PRESCAN WARNINGS:', '📋 ПРЕДУПРЕЖДЕНИЯ ПРЕДСКАНА:', '📋 预扫描警告：', '📋 預掃描警告：',
        '📋 VAROVÁNÍ PŘEDBĚŽNÉ KONTROLY:', '📋 AVERTISSEMENTS DU PRÉ-SCAN :',
        '📋 VORSCAN-WARNUNGEN:', '📋 ELŐZETES ELLENŐRZÉS FIGYELMEZTETÉSEI:',
        '📋 AVVISI DEL PRESCAN:', '📋 事前スキャンの警告:', '📋 사전 스캔 경고:',
        '📋 OSTRZEŻENIA WSTĘPNEGO SKANU:', '📋 AVISOS DA PRÉ-VERIFICAÇÃO:',
        '📋 ADVERTENCIAS DEL PREANÁLISIS:', '📋 ÖN TARAMA UYARILARI:'),

    'skipped_folders_header': (
        '📁 WHOLE FOLDERS SKIPPED:', '📁 ПРОПУЩЕНЫ ЦЕЛЫЕ ПАПКИ:', '📁 跳过了整个文件夹：', '📁 跳過了整個資料夾：',
        '📁 PŘESKOČENY CELÉ SLOŽKY:', '📁 DOSSIERS ENTIERS IGNORÉS :',
        '📁 GANZE ORDNER ÜBERSPRUNGEN:', '📁 KIHAGYOTT MAPPÁK:',
        '📁 CARTELLE INTERE SALTATE:', '📁 フォルダ丸ごとスキップ:',
        '📁 폴더 전체 건너뜀:', '📁 POMINIĘTE CAŁE FOLDERY:',
        '📁 PASTAS INTEIRAS IGNORADAS:', '📁 CARPETAS COMPLETAS OMITIDAS:',
        '📁 TÜM KLASÖRLER ATLANDI:'),
    'skipped_files_header': (
        '📄 SKIPPED FILES ({n}):', '📄 ПРОПУЩЕННЫЕ ФАЙЛЫ ({n}):', '📄 跳过的文件（{n}）：', '📄 跳過的檔案（{n}）：',
        '📄 PŘESKOČENÉ SOUBORY ({n}):', '📄 FICHIERS IGNORÉS ({n}) :',
        '📄 ÜBERSPRUNGENE DATEIEN ({n}):', '📄 KIHAGYOTT FÁJLOK ({n}):',
        '📄 FILE SALTATI ({n}):', '📄 スキップされたファイル ({n}):',
        '📄 건너뛴 파일 ({n}개):', '📄 POMINIĘTE PLIKI ({n}):',
        '📄 ARQUIVOS IGNORADOS ({n}):', '📄 ARCHIVOS OMITIDOS ({n}):',
        '📄 ATLANAN DOSYALAR ({n}):'),
    'incomplete_backup': (
        '🚨 The backup is INCOMPLETE! Do NOT delete the old copy!',
        '🚨 Резервная копия НЕПОЛНАЯ! НЕ удаляй старую копию!',
        '🚨 备份不完整！不要删除旧副本！', '🚨 備份不完整！不要刪除舊複本！',
        '🚨 Záloha NEKOMPLETNÍ! nemaž starou kopii!',
        '🚨 La sauvegarde est INCOMPLÈTE ! Ne supprime pas l’ancienne copie !',
        '🚨 Das Backup ist UNVOLLSTÄNDIG! Lösche die alte Kopie NICHT!',
        '🚨 A mentés KORÁMKLETLEN! Ne töröld a régi másolatot!',
        '🚨 Il backup è INCOMPLETO! Non eliminare la vecchia copia!',
        '🚨 バックアップは不完全！古いコピーを消さないで！',
        '🚨 백업이 불완전합니다! 오래된 사본을 삭제하지 마세요!',
        '🚨 Kopia NIEKOMPLETNA! Nie usuwaj starej kopii!',
        '🚨 O cópia está INCOMPLETA! NÃO exclua a cópia antiga!',
        '🚨 ¡La copia está INCOMPLETA! No borres la copia antigua!',
        '🚨 Yedek EKSIK! Eski kopyayı SİLME!'),
    'check_skipped': (
        '🚨 Check the skipped items in Fusion 360 and run again.',
        '🚨 Проверь пропущенные элементы в Fusion 360 и запусти снова.',
        '🚨 检查 Fusion 360 中被跳过的项并重新运行。', '🚨 檢查 Fusion 360 中被跳過的項並重新執行。',
        '🚨 Zkontroluj přeskočené položky ve Fusion 360 a spusť znovu.',
        '🚨 Vérifie les éléments ignorés dans Fusion 360 et relance.',
        '🚨 Prüfe die übersprungenen Elemente in Fusion 360 und starte erneut.',
        '🚨 Ellenőrizd a kihagyott elemeket a Fusion 360-ban, futtasd újra.',
        '🚨 Controlla gli elementi saltati in Fusion 360 ed esegui di nuovo.',
        '🚨 Fusion 360 でスキップされた項目を確認し、再実行してください。',
        '🚨 Fusion 360에서 건너뛴 항목을 확인하고 다시 실행하세요.',
        '🚨 Sprawdź pominięte elementy w Fusion 360 i uruchom ponownie.',
        '🚨 Verifique os itens ignorados no Fusion 360 e execute novamente.',
        '🚨 Revisa los elementos omitidos en Fusion 360 y ejecuta de nuevo.',
        '🚨 Fusion 360’ta atlanan öğeleri kontrol et ve yeniden çalıştır.'),

    'prescan_note_ok': (
        'ℹ️ The prescan gave an approximate count, but the export finished without skips or errors.',
        'ℹ️ Предскан дал примерный счёт, но экспорт прошёл без пропусков и ошибок.',
        'ℹ️ 预扫描给出的是近似计数，但导出没有跳过或错误。',
        'ℹ️ 預掃描給出的是近似計數，但匯出沒有跳過或錯誤。',
        'ℹ️ Předběžná kontrola dala přibližný počet, ale export proběhl bez přeskočení a chyb.',
        'ℹ️ Le pré-scan a donné un comptage approximatif, mais l’export s’est terminé sans ignorations ni erreurs.',
        'ℹ️ Der Vorscan ergab eine ungefähre Zahl, doch der Export lief ohne Überspringungen oder Fehler.',
        'ℹ️ Az előzetes ellenőrzés közelítést adott, de az export kihagyások és hibák nélkül lezárult.',
        'ℹ️ Il prescan ha dato un conteggio approssimativo, ma l’export è terminato senza salti né errori.',
        'ℹ️ 事前スキャンは概算カウントでしたが、エクスポートはスキップもエラーもなしで完了しました。',
        'ℹ️ 사전 스캔은 근사값을 주었지만 내보내가 건너뜀도 오류도 없이 완료되었습니다.',
        'ℹ️ Wstępny skan dał przybliżoną liczebność, ale eksport przebiegł bez pominięć i błędów.',
        'ℹ️ A pré-verificação deu uma contagem aproximada, mas a exportação terminou sem ignorados nem erros.',
        'ℹ️ El preanálisis dio una cifra aproximada, pero la exportación terminó sin omisiones ni errores.',
        'ℹ️ Ön tarama yaklaşık bir sayı verdi, ama dışa aktarma atlama ve hatasız tamamlandı.'),
    'all_done_header': (
        '✅✅✅ ALL FILES PROCESSED SUCCESSFULLY!', '✅✅✅ ВСЕ ФАЙЛЫ ОБРАБОТАНЫ УСПЕШНО!',
        '✅✅✅ 所有文件均处理成功！', '✅✅✅ 所有檔案均處理成功！',
        '✅✅✅ VŠECHNY SOUBORY ZPRACOVÁNY ÚSPĚŠNĚ!', '✅✅✅ TOUS LES FICHIERS ONT ÉTÉ TRAITÉS AVEC SUCCÈS !',
        '✅✅✅ ALLE DATEIEN ERFOLGREICH VERARBEITET!', '✅✅✅ MINDEN FÁJL SIKERESEN FELDOLGOZVA!',
        '✅✅✅ TUTTI I FILE ELABORATI con successo!', '✅✅✅ すべてのファイルの処理に成功！',
        '✅✅✅ 모든 파일 처리 성공!', '✅✅✅ WSZYSTKIE PLIKI PRZETWORZONE POMYŚLNIE!',
        '✅✅✅ TODOS OS ARQUIVOS PROCESSADOS com sucesso!',
        '✅✅✅ ¡TODOS LOS ARCHIVOS PROCESADOS con éxito!',
        '✅✅✅ TÜM DOSYALAR BAŞARIYLA İŞLENDİ!'),
    'backup_complete': (
        '✅ The backup is COMPLETE!', '✅ Резервная копия ПОЛНАЯ!', '✅ 备份完整！', '✅ 備份完整！',
        '✅ Záloha je KOMPLETNÍ!', '✅ La sauvegarde est COMPLÈTE !',
        '✅ Das Backup ist VOLLSTÄNDIG!', '✅ A mentés TELEES!',
        '✅ Il backup è COMPLETO!', '✅ バックアップは完全！',
        '✅ 백업이 완전합니다!', '✅ Kopia jest KOMPLETNA!',
        '✅ A cópia está COMPLETA!', '✅ ¡La copia está COMPLETA!',
        '✅ Yedek TAMAM!'),

    # --- main() progress ---
    'fatal_run_error': (
        '❌ Fatal error: {e}', '❌ Фатальная ошибка: {e}', '❌ 致命错误: {e}', '❌ 致命錯誤: {e}',
        '❌ Fatální chyba: {e}', '❌ Erreur fatale : {e}', '❌ Fataler Fehler: {e}',
        '❌ Kritikus hiba: {e}', '❌ Errore fatale: {e}', '❌ 致命エラー: {e}',
        '❌ 치명적 오류: {e}', '❌ Błąd krytyczny: {e}', '❌ Erro fatal: {e}',
        '❌ Error fatal: {e}', '❌ Ölümcül hata: {e}'),
    'counting_files': (
        '📊 Counting files...', '📊 Подсчёт файлов...', '📊 正在计数文件...', '📊 計數檔案中...',
        '📊 Počítám soubory...', '📊 Comptage des fichiers...', '📊 Dateien werden gezählt...',
        '📊 Fájlok számlálása...', '📊 Conteggio dei file...', '📊 ファイルをカウント中...',
        '📊 파일 개수 세는 중...', '📊 Zliczanie plików...', '📊 Contando arquivos...',
        '📊 Contando archivos...', '📊 Dosyalar sayılıyor...'),
    'total_files': (
        '📊 Total files: {n}', '📊 Всего файлов: {n}', '📊 文件总数：{n}', '📊 檔案總數：{n}',
        '📊 Celkem souborů: {n}', '📊 Total de fichiers : {n}', '📊 Dateien insgesamt: {n}',
        '📊 Összes fájl: {n}', '📊 Totale file: {n}', '📊 合計ファイル数: {n}',
        '📊 전체 파일: {n}개', '📊 Łącznie plików: {n}', '📊 Total de arquivos: {n}',
        '📊 Total de archivos: {n}', '📊 Toplam dosya: {n}'),
    'new_cache': (
        '📦 Creating a new cache', '📦 Создание нового кэша', '📦 创建新缓存', '📦 建立新快取',
        '📦 Vytvářím novou cache', '📦 Création d’un nouveau cache', '📦 Neuer Cache wird erstellt',
        '📦 Új cache létrehozása', '📦 Creazione di una nuova cache', '📦 新しいキャッシュを作成',
        '📦 새 캐시 생성', '📦 Tworzenie nowej pamięci cache', '📦 Criando nova cache',
        '📦 Creando nueva caché', '📦 Yeni önbellek oluşturuluyor'),
    'cache_kept': (
        '🔍 Cache has {n} of ~{total} — cache left enabled',
        '🔍 В кэше {n} из ~{total} — кэш оставлен включённым',
        '🔍 缓存中有 {n}/~{total} — 缓存保持启用', '🔍 快取中有 {n}/~{total} — 快取保持啟用',
        '🔍 Cache obsahuje {n} z ~{total} — cache ponechána zapnuta',
        '🔍 Le cache contient {n} sur ~{total} — cache laissé activé',
        '🔍 Cache enthält {n} von ~{total} — Cache bleibt aktiviert',
        '🔍 A cache-ben {n}/{total} van — a cache bekapcsolva marad',
        '🔍 La cache ha {n} su ~{total} — cache lasciata attiva',
        '🔍 キャッシュに {n}/~{total} — キャッシュは有効のまま',
        '🔍 캐시에 {total}개 중 {n}개 — 캐시 유지',
        '🔍 Cache ma {n} z ~{total} — cache pozostawiona włączona',
        '🔍 A cache tem {n} de ~{total} — cache mantida ativa',
        '🔍 La caché tiene {n} de ~{total} — caché dejada activada',
        '🔍 Önbellekte ~{total} içinde {n} var — önbellek açık bırakıldı'),

    'cache_autodetect_skipped': (
        '⚠️ Cache auto-check skipped: {e}', '⚠️ Автопроверка кэша пропущена: {e}',
        '⚠️ 缓存自动检查已跳过：{e}', '⚠️ 快取自動檢查已跳過：{e}',
        '⚠️ Automatická kontrola cache přeskočena: {e}',
        '⚠️ Vérification auto du cache ignorée : {e}',
        '⚠️ Cache-Autoprüfung übersprungen: {e}', '⚠️ Cache-autómatikus ellenőrzés kihagyva: {e}',
        '⚠️ Controllo automatico della cache saltato: {e}', '⚠️ キャッシュの自動チェックをスキップ: {e}',
        '⚠️ 캐시 자동 확인 건너뜀: {e}', '⚠️ Automatyczna kontrola cache pominięta: {e}',
        '⚠️ Verificação automática da cache ignorada: {e}',
        '⚠️ Comprobación automática de la caché omitida: {e}',
        '⚠️ Otomatik önbellek kontrolü atlandı: {e}'),
    'orphan_info_summary': (
        '\n🧹 Orphans: {n} file(s), {m} version folder(s)',
        '\n🧹 Сироты: {n} файл(ов), {m} папок версий',
        '\n🧹 孤儿：{n} 个文件、{m} 个版本文件夹',
        '\n🧹 孤兒：{n} 個檔案、{m} 個版本資料夾',
        '\n🧹 Sirotci: {n} soubor(ů), {m} složek verzí',
        '\n🧹 Orphelins : {n} fichier(s), {m} dossiers de versions',
        '\n🧹 Waisen: {n} Datei(en), {m} Versions-Ordner',
        '\n🧹 Árvák: {n} fájl, {m} verziómappa',
        '\n🧹 Orfani: {n} file, {m} cartelle di versioni',
        '\n🧹 孤立: {n} ファイル、{m} バージョンフォルダ',
        '\n🧹 고아: 파일 {n}개, 버전 폴더 {m}개',
        '\n🧹 Sieroty: {n} plik(ów), {m} folderów wersji',
        '\n🧹 Órfãos: {n} arquivo(s), {m} pastas de versões',
        '\n🧹 Huérfanos: {n} archivo(s), {m} carpetas de versiones',
        '\n🧹 Yetimler: {n} dosya, {m} sürüm klasörü'),
    'msg_warning_title': (
        '⚠️ Warning', '⚠️ Внимание', '⚠️ 注意', '⚠️ 注意',
        '⚠️ Pozor', '⚠️ Attention', '⚠️ Achtung', '⚠️ Figyelem',
        '⚠️ Attenzione', '⚠️ 警告', '⚠️ 경고', '⚠️ Uwaga',
        '⚠️ Atenção', '⚠️ Atención', '⚠️ Dikkat'),
    'msg_success_title': (
        '✅ Success', '✅ Успех', '✅ 成功', '✅ 成功',
        '✅ Úspěch', '✅ Succès', '✅ Erfolg', '✅ Siker',
        '✅ Successo', '✅ 成功', '✅ 성공', '✅ Sukces',
        '✅ Sucesso', '✅ Éxito', '✅ Başarı'),

    # --- fatal / message boxes ---
    'fatal_box': (
        '❌ Fatal error!\nLog: {log}\n\n{tb}', '❌ Фатальная ошибка!\nЛог: {log}\n\n{tb}',
        '❌ 致命错误！\n日志: {log}\n\n{tb}', '❌ 致命錯誤！\n記錄: {log}\n\n{tb}',
        '❌ Fatální chyba!\nLog: {log}\n\n{tb}', '❌ Erreur fatale !\nJournal : {log}\n\n{tb}',
        '❌ Fataler Fehler!\nLog: {log}\n\n{tb}', '❌ Kritikus hiba!\nNapló: {log}\n\n{tb}',
        '❌ Errore fatale!\nLog: {log}\n\n{tb}', '❌ 致命エラー！\nログ: {log}\n\n{tb}',
        '❌ 치명적 오류!\n로그: {log}\n\n{tb}', '❌ Błąd krytyczny!\nLog: {log}\n\n{tb}',
        '❌ Erro fatal!\nLog: {log}\n\n{tb}', '❌ Error fatal!\nLog: {log}\n\n{tb}',
        '❌ Ölümcül hata!\nGünlük: {log}\n\n{tb}'),
    'run_error_box': (
        'Error:\n{tb}', 'Ошибка:\n{tb}', '错误：\n{tb}', '錯誤：\n{tb}',
        'Chyba:\n{tb}', 'Erreur :\n{tb}', 'Fehler:\n{tb}', 'Hiba:\n{tb}',
        'Errore:\n{tb}', 'エラー:\n{tb}', '오류:\n{tb}', 'Błąd:\n{tb}',
        'Erro:\n{tb}', 'Error:\n{tb}', 'Hata:\n{tb}'),

    # --- summary message boxes ---
    'summary_errors': (
        '⚠️ EXPORT WITH ERRORS!\nTime: {t}s ({m}m)\nSaved: {s}\nSkipped: {sk}\nErrors: {e}\nFolders skipped: {f}\nDO NOT DELETE THE OLD COPY!',
        '⚠️ ЭКСПОРТ С ОШИБКАМИ!\nВремя: {t}s ({m}m)\nСохранено: {s}\nПропущено: {sk}\nОшибок: {e}\nПропущено папок: {f}\nНЕ УДАЛЯЙ СТАРУЮ КОПИЮ!',
        '⚠️ 导出有错误！\n时间: {t}s ({m}m)\n已保存: {s}\n已跳过: {sk}\n错误: {e}\n跳过的文件夹: {f}\n不要删除旧副本！',
        '⚠️ 匯出有錯誤！\n時間: {t}s ({m}m)\n已儲存: {s}\n已跳過: {sk}\n錯誤: {e}\n跳過的資料夾: {f}\n不要刪除舊複本！',
        '⚠️ EXPORT S CHYBAMI!\nČas: {t}s ({m}m)\nUloženo: {s}\nPřeskočeno: {sk}\nChyb: {e}\nPřeskočených složek: {f}\nNemaž starou kopii!',
        '⚠️ EXPORT AVEC ERREURS !\nDurée : {t}s ({m}m)\nEnregistrés : {s}\nIgnorés : {sk}\nErreurs : {e}\nDossiers ignorés : {f}\nNe supprime pas l’ancienne copie !',
        '⚠️ EXPORT MIT FEHLERN!\nZeit: {t}s ({m}m)\nGespeichert: {s}\nÜbersprungen: {sk}\nFehler: {e}\nÜbersprungene Ordner: {f}\nLösche die alte Kopie NICHT!',
        '⚠️ HIBÁS EXPORT!\nIdő: {t}s ({m}m)\nMentve: {s}\nKihagyva: {sk}\nHibák: {e}\nKihagyott mappák: {f}\nNe töröld a régi másolatot!',
        '⚠️ EXPORT CON ERRORI!\nTempo: {t}s ({m}m)\nSalvati: {s}\nSaltati: {sk}\nErrori: {e}\nCartelle saltate: {f}\nNon eliminare la vecchia copia!',
        '⚠️ エラーありのエクスポート！\n時間: {t}s ({m}m)\n保存: {s}\nスキップ: {sk}\nエラー: {e}\nスキップしたフォルダ: {f}\n古いコピーを消さないで！',
        '⚠️ 오류가 있는 내보내기!\n시간: {t}s ({m}m)\n저장됨: {s}\n건너뜀: {sk}\n오류: {e}\n건너뛴 폴더: {f}\n오래된 사본을 삭제하지 마세요!',
        '⚠️ EKSPORT Z BŁĘDAMI!\nCzas: {t}s ({m}m)\nZapisano: {s}\nPominięto: {sk}\nBłędów: {e}\nPominiętych folderów: {f}\nNie usuwaj starej kopii!',
        '⚠️ EXPORTAÇÃO COM ERROS!\nTempo: {t}s ({m}m)\nSalvos: {s}\nIgnorados: {sk}\nErros: {e}\nPastas ignoradas: {f}\nNÃO exclua a cópia antiga!',
        '⚠️ ¡EXPORTACIÓN CON ERRORES!\nTiempo: {t}s ({m}m)\nGuardados: {s}\nOmitidos: {sk}\nErrores: {e}\nCarpetas omitidas: {f}\nNo borres la copia antigua!',
        '⚠️ HATALI DIŞA AKTARMA!\nSüre: {t}s ({m}m)\nKaydedilen: {s}\nAtlanan: {sk}\nHata: {e}\nAtlanan klasör: {f}\nEski kopyayı SİLME!'),

    'summary_ok': (
        '✅ EXPORT COMPLETE!\nTime: {t}s ({m}m)\nSaved: {s}\nSkipped: {sk}\nErrors: {e}\nBACKUP IS COMPLETE!',
        '✅ ЭКСПОРТ ЗАВЕРШЁН!\nВремя: {t}s ({m}m)\nСохранено: {s}\nПропущено: {sk}\nОшибок: {e}\nРЕЗЕРВНАЯ КОПИЯ ПОЛНАЯ!',
        '✅ 导出完成！\n时间: {t}s ({m}m)\n已保存: {s}\n已跳过: {sk}\n错误: {e}\n备份完整！',
        '✅ 匯出完成！\n時間: {t}s ({m}m)\n已儲存: {s}\n已跳過: {sk}\n錯誤: {e}\n備份完整！',
        '✅ EXPORT DOKONČEN!\nČas: {t}s ({m}m)\nUloženo: {s}\nPřeskočeno: {sk}\nChyb: {e}\nZáloha je KOMPLETNÍ!',
        '✅ EXPORT TERMINÉ !\nDurée : {t}s ({m}m)\nEnregistrés : {s}\nIgnorés : {sk}\nErreurs : {e}\nLa sauvegarde est COMPLÈTE !',
        '✅ EXPORT ABGESCHLOSSEN!\nZeit: {t}s ({m}m)\nGespeichert: {s}\nÜbersprungen: {sk}\nFehler: {e}\nDas Backup ist VOLLSTÄNDIG!',
        '✅ EXPORT KÉSZ!\nIdő: {t}s ({m}m)\nMentve: {s}\nKihagyva: {sk}\nHibák: {e}\nA mentés TELEES!',
        '✅ EXPORT COMPLETATO!\nTempo: {t}s ({m}m)\nSalvati: {s}\nSaltati: {sk}\nErrori: {e}\nIl backup è COMPLETO!',
        '✅ エクスポート完了！\n時間: {t}s ({m}m)\n保存: {s}\nスキップ: {sk}\nエラー: {e}\nバックアップは完全！',
        '✅ 내보내기 완료!\n시간: {t}s ({m}m)\n저장됨: {s}\n건너뜀: {sk}\n오류: {e}\n백업이 완전합니다!',
        '✅ EKSPORT ZAKOŃCZONY!\nCzas: {t}s ({m}m)\nZapisano: {s}\nPominięto: {sk}\nBłędów: {e}\nKopia jest KOMPLETNA!',
        '✅ EXPORTAÇÃO CONCLUÍDA!\nTempo: {t}s ({m}m)\nSalvos: {s}\nIgnorados: {sk}\nErros: {e}\nA cópia está COMPLETA!',
        '✅ ¡EXPORTACIÓN COMPLETA!\nTiempo: {t}s ({m}m)\nGuardados: {s}\nOmitidos: {sk}\nErrores: {e}\n¡La copia está COMPLETA!',
        '✅ DIŞA AKTARMA TAMAMLANDI!\nSüre: {t}s ({m}m)\nKaydedilen: {s}\nAtlanan: {sk}\nHata: {e}\nYedek TAMAM!'),
    'log_word': (
        '\nLog: {log}', '\nЛог: {log}', '\n日志: {log}', '\n記錄: {log}',
        '\nLog: {log}', '\nJournal : {log}', '\nLog: {log}', '\nNapló: {log}',
        '\nLog: {log}', '\nログ: {log}', '\n로그: {log}', '\nLog: {log}',
        '\nLog: {log}', '\nLog: {log}', '\nGünlük: {log}'),
    # --- EXPORT_ERROR_REPORT.txt ---
    'report_title': (
        'EXPORT ERROR REPORT', 'ОТЧЁТ ОБ ОШИБКАХ ЭКСПОРТА', '导出错误报告', '匯出錯誤報告',
        'HLÁŠENÍ CHYB EXPORTU', 'RAPPORT D’ERREURS D’EXPORT', 'EXPORT-FEHLBERICHT',
        'EXPORT HIBAJELENTÉS', 'REPORT ERRORI DI EXPORT', 'エクスポートエラーレポート',
        '내보내기 오류 보고서', 'RAPPORT BŁĘDÓW EKSPORTU', 'RELATÓRIO DE ERROS DE EXPORTAÇÃO',
        'INFORME DE ERRORES DE EXPORTACIÓN', 'DIŞA AKTARMA HATA RAPORU'),
    'report_summary': (
        'Expected: {expected}, Processed: {processed}, Skipped: {skipped}',
        'Ожидалось: {expected}, Обработано: {processed}, Пропущено: {skipped}',
        '预期：{expected}，已处理：{processed}，已跳过：{skipped}',
        '預期：{expected}，已處理：{processed}，已跳過：{skipped}',
        'Očekáváno: {expected}, Zpracováno: {processed}, Přeskočeno: {skipped}',
        'Attendu : {expected}, Traités : {processed}, Ignorés : {skipped}',
        'Erwartet: {expected}, Verarbeitet: {processed}, Übersprungen: {skipped}',
        'Várt: {expected}, Feldolgozva: {processed}, Kihagyva: {skipped}',
        'Previsto: {expected}, Elaborati: {processed}, Saltati: {skipped}',
        '期待: {expected}、処理済み: {processed}、スキップ: {skipped}',
        '예상: {expected}, 처리됨: {processed}, 건너뜀: {skipped}',
        'Oczekiwano: {expected}, Przetworzono: {processed}, Pominięto: {skipped}',
        'Esperado: {expected}, Processados: {processed}, Ignorados: {skipped}',
        'Esperado: {expected}, Procesados: {processed}, Omitidos: {skipped}',
        'Beklenen: {expected}, İşlenen: {processed}, Atlanan: {skipped}'),
    'report_prescan': (
        'PRESCAN WARNINGS:', 'ПРЕДУПРЕЖДЕНИЯ ПРЕДСКАНА:', '预扫描警告：', '預掃描警告：',
        'VAROVÁNÍ PŘEDBĚŽNÉ KONTROLY:', 'AVERTISSEMENTS DU PRÉ-SCAN :', 'VORSCAN-WARNUNGEN:',
        'ELŐZETES ELLENŐRZÉS FIGYELMEZTETÉSEI:', 'AVVISI DEL PRESCAN:', '事前スキャンの警告:',
        '사전 스캔 경고:', 'OSTRZEŻENIA WSTĘPNEGO SKANU:', 'AVISOS DA PRÉ-VERIFICAÇÃO:',
        'ADVERTENCIAS DEL PREANÁLISIS:', 'ÖN TARAMA UYARILARI:'),
    'report_skipped_folders': (
        'SKIPPED FOLDERS:', 'ПРОПУЩЕННЫЕ ПАПКИ:', '跳过的文件夹：', '跳過的資料夾：',
        'PŘESKOČENÉ SLOŽKY:', 'DOSSIERS IGNORÉS :', 'ÜBERSPRUNGENE ORDNER:', 'KIHAGYOTT MAPPÁK:',
        'CARTELLE SALTATE:', 'スキップされたフォルダ:', '건너뛴 폴더:', 'POMINIĘTE FOLDERY:',
        'PASTAS IGNORADAS:', 'CARPETAS OMITIDAS:', 'ATLANAN KLASÖRLER:'),
    'report_skipped_files': (
        'SKIPPED FILES:', 'ПРОПУЩЕННЫЕ ФАЙЛЫ:', '跳过的文件：', '跳過的檔案：',
        'PŘESKOČENÉ SOUBORY:', 'FICHIERS IGNORÉS :', 'ÜBERSPRUNGENE DATEIEN:', 'KIHAGYOTT FÁJLOK:',
        'FILE SALTATI:', 'スキップされたファイル:', '건너뛴 파일:', 'POMINIĘTE PLIKI:',
        'ARQUIVOS IGNORADOS:', 'ARCHIVOS OMITIDOS:', 'ATLANAN DOSYALAR:'),
    'report_file_errors': (
        'FILE ERRORS:', 'ОШИБКИ ФАЙЛОВ:', '文件错误：', '檔案錯誤：',
        'CHYBY SOUBORŮ:', 'ERREURS DE FICHIERS :', 'DATEI-FEHLER:', 'FÁJLHIBÁK:',
        'ERRORI DEI FILE:', 'ファイルエラー:', '파일 오류:', 'BŁĘDY PLIKÓW:',
        'ERROS DE ARQUIVO:', 'ERRORES DE ARCHIVOS:', 'DOSYA HATALARI:'),
    # --- EXPORT_ORPHAN_REPORT.txt ---
    'orphan_report_title': (
        'ORPHAN REPORT', 'ОТЧЁТ О СИРОТАХ', '孤儿报告', '孤兒報告',
        'HLÁŠENÍ O SIROTÁCH', 'RAPPORT DES ORPHELINS', 'WAISEN-BERICHT',
        'ÁRVA JELENTÉS', 'RAPPORTO ORFANI', '孤児レポート',
        '고아 보고서', 'RAPORT SIERÓT', 'RELATÓRIO DE ÓRFÃOS',
        'INFORME DE HUÉRFANOS', 'YETİM RAPORU'),
    'orphan_report_summary': (
        'Orphans: {n} file(s), {m} version folder(s)',
        'Сироты: {n} файл(ов), {m} папок версий',
        '孤儿：{n} 个文件、{m} 个版本文件夹',
        '孤兒：{n} 個檔案、{m} 個版本資料夾',
        'Sirotci: {n} soubor(ů), {m} složek verzí',
        'Orphelins : {n} fichier(s), {m} dossiers de versions',
        'Waisen: {n} Datei(en), {m} Versions-Ordner',
        'Árvák: {n} fájl, {m} verziómappa',
        'Orfani: {n} file, {m} cartelle di versioni',
        '孤立: {n} ファイル、{m} バージョンフォルダ',
        '고아: 파일 {n}개, 버전 폴더 {m}개',
        'Sieroty: {n} plik(ów), {m} folderów wersji',
        'Órfãos: {n} arquivo(s), {m} pastas de versões',
        'Huérfanos: {n} archivo(s), {m} carpetas de versiones',
        'Yetimler: {n} dosya, {m} sürüm klasörü'),
    'orphan_report_note': (
        'A model was deleted or renamed in Fusion, or this is an old version this run does not'\
        ' produce — yet the exports stayed behind in the backup. Nothing is deleted automatically;'\
        ' review the list and decide yourself.',
        'Модель удалена или переименована в Fusion, либо это старая версия, которую этот прогон'\
        ' не создаёт, — но экспорты остались в резервной копии. Ничего не удаляется автоматически;'\
        ' просмотрите список и решите сами.',
        '模型已在 Fusion 中删除或重命名,或这是本次运行不再产生的旧版本——但导出文件仍留在备份中。'\
        '不会自动删除;请查看列表并自行决定。',
        '模型已在 Fusion 中刪除或重新命名,或這是本次執行不再產生的舊版本——但匯出檔案仍留在備份中。'\
        '不會自動刪除;請檢視清單並自行決定。',
        'Model byl v Fusion smazán nebo přejmenován, nebo jde o starší verzi, kterou tento běh'\
        ' nevytváří — přesto exporty zůstaly v záloze. Nic se nemaže automaticky; prověřte seznam'\
        ' a rozhodněte.',
        'Un modèle a été supprimé ou renommé dans Fusion, ou c’est une ancienne version que cette'\
        ' exécution ne produit pas — mais ses exports sont restés dans la sauvegarde. Rien n’est'\
        ' supprimé automatiquement; consultez la liste et décidez.',
        'Ein Modell wurde in Fusion gelöscht oder umbenannt, oder es ist eine ältere Version,'\
        ' die dieser Lauf nicht erzeugt — doch die Exporte sind im Backup geblieben. Nichts wird'\
        ' automatisch gelöscht; Liste prüfen und entscheiden.',
        'A modellt törölték vagy átnevezték a Fusionban, vagy régi verzió, amelyet ez a futás nem'\
        ' hoz létre — de a exportjai megmaradtak a mentésben. Semmi nem törlődik automatikusan;'\
        ' nézze át a listát és döntsön.',
        'Un modello è stato eliminato o rinominato in Fusion, oppure è una versione precedente'\
        ' che questa esecuzione non produce — ma i suoi export sono rimasti nel backup. Nulla'\
        ' viene eliminato automaticamente; controlla l’elenco e decidi.',
        'Fusion でモデルが削除またはリネームされたか、この実行で作られない古いバージョンですが,'\
        ' エクスポートはバックアップに残っています。自動削除はありません;一覧を確認して判断してください。',
        'Fusion에서 모델이 삭제/이름 변경되었거나 이번 실행에서 생성되지 않는 이전 버전이지만,'\
        ' 내보내기 파일은 백업에 남아 있습니다. 자동 삭제되지 않음; 목록을 확인하고 결정하세요.',
        'Model został usunięty lub przemianowany w Fusion, albo jest starszą wersją, której ten'\
        ' przebieg nie tworzy — ale eksporty zostały w kopii. Nic nie jest usuwane automatycznie;'\
        ' przejrzyj listę i zdecyduj.',
        'Um modelo foi excluído ou renomeado no Fusion, ou é uma versão antiga que esta execução'\
        ' não produz — mas as exportações ficaram no backup. Nada é excluído automaticamente;'\
        ' reveja a lista e decida.',
        'Un modelo fue eliminado o renombrado en Fusion, o es una versión antigua que esta'\
        ' ejecución no produce — pero sus exportaciones quedaron en la copia. Nada se elimina'\
        ' automáticamente; revisa la lista y decide.',
        'Bir model Fusion’da silindi veya yeniden adlandırıldı ya da bu çalıştırmada oluşmayan'\
        ' eski bir sürüm — ama dışa aktarımları yedekte kaldı. Hiçbiri otomatik silinmez; listeye'\
        ' göz atın ve karar verin.'),
    'orphan_dir_summary': (
        'version folder: {n} file(s), {size}',
        'папка версии: {n} файл(ов), {size}',
        '版本文件夹：{n} 个文件，{size}',
        '版本資料夾：{n} 個檔案，{size}',
        'složka verzí: {n} soubor(ů), {size}',
        'dossier de version : {n} fichier(s), {size}',
        'Versionsordner: {n} Datei(en), {size}',
        'verziómappa: {n} fájl, {size}',
        'cartella di versione: {n} file, {size}',
        'バージョンフォルダ：ファイル {n} 個、{size}',
        '버전 폴더: 파일 {n}개, {size}',
        'folder wersji: {n} plik(ów), {size}',
        'pasta de versão: {n} arquivo(s), {size}',
        'carpeta de versión: {n} archivo(s), {size}',
        'sürüm klasörü: {n} dosya, {size}'),
    'orphan_report_line': (
        '   📄 Full list: {path}', '   📄 Полный список: {path}',
        '   📄 完整列表：{path}', '   📄 完整清單：{path}',
        '   📄 Kompletní seznam: {path}', '   📄 Liste complète : {path}',
        '   📄 Vollständige Liste: {path}', '   📄 Teljes lista: {path}',
        '   📄 Elenco completo: {path}', '   📄 全一覧: {path}',
        '   📄 전체 목록: {path}', '   📄 Pełna lista: {path}',
        '   📄 Lista completa: {path}', '   📄 Lista completa: {path}',
        '   📄 Tam liste: {path}'),
}

def _assemble_tr():
    tr = {}
    for key, row in _TR_ROWS.items():
        if len(row) != len(LANGUAGES):
            raise ValueError(f'translation {key!r}: {len(row)} of {len(LANGUAGES)} languages')
        tr[key] = dict(zip(LANG_CODES, row))
    return tr

TR = _assemble_tr()

def t(key, **kwargs):
    row = TR[key]
    template = row.get(LANG) or row[DEFAULT_LANGUAGE]
    return template.format(**kwargs) if kwargs else template

# (mode, label) choices for the Unhide All dropdown, rebuilt for the current language
def unhide_all_choices():
    return [
        (UnhideAll.NO, t('unhide_no')),
        (UnhideAll.YES, t('unhide_yes')),
        (UnhideAll.BOTH, t('unhide_both')),
    ]

def unhide_all_label_to_value():
    return {label: mode.value for mode, label in unhide_all_choices()}

# ==================== GRACEFUL EXIT ====================
class GracefulExiter:
    def __init__(self):
        self.should_exit = False
        signal.signal(signal.SIGINT, self.exit_gracefully)
        signal.signal(signal.SIGTERM, self.exit_gracefully)
    def exit_gracefully(self, signum, frame):
        log(t('signal_exit', signum=signum))
        self.should_exit = True
    def check(self):
        if self.should_exit:
            log(t('exit_requested'))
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
        log(t('log_cleanup_skipped', e=e))
    log_file = directory / '{:%Y_%m_%d_%H_%M}.txt'.format(datetime.now())
    log_fh = open(log_file, 'a', encoding="utf-8")
    log('=' * 80)
    log(t('log_started', ts=f'{datetime.now():%Y-%m-%d %H:%M}'))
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
        t('export_started'),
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

# the orphan report file (backup root): full list of orphans with sizes and dates,
# rewritten every run and deleted when no orphans are found — see write_orphan_report
orphan_report_name = 'EXPORT_ORPHAN_REPORT.txt'

# Unhide All dropdown choices are language-dependent: see unhide_all_choices()
# and unhide_all_label_to_value() in the i18n block above.

class Ctx(NamedTuple):
    app: adsk.core.Application; folder: Path; formats: List[Format]; projects_folders: Dict[str, List[str]]
    use_active_folder: bool; unhide_all: UnhideAll; save_sketches: bool; num_versions: int; export_non_design_files: bool
    save_mesh_bodies: bool = False
    subfolder_per_model: bool = False  # keep defaulted so settings saved before this option still load
    delete_old_versions: bool = False  # keep defaulted so settings saved before this option still load
    track_orphans: bool = True  # orphan check + report; on by default (the check existed before this option)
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
                    log(t('cache_loaded', n=len(files_set)))
                    return files_set
    except Exception as e:
        log(t('cache_load_failed', e=e))
    return None

def save_cache(ctx, cache_data):
    if not cache_enabled: return
    try:
        cache = {'version': 1, 'timestamp': datetime.now().isoformat(), 'files': cache_data}
        with open(get_cache_path(ctx), 'wb') as f: pickle.dump(cache, f)
        log(t('cache_saved', n=len(cache_data)))
    except Exception as e:
        log(t('cache_save_failed', e=e))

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
            count_folder_errors.append(t('no_access_in', name=name, folder=folder.name))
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
    except Exception as e: log(t('count_error', e=e))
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
        if path.exists(): log(t('will_be_overwritten', path=path))
        return False
    if path.exists():
        source_mtime = timestamp(file.dateModified)
        if source_mtime is None:
            return True
        local_mtime = path.stat().st_mtime
        if local_mtime + 1 >= source_mtime:
            if update_existing_file_times: set_mtime(path, file.dateModified)
            return True
        log(t('stale_refresh', path=path))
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
        log(t('set_attr_failed', attr=attr, name=getattr(item, 'name', item), e=e))

def unhide_all_in_document(document): unhide_all_in_component(design_from_document(document).rootComponent)
def is_hidden(item, attr='isLightBulbOn') -> bool:
    try:
        return not getattr(item, attr)
    except Exception:
        # if the state can't be read (eg externally referenced components), assume hidden so
        # we still produce the unhidden variant rather than silently dropping hidden bodies
        log(t('read_attr_failed', attr=attr, name=getattr(item, 'name', item), tb=traceback.format_exc()))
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
            log(t('retry_log', attempt=attempt+1, delay=delay))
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
    log(t('export_sketch_log', name=sketch.name))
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
    log(t('export_mesh_log', name=mesh_body.name, component=component.name))
    path.parent.mkdir(exist_ok=True, parents=True)
    with atomic_write(path) as tmp:
        _write_mesh_body_as_stl(mesh_body, tmp)
    set_mtime(path, doc.file.dateModified)
    if log_saved_paths:
        log(t('saved_2', path=path))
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
        else: raise Exception(t('unknown_format', format=format))
        if ctx.unhide_all == UnhideAll.YES and format != Format.F3D: doc.unhide_all()
        retry_on_error(em.execute, opts)
    if log_saved_paths:
        log(t('saved_4', path=path))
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
        log(t('export_error', e=e))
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
        log(t('saved_2', path=path))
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
        log(t('datafiles_read_failed', name=base_name, e=e))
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
                        log(t('versionnumber_read_failed', name=other.name, e=e))
                        return None
            except Exception as e:
                log(t('datafile_index_read_failed', i=i, base=base_name, e=e))
                return None
        return protected
    except Exception:
        log(t('sibling_check_failed', name=base_name, tb=traceback.format_exc()))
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
                    log(t('stale_file_deleted', name=entry.name, min=min_kept))
                except Exception as e:
                    log(t('delete_failed', name=entry.name, e=e))
            continue
        if is_dir:
            m = pat_dir.match(entry.name)
            if not m: continue
            n = int(m.group(1))
            if n < min_kept and n not in protected:
                try:
                    shutil.rmtree(entry)
                    log(t('stale_dir_deleted', name=entry.name, min=min_kept))
                except Exception as e:
                    log(t('delete_failed', name=entry.name, e=e))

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
            log(t('skip_nondesign'))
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
                log(t('saved_2', path=path))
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
                    log(t('no_hidden_bodies', name=file.name, v=file.versionNumber))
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
        log(t('visit_folder_log', fp=fp))
    new_ctx = ctx.extend(sanitize_filename(folder.name))
    visited_dirs.add(str(new_ctx.folder))
    counter = Counter()
    total = folder.dataFiles.count
    if show_progress and total > 0: log(t('processing_files', total=total))
    for i in range(total):
        if exiter.check(): return counter
        if show_progress and i > 0 and i % progress_interval == 0:
            log(t('progress_log', i=i, total=total))
        try:
            file = folder.dataFiles.item(i)
            processed_files += 1
        except Exception as e:
            log(t('file_index_error', i=i, e=e))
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
            log(t('file_process_error', name=file.name, e=e))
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
                log(t('cleanup_skipped_siblings', name=file.name, fp=fp))
            else:
                try:
                    prune_old_version_files(model_ctx, base_name, kept_versions, allow_exts, protected)
                except Exception as e:
                    log(t('cleanup_failed', name=file.name, e=e))
        if i > 0 and i % gc_interval == 0: gc.collect()
    if show_progress and total > 0: log(t('folder_done', total=total))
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
                log(t('critical_folder', name=name, e=e))
                log(t('all_files_skipped'))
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
    if not ctx.track_orphans:
        orphan_files, orphan_dirs = [], []
        write_orphan_report(ctx)  # removes a stale report left by an earlier run
        log('')
        log(t('orphan_check_header'))
        log(t('orphan_tracking_off'))
        return
    orphan_files, orphan_dirs = find_orphans(ctx.folder, visited_dirs, expected_paths, orphan_file_exts)
    report = write_orphan_report(ctx)
    log('')
    log(t('orphan_check_header'))
    if orphan_files or orphan_dirs:
        log(t('orphan_found_header', n=len(orphan_files), m=len(orphan_dirs)))
        for f in orphan_files[:20]: log(f'   ⚠️ {f}')
        if len(orphan_files) > 20: log(t('orphan_more', n=len(orphan_files)-20))
        for d in orphan_dirs[:20]: log(f'   ⚠️ {d}/')
        if len(orphan_dirs) > 20: log(t('orphan_more', n=len(orphan_dirs)-20))
        if report is not None: log(t('orphan_report_line', path=report))
    else:
        log(t('no_orphans'))

def fmt_size(size):
    value = float(size)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if value < 1024.0 or unit == 'TB':
            return f'{value:.0f} {unit}' if unit == 'B' else f'{value:.1f} {unit}'
        value /= 1024.0

def size_and_stamp(st):
    return f'{fmt_size(st.st_size)}   {datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}'

def file_stamp(path):
    try: return size_and_stamp(os.stat(path))
    except OSError: return ''

def write_orphan_report(ctx):
    # Rewrites the full orphan list (full paths + sizes + mtimes, grouped by folder,
    # version folders expanded with their contents) or deletes it when nothing was
    # found — the file's presence always means "orphans found in the last run".
    # Unlike the capped log/summary lists this one is never truncated.
    global orphan_report_path
    report = ctx.folder / orphan_report_name
    if not orphan_files and not orphan_dirs:
        orphan_report_path = None
        if report.exists(): report.unlink()
        return None
    files_by_folder = defaultdict(list)
    for f in orphan_files: files_by_folder[str(Path(f).parent)].append(f)
    dirs_by_folder = defaultdict(list)
    for d in orphan_dirs: dirs_by_folder[str(Path(d).parent)].append(d)
    lines = [t('orphan_report_title'), f'{datetime.now():%Y-%m-%d %H:%M}', '=' * 80]
    lines.append(t('orphan_report_summary', n=len(orphan_files), m=len(orphan_dirs)))
    lines.append(t('orphan_report_note'))
    lines.append('')
    for folder in sorted(set(files_by_folder) | set(dirs_by_folder)):
        lines.append(folder)
        for f in sorted(files_by_folder.get(folder, [])):
            lines.append(f'   ⚠️ {f}   |   {file_stamp(f)}')
        for d in sorted(dirs_by_folder.get(folder, [])):
            entries, total = [], 0
            for dirpath, _dirnames, filenames in os.walk(d):
                for name in sorted(filenames):
                    p = os.path.join(dirpath, name)
                    try: st = os.stat(p)
                    except OSError:
                        entries.append(f'      ⚠️ {p}')
                        continue
                    total += st.st_size
                    entries.append(f'      ⚠️ {p}   |   {size_and_stamp(st)}')
            lines.append(f'   ⚠️ {d}/   |   {t("orphan_dir_summary", n=len(entries), size=fmt_size(total))}')
            lines.extend(entries)
    with open(report, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    orphan_report_path = report
    return report

# ==================== ВЕРИФИКАЦИЯ ====================
def verify_export(ctx, counter):
    global total_files_in_fusion, processed_files, skipped_files, skipped_folders, file_errors, folder_errors, count_folder_errors
    log('')
    log('=' * 80)
    log(t('verify_header'))
    log('=' * 80)
    expected = total_files_in_fusion
    actual = processed_files
    export_errors = counter.errored > 0 or skipped_files or skipped_folders or file_errors or folder_errors
    count_warnings = bool(count_folder_errors)
    log('')
    log(t('results_header'))
    log(t('expected_label', n=expected))
    log(t('processed_label', n=actual))
    log(t('skipped_label', n=max(expected - actual, 0)))
    if actual > expected and count_warnings:
        log(t('count_note', n=actual - expected))
    log(t('exported_label', n=len(exported_files)))
    log(t('errors_label', n=counter.errored))
    check_orphans(ctx)
    log('')
    log('=' * 80)
    if export_errors:
        log(t('errors_warning_header'))
        if count_warnings:
            log(t('prescan_warnings_header'))
            for f in count_folder_errors[:20]: log(f'   ⚠️ {f}')
            if len(count_folder_errors) > 20: log(t('orphan_more', n=len(count_folder_errors)-20))
        if skipped_folders:
            log(t('skipped_folders_header'))
            for f in skipped_folders: log(f'   ❌ {f}')
        if skipped_files:
            log(t('skipped_files_header', n=len(skipped_files)))
            for f in skipped_files[:20]: log(f'   ⚠️ {f}')
            if len(skipped_files) > 20: log(t('orphan_more', n=len(skipped_files)-20))
        log(t('incomplete_backup'))
        log(t('check_skipped'))
        report = ctx.folder / 'EXPORT_ERROR_REPORT.txt'
        with open(report, 'w', encoding='utf-8') as f:
            f.write(f'{t("report_title")}\n{datetime.now():%Y-%m-%d %H:%M}\n{"="*80}\n')
            f.write(t('report_summary', expected=expected, processed=actual, skipped=max(expected-actual, 0)) + '\n\n')
            if count_folder_errors:
                f.write(t('report_prescan') + '\n')
                for item in count_folder_errors[:50]: f.write(f'{item}\n')
            if skipped_folders:
                f.write(t('report_skipped_folders') + '\n')
                for item in skipped_folders: f.write(f'{item}\n')
            if skipped_files:
                f.write('\n' + t('report_skipped_files') + '\n')
                for item in skipped_files[:50]: f.write(f'{item}\n')
            if file_errors:
                f.write('\n' + t('report_file_errors') + '\n')
                for item in file_errors[:50]: f.write(f'{item}\n')
        return False
    else:
        if count_warnings:
            log(t('prescan_warnings_header'))
            for f in count_folder_errors[:20]: log(f'   ⚠️ {f}')
            if len(count_folder_errors) > 20: log(t('orphan_more', n=len(count_folder_errors)-20))
            log(t('prescan_note_ok'))
        log(t('all_done_header'))
        log(t('backup_complete'))
        return True

# ==================== MAIN ====================
def main(ctx):
    global total_files_in_fusion, processed_files, skipped_files, skipped_folders, file_errors, folder_errors, exported_files, file_counter
    processed_files = 0; skipped_files = []; skipped_folders = []; file_errors = []; folder_errors = []; exported_files = []; file_counter = 0
    expected_paths.clear(); visited_dirs.clear(); orphan_files.clear(); orphan_dirs.clear()
    orphan_file_exts.clear(); orphan_file_exts.update(ORPHAN_FILE_EXTS)
    init_directory(ctx.folder)
    init_logging(ctx.folder)
    log(t('counting_files'))
    total_files_in_fusion = count_total_files(ctx)
    log(t('total_files', n=total_files_in_fusion))
    log_run_config(ctx)
    cache = load_cache(ctx)
    if cache is None: cache = set(); log(t('new_cache'))
    use_cache = True
    if cache_auto_detect and cache is not None:
        try:
            total = total_files_in_fusion
            if total > 0 and len(cache) >= total * 0.9:
                log(t('cache_kept', n=len(cache), total=total))
        except Exception as e:
            log(t('cache_autodetect_skipped', e=e))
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
        log(t('fatal_run_error', e=e)); log(traceback.format_exc()); counter.errored += 1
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
    track_orphans = 'track_orphans'
    version_separator_is_space = 'version_separator_is_space'; export_non_design_files = 'export_non_design_files'
    language = 'language'; browse = 'browse'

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
            elif args.input.id == I.language:
                sel = selected(args.input.listItems)
                code = LANG_NAME_TO_CODE.get(sel[0], DEFAULT_LANGUAGE) if sel else DEFAULT_LANGUAGE
                if code != LANG:
                    vals = capture_dialog_values(inputs)
                    set_language(code)
                    delete_all_inputs(inputs)
                    build_dialog(inputs, vals)
                    s = load_last_settings(); s[I.language] = code; save_last_settings(s)
            elif args.input.id == I.browse:
                ui = adsk.core.Application.get().userInterface
                dlg = ui.createFolderDialog()
                dlg.title = t('dlg_folder_title')
                cur = inputs.itemById(I.directory).value
                if cur: dlg.initialDirectory = cur
                if dlg.showDialog() == adsk.core.DialogResults.DialogOK:
                    inputs.itemById(I.directory).value = dlg.folder
                # unselect the button so it can be pressed again
                for it in args.input.listItems: it.isSelected = False
        except: message_box_traceback()

BROWSE_ICON_FOLDER = str(Path(__file__).parent / 'folder_icon')

def capture_dialog_values(inputs):
    # current dialog state in the same shape last_settings.json uses, so the
    # language-switch rebuild can restore every input
    vals = {}
    for cid in [I.language, I.directory, I.file_types, I.use_active_folder, I.show_folders, I.projects,
                I.unhide_all, I.version_count, I.all_versions, I.save_sketches, I.save_mesh_bodies,
                I.subfolder_per_model, I.delete_old_versions, I.track_orphans, I.version_separator_is_space, I.export_non_design_files]:
        try:
            ci = inputs.itemById(cid)
        except Exception:
            ci = None
        if ci is None: continue
        try:
            names = [it.name for it in ci.listItems if it.isSelected]
            if cid == I.unhide_all and names:
                vals[cid] = unhide_all_label_to_value().get(names[0], UnhideAll.YES.value)
            elif cid == I.language and names:
                vals[cid] = LANG_NAME_TO_CODE.get(names[0], LANG)
            else:
                vals[cid] = names
        except Exception:
            try: vals[cid] = ci.value
            except Exception: pass
    return vals

def delete_all_inputs(inputs):
    for i in range(inputs.count - 1, -1, -1):
        ci = inputs.item(i)
        try:
            recurse = ci.children.count > 0
        except Exception:
            recurse = False
        if recurse: delete_all_inputs(ci.children)
        ci.deleteMe()

def build_dialog(inputs, vals):
    def get(cid, default=None):
        v = vals.get(cid, default)
        return default if v is None else v
    lang_drop = inputs.addDropDownCommandInput(I.language, t('lbl_language'), adsk.core.DropDownStyles.TextListDropDownStyle)
    cur_name = LANG_CODE_TO_NAME.get(get(I.language, LANG), LANG_CODE_TO_NAME[DEFAULT_LANGUAGE])
    for _code, name in LANGUAGES:
        lang_drop.listItems.add(name, name == cur_name)
    inputs.addStringValueInput(I.directory, t('lbl_directory'), get(I.directory, str(Path.home() / 'Desktop/Fusion360Export')))
    browse = inputs.addButtonRowCommandInput(I.browse, '', False)
    browse.listItems.add(t('lbl_browse'), False, BROWSE_ICON_FOLDER)
    drop = inputs.addDropDownCommandInput(I.file_types, t('lbl_file_types'), adsk.core.DropDownStyles.CheckBoxDropDownStyle)
    selected_types = get(I.file_types, list(DEFAULT_SELECTED_FORMATS))
    for fmt in Format: drop.listItems.add(fmt.value, fmt.value in selected_types)
    use_active = get(I.use_active_folder, False)
    inputs.addBoolValueInput(I.use_active_folder, t('lbl_use_active_folder'), True, '', use_active)
    show_folders = get(I.show_folders, False)
    inputs.addBoolValueInput(I.show_folders, t('lbl_show_folders'), True, '', show_folders)
    inputs.itemById(I.show_folders).isEnabled = not use_active
    drop = inputs.addDropDownCommandInput(I.projects, t('lbl_projects'), adsk.core.DropDownStyles.CheckBoxDropDownStyle)
    populate_data_projects_list(drop, show_folders=show_folders, selected=get(I.projects))
    inputs.itemById(I.projects).isEnabled = not use_active
    unhide_all = get(I.unhide_all, UnhideAll.YES.value)
    if isinstance(unhide_all, bool):
        # settings saved before the 3-way choice stored a bool
        unhide_all = UnhideAll.YES.value if unhide_all else UnhideAll.NO.value
    drop = inputs.addDropDownCommandInput(I.unhide_all, t('lbl_unhide_all'), adsk.core.DropDownStyles.TextListDropDownStyle)
    for mode, label in unhide_all_choices():
        drop.listItems.add(label, mode.value == unhide_all)
    group = inputs.addGroupCommandInput('group_versions', t('grp_versions'))
    group.children.addIntegerSpinnerCommandInput(I.version_count, t('lbl_version_count'), 0, 2**16-1, 1, get(I.version_count, 0))
    group.children.addBoolValueInput(I.all_versions, t('lbl_all_versions'), True, '', get(I.all_versions, False))
    inputs.itemById(I.version_count).isEnabled = not get(I.all_versions, False)
    inputs.addBoolValueInput(I.save_sketches, t('lbl_save_sketches'), True, '', get(I.save_sketches, False))
    inputs.addBoolValueInput(I.save_mesh_bodies, t('lbl_save_mesh_bodies'), True, '', get(I.save_mesh_bodies, False))
    inputs.addBoolValueInput(I.subfolder_per_model, t('lbl_subfolder_per_model'), True, '', get(I.subfolder_per_model, False))
    inputs.addBoolValueInput(I.delete_old_versions, t('lbl_delete_old_versions'), True, '', get(I.delete_old_versions, True))
    inputs.addBoolValueInput(I.track_orphans, t('lbl_track_orphans'), True, '', get(I.track_orphans, True))
    inputs.addBoolValueInput(I.version_separator_is_space, t('lbl_version_separator_is_space'), True, '', get(I.version_separator_is_space, VERSION_SEPARATOR == ' '))
    inputs.addBoolValueInput(I.export_non_design_files, t('lbl_export_non_design_files'), True, '', get(I.export_non_design_files, False))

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
            build_dialog(cmd.commandInputs, load_last_settings())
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
            orphan_info = t('orphan_info_summary', n=len(orphan_files), m=len(orphan_dirs))
            for f in orphan_files[:10]: orphan_info += f'\n  ⚠️ {os.path.relpath(f, ctx.folder)}'
            if len(orphan_files) > 10: orphan_info += '\n' + t('orphan_more', n=len(orphan_files)-10)
            for d in orphan_dirs[:10]: orphan_info += f'\n  ⚠️ {os.path.relpath(d, ctx.folder)}/'
            if len(orphan_dirs) > 10: orphan_info += '\n' + t('orphan_more', n=len(orphan_dirs)-10)
            if orphan_report_path: orphan_info += '\n' + t('orphan_report_line', path=orphan_report_path)
        if has_errors:
            summary = t('summary_errors', t=f'{elapsed:.1f}', m=f'{elapsed/60:.1f}', s=counter.saved,
                        sk=counter.skipped, e=counter.errored, f=len(skipped_folders)) + orphan_info + t('log_word', log=log_file)
            log(summary)
            adsk.core.Application.get().userInterface.messageBox(summary, t('msg_warning_title'))
        else:
            summary = t('summary_ok', t=f'{elapsed:.1f}', m=f'{elapsed/60:.1f}', s=counter.saved,
                        sk=counter.skipped, e=counter.errored) + orphan_info + t('log_word', log=log_file)
            log(summary)
            adsk.core.Application.get().userInterface.messageBox(summary, t('msg_success_title'))
    except:
        tb = traceback.format_exc()
        adsk.core.Application.get().userInterface.messageBox(t('fatal_box', log=log_file, tb=tb))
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
                I.language: LANG,
                I.directory: iv(I.directory), I.file_types: isel(I.file_types),
                I.use_active_folder: iv(I.use_active_folder), I.show_folders: iv(I.show_folders),
                I.projects: isel(I.projects), I.unhide_all: unhide_all_label_to_value()[selected_unhide_all[0]] if selected_unhide_all else UnhideAll.YES.value,
                I.save_sketches: iv(I.save_sketches), I.save_mesh_bodies: iv(I.save_mesh_bodies),
                I.subfolder_per_model: iv(I.subfolder_per_model),
                I.delete_old_versions: iv(I.delete_old_versions),
                I.track_orphans: iv(I.track_orphans),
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
                unhide_all=UnhideAllFromName[unhide_all_label_to_value()[selected_unhide_all[0]] if selected_unhide_all else UnhideAll.YES.value], save_sketches=iv(I.save_sketches),
                save_mesh_bodies=iv(I.save_mesh_bodies),
                subfolder_per_model=iv(I.subfolder_per_model),
                delete_old_versions=iv(I.delete_old_versions),
                track_orphans=iv(I.track_orphans),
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
        set_language(load_last_settings().get(I.language, DEFAULT_LANGUAGE))
        cmd_defs = ui.commandDefinitions

        CMD_DEF_ID = 'aconz2_Exporter'
        cmd_def = cmd_defs.itemById(CMD_DEF_ID)
        if cmd_def:
            cmd_def.deleteMe()

        cmd_def = cmd_defs.addButtonDefinition(
            CMD_DEF_ID,
            t('btn_name'),
            t('btn_tooltip'),
        )

        cmd_created = ExporterCommandCreatedEventHandler()
        cmd_def.commandCreated.add(cmd_created)
        handlers.append(cmd_created)

        cmd_def.execute()

        adsk.autoTerminate(False)
    except:
        if ui:
            ui.messageBox(t('run_error_box', tb=traceback.format_exc()))
           
