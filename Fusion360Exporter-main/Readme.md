This is a Fusion 360 Script to bulk export your files. Can export:

* `f3d` files to `f3d`, `igs`, `stp`, `smt`, `sat`, `3mf` and `stl`
* `f2d` files to `pdf`
* can export drawings to `dxf`

# Installation

1) Download this repo — or just the `Fusion360Exporter-main.zip` asset from the [releases page](https://github.com/iktvi/Fusion360Exporter/releases) — and unzip it somewhere.
2) In Fusion, goto UTILITIES > ADD-INS > Scripts and Add-Ins (or just hit Shift+S)
   * UTILITIES was previously known as TOOLS
3) Next to "My Scripts", hit the green plus icon
4) Select the folder where you unzipped it
5) "Exporter" should now appear under "My Scripts"

or see the [offical docs](https://www.autodesk.com/support/technical/article/caas/sfdcarticles/sfdcarticles/How-to-install-an-ADD-IN-and-Script-in-Fusion-360.html) though they recommend copying the folder into the scripts directory and restarting which seems more complicated to me.

# Fork Versions

This fork versions its own releases as `0.X.Y`: the last digit marks small changes and fixes (`0.1.1`, `0.1.2`, ...), the middle digit marks new features (`0.2`, `0.3`, ...) — see the [releases page](https://github.com/iktvi/Fusion360Exporter/releases); every release attaches a ready-to-deploy `Fusion360Exporter-main.zip`.

The fork is based on upstream [aconz2/Fusion360Exporter](https://github.com/aconz2/Fusion360Exporter) `20251223.1`; upstream tags its versions with `YYYYMMDD.N` ([tags page](https://github.com/aconz2/Fusion360Exporter/tags)).

# Usage

1) Goto Scripts and Add-Ins
2) Select Exporter from "My Scripts"
3) Hit Run. It will take a second to display the options panel as it is fetching your list of projects.
4) After selecting your options and hitting okay, **your computer will be unusable**. The script will be potentially opening and exporting a lot of documents and each time it opens one, Fusion likes to make itself the active window which means you can't just have this run in the background (as far as I know).

# Options

1) Directory: This defaults to a folder called Fusion360Exports on your desktop. Next to it is a **Browse…** button that opens the standard folder-selection dialog; the selected folder is created automatically (together with any missing parents) if it does not exist yet
2) File types: Select the export file types you want for each file. See [File Types](#FileTypes)
3) Download Open Folder: Uses the current folder in the Data Panel as the starting folder to initiate an export. See [Projects/Folders](#ProjectsFolders)
4) Projects: Select the projects (or folders) you want to operate on
    * Show Project Folders: Instead of selecting whole projects, you can select specific folders. See [Projects/Folders](#ProjectsFolders)
5) Unhide All Bodies: Controls how hidden bodies are handled in the exports. It is a dropdown with three options:
    * [No] — do not unhide. Only visible bodies are exported (`f3d` always includes hidden bodies, regardless of this setting)
    * [Yes] — unhide all components and all bodies (recursively) before exporting, so the exported files contain all bodies
    * [Both] — export the design as-is first, then unhide and save a second set of exports with the `_all_bodies` suffix (eg `model_v3_all_bodies.stp`), only if the component actually has hidden bodies. For `f3d`, the thumbnail is taken while still hidden, so the as-is export happens regardless.
6) Export Sketches as DXF: Each sketch will get exported as dxf
7) Save Mesh Bodies as STL: Each mesh body will get exported as a binary `.stl` file. These STLs are written directly from the mesh geometry (not by the Fusion export manager) and are placed next to the sketches, in `<file>_v<N>/<component>/`, as `<mesh body>_v<N>.stl`
8) Subfolder Per Model: All files for a model — every format, the sketches, the mesh-body STLs, all versions — are placed together in a `<model name>/` subfolder instead of being spread flat across the folder hierarchy
9) Delete Old Versions (enabled by default): after each model is fully processed, stale artifacts are deleted from the export folder: files matching this script's own pattern `<model>_v<N>.<ext>` (known export extensions only) and sketch/STL version folders `<model>_v<N>/`, for every `N` older than the oldest version this run keeps (the latest, or the latest + the previous `n`). Only files/folders matching that exact naming pattern are touched — anything else is left alone. Old versions of a model are always kept when “Save ALL Versions” is on (there is nothing stale to clean), and a model that errored during the run is never cleaned. Artifacts of a version that is itself a dataFile still present in the same folder (e.g. the current `Model-A` v2 alongside the stale-looking `Model-A` v1) are never deleted, so they are not re-exported again on the next run.
10) Track Orphans (enabled by default): after the run, the backup is scanned for artifacts this script created in earlier runs that no longer have a cloud counterpart — typically a model deleted or renamed in Fusion whose exports stayed behind. Orphans are reported (log + summary window + `<export_directory>/EXPORT_ORPHAN_REPORT.txt` with full paths, sizes and dates), never deleted automatically. See the orphan check note in the Language section below
11) Versions: Control how many versions are exported. See [Versions](#Versions)
12) Version Separator Is Space: Controls which character `_` or ` ` (space) is used between the name and version (ie. `name_v42.stl` or `name v42.stl`). Defaults to the original `_` and checking this will use ` ` (space) to better match Fusion.
13) Export Non-Design Files: If true, all [non-design files](https://help.autodesk.com/view/PLM/ENU/?guid=UG-ATTTAB-ATTACHMENTS) will be exported. Note that only the latest version is exported, but the version number is still appended to the file name (eg `drawing_v3.pdf`).

The last run's settings are loaded by default (if they exist). They are stored next to the `Exporter.py` file on your file system in a file called `last_settings.json`. In "My Scripts", you can right-click "Exporter" and then "Open file location" to get there. If you rename projects or folders you will have to reselect those projects.

# File Types

To export `f2d` files as `pdf` (this is the only available option; they cannot be downloaded as f2d), select `PDF` for the export type.

All other file types apply to `f3d`.

# Projects/Folders

If `Download Open Folder` is selected, the files will be saved with all parent folders created to match the structure in Fusion. For example, if `A/B/C` is the active folder, then we export everything in and beneath folder `C` and those get saved on your computer as `<export directory>/A/B/C/<file name etc>`

By default, selecting a project from `Export Projects` will go through every file in every folder recursively.

If you enable `Show Project Folders`, the `Export Projects` dropdown is populated with the top level folders (with an additional `<root>`) of each project. Selecting the `<root>` folder visits files in the project's root folder, but does not recurse. Selecting any other folder will visit all the files in that folder AND recurse into it.

# Versions

By default, only the latest version of each file will be exported. You can change this behavior to either
1) save all versions
2) save the previous `n` versions. (`n=0` corresponds to the default because `0` additional versions are saved)

# Operation

For each document in each selected project, it will check that there is a file named `<export directory>/<folder hierarchy>/<document name><version separator>v<version>.<file extension>` OR that file name with a few compressed/archived suffixes (see the code). With `Subfolder Per Model` enabled, that check happens inside the model's `<document name>/` subfolder instead (`<folder hierarchy>/<document name>/<document name>_v<version>.<file extension>`). If that file does not exist — or is stale, see File Time — it will open the document and do an export of it, then close it. If there are multiple formats to export, it will only open the document once. The exported file has its `Date Modified` attribute (or `mtime`) set to the modified date (time) of the document (see File Time section for additional info).

For sketches, it will create a folder hierarchy like `<export directory>/<folder hierarchy>/<document name>_v<version>/<component names ...>/<sketch name>.dxf`. Mesh-body STLs are placed alongside the sketches in the same folder, but with the version in the file name (`<mesh body name>_v<version>.stl`). With `Subfolder Per Model` enabled, this hierarchy is placed under `<document name>/` next to the model's export files.

Since document names might have invalid filename characters, we attempt to replace them with spaces. In order to avoid a false collision, if any chars are replaced, the document name will have 8 hexchars of sha256 hash of the original utf-8 encoded document name. Eg `model 1/2 \ * ? <morechars> ||` would be saved as `model 1 2        morechars    _29a6fecc_v1.f3d`

In some ways this is an export and in others, it is more of a sync, since it won't re-export files that already exist and it skips opening documents it doesn't need to (with the caveat being we always have to open every document when exporting sketches).

It will create a log file at `<export_directory>/<timestamp>.txt` that should have some more info if things go wrong.

# Language

The plugin UI, progress log, error report, and final summary window follow the **Language** dropdown at the top of the options panel. The list mirrors the languages available in Fusion (English, Русский, 简体中文, 繁體中文, Čeština, Français, Deutsch, Magyar, Italiano, 日本語, 한국어, Polski, Português (Brasil), Español, Türkçe); the default is **English**. Switching the language rebuilds the open dialog live — every current selection (directory, formats, projects, checkboxes, version settings) is kept — and the choice is stored in `last_settings.json` like every other setting; the Scripts-panel button name/tooltip is also created in the saved language.

Model, sketch, and body names in any language work fine: `sanitize_filename` only replaces characters Windows forbids in file names (`: \ / * ? < > | "`) with spaces, appending a short hash so two names that differ only in those characters stay distinct. Everything else — Cyrillic, CJK, «ёлочки», commas, dots — is kept as-is (`Деталь_v3.f3d`, `Втулка.с насечками_v5.f3d`). Settings are stored under stable `I.*` keys, so old `last_settings.json` files keep loading.

After the run completes, an **orphan check** (option `Track Orphans`, enabled by default) reports backup artifacts that no longer have a counterpart in the cloud: files matching this script's own naming pattern (`<name>_v<N>.<ext>` with known export extensions, including the `_all_bodies` suffix) or `<name>_v<N>/` sketch/STL version folders, found inside folders visited during the run but not produced or verified by it — typically a model that was deleted or renamed in Fusion while its export stayed behind. Orphans are listed in the log (the `ORPHAN CHECK` section header follows the selected language), in the final summary window (relative paths, up to 10 of each) and — never truncated — in `<export_directory>/EXPORT_ORPHAN_REPORT.txt`: the full list with absolute paths, file sizes and last-modified dates, grouped by folder, with version folders expanded to show everything inside. The report is rewritten on every run and deleted when no orphans are found (or when the option is switched off), so its presence always means "orphans were found in the last run". Nothing is ever deleted automatically. Folders that were not visited this run (eg a partial project selection) and files outside the naming pattern are ignored — same rule as Delete Old Versions.

# File Time

Starting in version `20240813.1`, newly exported files have their `Date Modified` (or `mtime`) attribute set to the document's modified time. If you didn't want this you could replace the `set_mtime` function with a noop (ie just `pass`) or open an issue if you think this should be more configurable. However, by default it will not update the `mtime` for files that already exist which have their `mtime` corresponding to when the file was exported, not when the document was modified. If you wanted to do a one-time synchronize for these times, look at the top of source for the variable `update_existing_file_times`. I'm leaving it off by default to avoid pointlessly setting it on every run. And you would need to run the one-time synchronize with all the file formats and projects and versions etc selected that correspond to all the files you want updated.

Folders' `mtime` are not handled.

# Limitations + Known Issues

1) Not sure what other file types are out there (simulation data maybe? etc) but it only handles `.f3d` documents
2) Hidden bodies are included in `f3d` exports but not in the other formats. Use the "Unhide All Bodies" option: [Yes] unhides everything before exporting, [Both] also writes a separate `_all_bodies` export set
3) Image renders might cause an error. See [#4](https://github.com/aconz2/Fusion360Exporter/issues/4)
4) Cloud solves might cause an error. See [#3](https://github.com/aconz2/Fusion360Exporter/issues/3)

# Saved Settings

To easily run the same settings repeatedly, you can copy-paste the `Template` folder in `UserScripts` so that you have `UserScripts/YourScriptName/YourScriptName.{py,manifest}`. Then, open up a log file of a run that you want to replicate and copy paste the JSON blob at the beginning into `YourScriptName.py`. Then add this into Fusion as a script and run normally.

Note that we store project and folder id's, so renaming a project/folder will not break your backup script. But if you happen to replace the folder with a new one of the same name, it won't work.

You might run into an issue with the `VERSION_SEPARATOR` (whether it is export `file_v42.stl` or `file v42.stl`) if you are using saved settings.

# TODO (Maybe)

1) Saving electronics documents? these are `fbrd` files
2) Per-component export of `stl` (or other format); currently only the root component is exported with everything in it

# Credit

* Pulled the addition of `3mf` from [tavdog](https://github.com/tavdog/Fusion360Exporter)
* Problematic `"` in project names reported by TheShanMan
* Installation doc improvement reported by sqlBender
* Version ordering bug reported and diagnosed by loglow
* Non-design file support added by [raphael-bmec-co](https://github.com/raphael-bmec-co)
* f2d support and using active folder by robertkuyper
* bug fix by hiroloquy
* Figured out f3d thumbnails with Happy1Snappy

# Dev

Discussion about some changes are in issue [23](https://github.com/aconz2/Fusion360Exporter/issues/23) on folder output structure. I implemented most of those ideas in the `dev` branch some time ago -- including a way to write tests -- but never felt like it was a great change so it is abandoned.

