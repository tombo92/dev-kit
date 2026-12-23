extends SceneTree
## Lädt jede Szene, Ressource und jedes Skript des Projekts und prüft, ob jeder
## res://-Pfad im Text existiert. Findet, was die Unit-Tests nicht anfassen:
## gelöschte Dateien, kaputte Szenen, Skripte mit Fehlern.
##
##   godot --headless --path godot -s /pfad/check_resources.gd
##
## Vorher einmal `--import` laufen lassen.

const LOADED := ["tscn", "scn", "tres", "res", "gd", "gdshader"]
const TEXT := ["tscn", "tres", "gd", "gdshader", "json", "cfg", "godot"]
## Pfade mit Platzhaltern (%s, {id}) oder nur ein Ordnerpräfix sind hier nicht prüfbar.
const PATH_PATTERN := "[\"'](res://[^\"'%{}\\s]+\\.[a-z0-9]+)(?:::[^\"']*)?[\"']"


class Collector:
	extends Logger
	var errors: PackedStringArray = []

	func _log_error(
		_function: String,
		file: String,
		line: int,
		code: String,
		rationale: String,
		_editor_notify: bool,
		error_type: int,
		_backtraces: Array[ScriptBacktrace]
	) -> void:
		if error_type != ERROR_TYPE_WARNING:
			errors.append("%s (%s:%d)" % [rationale if rationale else code, file, line])


var _problems: PackedStringArray = []


func _initialize() -> void:
	var collector := Collector.new()
	OS.add_logger(collector)
	var files := _files("res://")
	var loaded := 0
	for path in files:
		if path.get_extension() in LOADED and path != get_script().resource_path:
			loaded += 1
			_load(path, collector)
	OS.remove_logger(collector)
	var refs := _check_references(files)
	for problem in _problems:
		print("FAIL ", problem)
	print("%d Dateien geladen, %d Pfade geprüft, %d Fehler" % [loaded, refs, _problems.size()])
	quit(1 if _problems or loaded == 0 else 0)


func _files(dir: String) -> PackedStringArray:
	var out: PackedStringArray = []
	if FileAccess.file_exists(dir.path_join(".gdignore")):
		return out
	for name in DirAccess.get_files_at(dir):
		out.append(dir.path_join(name))
	for name in DirAccess.get_directories_at(dir):
		if not name.begins_with("."):
			out.append_array(_files(dir.path_join(name)))
	return out


func _load(path: String, collector: Collector) -> void:
	collector.errors.clear()
	var resource := ResourceLoader.load(path)
	if resource == null:
		_problems.append("%s: lässt sich nicht laden" % path)
	elif resource is PackedScene:
		var node: Node = resource.instantiate()
		if node == null:
			_problems.append("%s: lässt sich nicht erzeugen" % path)
		else:
			node.free()
	for error in collector.errors:
		_problems.append("%s: %s" % [path, error])


func _check_references(files: PackedStringArray) -> int:
	var pattern := RegEx.create_from_string(PATH_PATTERN)
	var count := 0
	for path in files:
		if path.get_extension() not in TEXT:
			continue
		for found in pattern.search_all(FileAccess.get_file_as_string(path)):
			var target := found.get_string(1)
			count += 1
			if not FileAccess.file_exists(target) and not ResourceLoader.exists(target):
				_problems.append("%s: %s gibt es nicht" % [path, target])
	return count
