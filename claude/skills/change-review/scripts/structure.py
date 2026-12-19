#!/usr/bin/env python3
"""Split the code under review into elements, so that a review can say which it looked at.

An element is the smallest named part of a file that ctags or the layout shows:
a function, method, type or constant, a Terraform block, a Markdown section, a
YAML key down to the second level, a top-level JSON key. Its unit name is
`<path>#<name>`, with nested names joined by dots (Markdown: by ` > `). What
belongs to no element is `<path>#~rest`; a file with no elements, a binary, a
lock file, a deleted or only renamed file is `<path>#~file`. So every changed
line belongs to exactly one unit, by construction.

Nothing here is inferred by a model. Two things are approximate:
- Relations are found by name: an element that uses the name of a changed one
  (caller), an element whose name a changed line uses (callee), a document
  section that mentions it (mention). A use counts only where the file can see
  the definition: the same directory or an import of it, as the language has it
  (`sees`). Uses inside comments and strings do not count. A name that more than
  MAX_USERS elements use, or that more than MAX_DEFINITIONS visible definitions
  share, is only counted, under `skipped`.
- Where ctags gives no end line, the end is found by matching brackets, or,
  failing that, is the line before the next element.

Usage:
  structure.py TREE OUT_JSON --patch DIFF_PATCH [--related-axis N]
  structure.py TREE OUT_JSON --files FILES_TXT  [--related-axis N]

TREE is the checkout that holds the post-change state. It is read, never
changed, and none of its code or configuration runs: ctags starts with
--options=NONE, because it otherwise obeys a `.ctags.d` in the tree it reads,
which can make it write files.
--patch lists as changed what the diff touches, deleted elements included (from
the old blobs the diff names, when the repository has them). --files lists as
changed every element of the named files (code mode).

OUT_JSON: {related_axis, changed: [{unit, path, name, kind, parent, lines,
deleted}], related: [{unit, ..., via: [{unit, relation}]}], files: {path: [every
element of the file, with lines and hash]}, skipped, summary}.
Prints the summary. Exit: 0 done; 2 unreadable input.
"""
import argparse
import bisect
import collections
import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

MAX_DEFINITIONS = 3
MAX_USERS = 20
MAX_MENTIONS = 5
MAX_RELATED = 40
MAX_PER_FILE = 100
MAX_BYTES = 2_000_000
REST, FILE = "~rest", "~file"

CODE = {  # ctags language: (family, kinds that are elements)
    "Go": ("go", {"func", "struct", "interface", "type", "talias", "const", "var"}),
    "TypeScript": ("js", {"function", "class", "method", "generator", "interface", "enum", "alias", "constant",
                          "variable", "namespace"}),
    "JavaScript": ("js", {"function", "class", "method", "generator", "getter", "setter", "constant", "variable"}),
    "Python": ("py", {"class", "function", "member", "variable"}),
    "Terraform": ("tf", {"resource", "data", "module", "variable", "output", "provider", "local"}),
    "Sh": ("sh", {"function"}),
    "Make": ("make", {"target", "macro"}),
    "SQL": ("sql", {"table", "view", "function", "procedure", "trigger", "type"}),
    "Java": ("jvm", {"class", "interface", "enum", "method"}),
    "Kotlin": ("jvm", {"class", "interface", "object", "method", "constant", "variable"}),
    "Ruby": ("rb", {"class", "module", "method", "singletonMethod"}),
    "Rust": ("rs", {"function", "struct", "enum", "interface", "implementation", "module", "method", "macro"}),
    "Protobuf": ("proto", {"message", "enum", "service", "rpc"}),
    "Markdown": (None, {"chapter", "section", "subsection", "subsubsection", "l4subsection", "l5subsection"}),
    "JSON": (None, set()),
}
EXTENSIONS = {".go": "Go", ".ts": "TypeScript", ".tsx": "TypeScript", ".mts": "TypeScript", ".js": "JavaScript",
              ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".py": "Python", ".tf": "Terraform",
              ".sh": "Sh"}
CALLABLE = {"func", "function", "method", "member", "generator", "getter", "setter", "constant", "variable", "const",
            "var"}
QUALIFYING = {"class", "struct", "interface", "enum", "namespace", "module", "object", "implementation", "service",
              "message", "chapter", "section", "subsection", "subsubsection", "l4subsection"}
BRACKETS = {"js": "{}()[]", "tf": "{}()[]", "sh": "{}", "go": "{}()", "jvm": "{}", "rs": "{}()", "proto": "{}"}
LINE_COMMENT = {"tf": ("#", "//"), "sh": ("#",)}
CTAGS = ["--options=NONE", "--quiet=yes", "--links=no", "--output-format=json", "--fields=+neKSl",
         "--map-TypeScript=+.tsx", "--map-TypeScript=+.mts", "--map-TypeScript=+.cts",
         "--map-JavaScript=+.jsx", "--map-JavaScript=+.mjs", "--map-JavaScript=+.cjs", "-f", "-", "-L", "-"]
YAML = re.compile(r"\.ya?ml(\.j2|\.tmpl)?$")
LOCK = re.compile(r"(^|/)(go\.sum|[^/]*[-.]lock(\.[a-z]+)?|[^/]*lock\.(json|ya?ml)|[^/]*\.(min\.(js|css)|snap|map|svg))$")
LEADING = re.compile(r"\s*(//|#(?!!)|/\*|\*|@\w|--\s)")
CONTINUES = re.compile(r"(=>?|[,(\[{&|?:+<]|\bextends|\bimplements)\s*$")
CONTINUED = re.compile(r"\s*([.?:|&=){]|extends\b|implements\b)")
IMPORT = re.compile(r"\s*(import\b|export\b.*\bfrom\b|\}\s*from\b|from\s+\S+\s+import\b|\"[^\"]+\"\s*$)")
WORD = re.compile(r"[A-Za-z_$][\w$]*")
STRING = re.compile(r"""\"(?:[^"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'""")
JS_IMPORT = re.compile(r"""\b(?:import|export)\b([^;'"]*?)\bfrom\s*['"]([^'"]+)['"]""")
SHOWN = ("unit", "path", "name", "kind", "parent")


def git(tree, *args):
    p = subprocess.run(["git", "-C", tree, *args], capture_output=True, check=False)
    return p.returncode, p.stdout


# ---- the diff ----------------------------------------------------------------

def unquote(name):
    """Undo git's C-style quoting of a path."""
    if not (name.startswith('"') and name.endswith('"')):
        return name
    plain = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
    out, body, i = bytearray(), name[1:-1], 0
    while i < len(body):
        if body[i] != "\\":
            out += body[i].encode()
            i += 1
        elif body[i + 1] in plain:
            out.append(plain[body[i + 1]])
            i += 2
        else:
            out.append(int(body[i + 1:i + 4], 8))
            i += 4
    return out.decode("utf-8", "replace")


def parse_patch(text):
    """[{old, new, old_blob, added: {new line}, removed: {old line}, at: {new line a removal sits before}}]"""
    files, cur = [], None
    old = new = old_left = new_left = 0
    for line in text.split("\n"):
        if old_left > 0 or new_left > 0:
            mark = line[:1]
            if mark == "\\":
                continue
            if mark == "+":
                cur["added"].add(new)
            elif mark == "-":
                cur["removed"].add(old)
                cur["at"].add(new)
            if mark != "+":
                old, old_left = old + 1, old_left - 1
            if mark != "-":
                new, new_left = new + 1, new_left - 1
        elif line.startswith("diff --git "):
            cur = {"old": None, "new": None, "old_blob": None, "added": set(), "removed": set(), "at": set()}
            # Ambiguous only for a name that holds " b/"; the lines below then correct it.
            m = re.match(r'diff --git (?:"a/.*"|a/.*) ("b/.*"|b/.*)$', line)
            cur["new"] = cur["old"] = unquote(m[1])[2:] if m else None
            files.append(cur)
        elif cur is None:
            continue
        elif m := re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line):
            old, old_left, new, new_left = int(m[1]), int(m[2] or 1), int(m[3]), int(m[4] or 1)
            # A side with no lines names the line before the hunk.
            old, new = old + (old_left == 0), new + (new_left == 0)
        elif m := re.match(r"index ([0-9a-f]+)\.\.", line):
            cur["old_blob"] = None if set(m[1]) == {"0"} else m[1]
        elif line.startswith("--- "):
            name = unquote(line[4:].rstrip("\t"))
            cur["old"] = None if name == "/dev/null" else name[2:]
        elif line.startswith("+++ "):
            name = unquote(line[4:].rstrip("\t"))
            cur["new"] = None if name == "/dev/null" else name[2:]
        elif line.startswith("deleted file"):
            cur["new"] = None
        elif line.startswith("new file"):
            cur["old"] = None
        elif line.startswith("rename from "):
            cur["old"] = unquote(line[len("rename from "):])
        elif line.startswith("rename to "):
            cur["new"] = unquote(line[len("rename to "):])
    return files


# ---- elements of one file ----------------------------------------------------

def run_ctags(exe, root, paths):
    """{path: [tag]}. Names are passed with a leading ./, so none reads as an option."""
    out = collections.defaultdict(list)
    if not exe or not paths:
        return out
    listed = "".join(f"./{p}\n" for p in paths if "\n" not in p)
    p = subprocess.run([exe, *CTAGS], input=listed.encode(), capture_output=True, cwd=root, check=False)
    for line in p.stdout.splitlines():
        try:
            tag = json.loads(line)
        except ValueError:
            continue
        if tag.get("_type") == "tag" and "line" in tag:
            out[tag["path"][2:]].append(tag)
    return out


def block_end(lines, start, family):
    """Last line of the statement or block that begins at `start` (1-based), or None when it never closes."""
    if family not in BRACKETS:
        return None
    opening, closing = BRACKETS[family][::2], BRACKETS[family][1::2]
    comment_marks = LINE_COMMENT.get(family, ("//",))
    depth, quote, comment = 0, None, False
    templates = []  # bracket depths at which a template literal's ${ } closes
    for n in range(start, len(lines) + 1):
        line, i = lines[n - 1], 0
        while i < len(line):
            two, c = line[i:i + 2], line[i]
            if comment:
                if two == "*/":
                    comment, i = False, i + 1
            elif quote:
                if c == "\\":
                    i += 1
                elif quote == "`" and family == "js" and two == "${":
                    templates.append(depth)
                    depth, quote, i = depth + 1, None, i + 1
                elif c == quote:
                    quote = None
            elif two == "/*" and family != "sh":
                comment, i = True, i + 1
            elif line.startswith(comment_marks, i) and (i == 0 or line[i - 1] in " \t;{}(),"):
                break
            elif c in "\"'" or (c == "`" and family in ("js", "go")):
                quote = c
            elif c in opening:
                depth += 1
            elif c in closing:
                depth -= 1
                if templates and depth == templates[-1]:
                    templates.pop()
                    quote = "`"
                if depth < 0:
                    return None
            i += 1
        if quote in ('"', "'"):
            quote = None
        if depth == 0 and not quote and not comment:
            following = next((x for x in lines[n:n + 3] if x.strip()), "")
            if not CONTINUES.search(re.sub(r"\s+//.*$", "", line)) and not CONTINUED.match(following):
                return n
    return None


def tagged_elements(lines, tags):
    found = []
    for t in sorted(tags, key=lambda t: t["line"]):
        language, scope_kind = t.get("language"), t.get("scopeKind")
        family, kinds = CODE.get(language, (None, set()))
        if language == "JSON":
            if scope_kind:
                continue
        elif t["kind"] not in kinds or scope_kind in CALLABLE:
            continue
        parent = None
        if scope_kind in QUALIFYING:
            parent = t["scope"].replace('""', " > ") if language == "Markdown" else t["scope"].split(".")[-1]
        found.append({"name": t["name"], "kind": t["kind"], "parent": parent, "line": t["line"], "start": t["line"],
                      "end": t.get("end") or block_end(lines, t["line"], family),
                      "joiner": " > " if language == "Markdown" else "."})
    starts = [f["line"] for f in found]
    for f in found:
        if f["end"] is None:
            k = bisect.bisect_right(starts, f["line"])
            f["end"] = max(f["line"], starts[k] - 1 if k < len(starts) else len(lines))
    ends = sorted(f["end"] for f in found)
    for f in found:
        # A comment or decorator right above an element belongs to it.
        k = bisect.bisect_left(ends, f["line"])
        taken = ends[k - 1] if k else 0
        while f["joiner"] == "." and f["start"] - 1 > taken and LEADING.match(lines[f["start"] - 2]):
            f["start"] -= 1
    outer = [g for g in found if g["kind"] in CALLABLE and g["end"] > g["line"]]
    return [f for f in found if not any(g["line"] < f["line"] and f["end"] <= g["end"] for g in outer)]


def yaml_elements(lines):
    """Keys of the first two levels; `---` starts another document."""
    found, doc, stack, block = [], 0, [], None
    for n, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith(("#", "{%", "{{")):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if block is not None:
            if indent > block:
                continue
            block = None
        if line.startswith("---"):
            doc, stack = doc + (bool(found) or doc > 0), []
            continue
        m = re.match(r"""\s*("[^"]+"|'[^']+'|[^\s#'"\[\]{},&*!|>%@`-][^:#]*?|[\w./-]+)\s*:(\s|$)""", line)
        if not m or line.lstrip().startswith("- "):
            continue
        if re.search(r":\s+[|>][+-]?\d*\s*(#.*)?$", line):
            block = indent
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, m[1].strip("'\"")))
        if len(stack) <= 2:
            prefix = f"[{doc + 1}]" if doc else ""
            found.append({"name": stack[-1][1] if len(stack) == 2 else prefix + stack[0][1], "kind": "key", "line": n,
                          "start": n, "parent": prefix + stack[0][1] if len(stack) == 2 else None, "joiner": "."})
    for i, f in enumerate(found):
        f["end"] = next((g["line"] - 1 for g in found[i + 1:] if f["parent"] or not g["parent"]), len(lines))
    return found


def elements(path, lines, tags):
    """[{unit, path, name, simple, kind, parent, line, start, end}], no two with the same unit."""
    if LOCK.search(path):
        return []
    seen, out = collections.Counter(), []
    for f in yaml_elements(lines) if YAML.search(path) else tagged_elements(lines, tags):
        joiner = f.pop("joiner")
        name = re.sub(r"\s+", " ", f"{f['parent']}{joiner}{f['name']}" if f["parent"] else f["name"])
        seen[name] += 1
        if seen[name] > 1:
            name += f"~{seen[name]}"
        out.append({**f, "simple": f["name"], "name": name, "path": path, "unit": f"{path}#{name}"})
    return out


class Source:
    """The elements of every file of the tree, split on demand."""

    def __init__(self, tree, exe):
        self.tree, self.exe, self.cache = tree, exe, {}
        code, listed = git(tree, "ls-files", "-z", "-c", "-o", "--exclude-standard")
        if code:
            raise OSError(f"{tree} is not a git checkout")
        self.paths = [p for p in dict.fromkeys(listed.decode("utf-8", "replace").split("\0")) if p and self.plain(p)]
        self.tags = run_ctags(exe, tree, [p for p in self.paths if not LOCK.search(p)])

    def plain(self, path):
        full = os.path.join(self.tree, path)
        return not os.path.islink(full) and os.path.isfile(full) and os.path.getsize(full) <= MAX_BYTES

    def file(self, path):
        """(lines, elements); lines is None for a file that is no text."""
        if path not in self.cache:
            lines = None
            if self.plain(path):
                with open(os.path.join(self.tree, path), "rb") as fh:
                    raw = fh.read()
                if b"\0" not in raw[:8000]:
                    lines = raw.decode("utf-8", "replace").split("\n")
            self.cache[path] = (lines, elements(path, lines, self.tags.get(path, [])) if lines else [])
        return self.cache[path]

    @functools.cached_property
    def definitions(self):
        """{(family, name): {(path, parent, name, line)}} of every code element."""
        out = collections.defaultdict(set)
        for path, tags in self.tags.items():
            for t in tags:
                family, kinds = CODE.get(t.get("language"), (None, set()))
                if family and t["kind"] in kinds and t.get("scopeKind") not in CALLABLE:
                    parent = t["scope"].split(".")[-1] if t.get("scopeKind") in QUALIFYING else None
                    out[family, t["name"]].add((path, parent, t["name"], t["line"]))
        return out

    def defined_at(self, sources, name):
        """True when one of the import sources' last parts is itself the file of a definition of `name`."""
        stems = {os.path.basename(d[0]).split(".")[0] for d in self.definitions.get(("js", name), ())}
        return bool(stems & {x.split(".")[0] for x in sources})


def family_of(path):
    return CODE.get(EXTENSIONS.get(os.path.splitext(path)[1]), (None, None))[0]


def innermost(units, line):
    inside = [u for u in units if u["start"] <= line <= u["end"]]
    return min(inside, key=lambda u: (u["end"] - u["start"], -u["line"])) if inside else None


def unit_at(path, units, line):
    u = innermost(units, line)
    return u["unit"] if u else f"{path}#{REST if units else FILE}"


def spans(numbers):
    out = []
    for n in sorted(numbers):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out


def described(path, lines, units):
    """Every unit of a file with the lines that are its own, and their hash. Together they cover the file."""
    own = collections.defaultdict(list)
    for n in range(1, len(lines) + 1):
        own[unit_at(path, units, n)].append(n)
    info = {u["unit"]: u for u in units}
    out = []
    for unit, numbers in own.items():
        text = "\n".join(s for n in numbers if (s := lines[n - 1].rstrip()))
        u = info.get(unit, {"name": REST if units else FILE, "kind": "rest" if units else "file", "parent": None})
        out.append({"unit": unit, "path": path, "name": u["name"], "kind": u["kind"], "parent": u["parent"],
                    "lines": spans(numbers), "hash": hashlib.sha256(text.encode()).hexdigest()[:16]})
    return out


# ---- what changed ------------------------------------------------------------

def whole_file(path, deleted=False):
    return {"unit": f"{path}#{FILE}", "path": path, "name": FILE, "kind": "file", "parent": None, "lines": [],
            "deleted": deleted}


def old_elements(src, path, blob):
    """The elements a file had before the change, or [] when the old blob is not here."""
    code, raw = git(src.tree, "cat-file", "blob", blob) if blob else (1, b"")
    if code or b"\0" in raw[:8000] or len(raw) > MAX_BYTES:
        return []
    with tempfile.TemporaryDirectory() as tmp:
        # ctags tells the language by the name; a name made here cannot leave the directory.
        ext = re.search(r"(\.[A-Za-z0-9]+)+$", os.path.basename(path))
        name = "old" + ext[0] if ext else "Makefile" if path.endswith("Makefile") else "old"
        with open(os.path.join(tmp, name), "wb") as fh:
            fh.write(raw)
        tags = run_ctags(src.exe, tmp, [name])[name]
    return elements(path, raw.decode("utf-8", "replace").split("\n"), tags)


def touched_lines(f, lines, units):
    """The new lines a file's diff touches. A pure removal counts for the line it sits next to."""
    touched = {n for n in f["added"] if n <= len(lines)}
    for n in f["at"]:
        near = [x for x in (n, n - 1) if 1 <= x <= len(lines)]
        if near and not touched & set(near):
            touched.add(next((x for x in near if innermost(units, x)), near[0]))
    return touched


def changed_by_patch(src, text):
    """(changed units, [(element, the changed unit it stands under)], files collapsed into one unit)"""
    changed, named, collapsed = [], [], []
    for f in parse_patch(text):
        path = f["new"] or f["old"]
        if f["new"] is None:
            changed.append(whole_file(path, deleted=True))
            named += [(u, f"{path}#{FILE}") for u in old_elements(src, path, f["old_blob"])]
            continue
        lines, units = src.file(path)
        if lines is None or not (f["added"] or f["removed"]):
            changed.append(whole_file(path))
            continue
        now = {u["unit"] for u in units}
        gone = [u for u in old_elements(src, path, f["old_blob"]) if u["unit"] not in now
                and any(u["start"] <= n <= u["end"] for n in f["removed"])] if f["removed"] else []
        by_unit = collections.defaultdict(set)
        for n in touched_lines(f, lines, units):
            by_unit[unit_at(path, units, n)].add(n)
        info = {u["unit"]: u for u in described(path, lines, units)}
        here = [{**{k: info[x][k] for k in SHOWN}, "lines": spans(ns), "deleted": False} for x, ns in by_unit.items()]
        here += [{**{k: u[k] for k in SHOWN}, "lines": [], "deleted": True} for u in gone]
        keep(here, [u for u in units if u["unit"] in by_unit] + gone, path, changed, named, collapsed)
    return changed, named, collapsed


def changed_by_files(src, paths):
    changed, named, collapsed = [], [], []
    for path in paths:
        lines, units = src.file(path)
        here = [{**{k: u[k] for k in SHOWN}, "lines": u["lines"], "deleted": False}
                for u in described(path, lines, units)] if lines else [whole_file(path)]
        keep(here, units, path, changed, named, collapsed)
    return changed, named, collapsed


def keep(here, units, path, changed, named, collapsed):
    """Add one file's changed units, as a single unit when they are too many to list."""
    if len(here) > MAX_PER_FILE:
        collapsed.append({"path": path, "elements": len(here)})
        changed.append(whole_file(path))
        named += [(u, f"{path}#{FILE}") for u in units]
    else:
        changed += here
        named += [(u, u["unit"]) for u in units]


# ---- what it touches ---------------------------------------------------------

def telling(name):
    """A name that does not read as an ordinary word, so that its mention in prose means something."""
    return len(name) >= 6 and bool(re.search(r"[a-z][A-Z]|_|\d", name))


def code_words(text, family):
    """The identifiers of a line of code, without its strings and comments."""
    text = STRING.sub("", text)
    for mark in LINE_COMMENT.get(family, ("#",) if family in ("py", "make", "rb") else ("//",)):
        text = text.split(mark, 1)[0]
    return set() if text.lstrip().startswith(("*", "/*")) else {w for w in WORD.findall(text) if len(w) >= 4}


def sees(src, path, family, definition):
    """True when code in `path` can mean this definition, (path, parent, name), by its name alone."""
    place, parent, name = definition
    here, there = os.path.dirname(path), os.path.dirname(place)
    if path == place:
        return True
    text = "\n".join(src.file(path)[0] or [])
    if family == "go":
        return here == there or (name[:1].isupper() and f'/{there}"' in text)
    if family == "js":
        stem = os.path.basename(place).split(".")[0]
        near = os.path.basename(there) if stem == "index" else stem
        imported = [(set(WORD.findall(m[1])), m[2].rsplit("/", 1)[-1]) for m in JS_IMPORT.finditer(text)]
        hits = [source for found, source in imported if {name, parent} & found]
        # An import through an index file names the directory or the package, not the file.
        return any(x.split(".")[0] == near for x in hits) or bool(hits) and not src.defined_at(hits, name)
    if family == "py":
        stem = os.path.basename(there) if place.endswith("__init__.py") else os.path.basename(place)[:-3]
        return bool(re.search(rf"^\s*(from\s+\S*\b{re.escape(stem)}|import\s.*\b{re.escape(stem)})\b", text, re.MULTILINE))
    return here == there


def grep(src, words):
    """Yield (path, line number, text) of every line of the tree that holds one of the words."""
    if not words:
        return
    with tempfile.NamedTemporaryFile("w", encoding="utf-8") as fh:
        fh.write("\n".join(sorted(words)) + "\n")
        fh.flush()
        _, out = git(src.tree, "grep", "--no-color", "--untracked", "-n", "-w", "-F", "-I", "-z", "-f", fh.name)
    known = set(src.paths)
    for line in out.decode("utf-8", "replace").split("\n"):
        parts = line.split("\0", 2)
        if len(parts) == 3 and parts[0] in known and not LOCK.search(parts[0]):
            yield parts[0], int(parts[1]), parts[2]


def relations(src, changed, named):
    """(related units with their `via`, what was skipped)"""
    skipped = {"ambiguous": [], "widely_used": [], "dropped": 0}
    own = {c["unit"] for c in changed} | {u["unit"] for u, _ in named}
    gone = {c["unit"] for c in changed if c["deleted"]}
    wanted = collections.defaultdict(set)  # (family, name) -> {(definition, changed unit)}
    for u, unit in named:
        family = family_of(u["path"])
        if family and len(u["simple"]) >= 4 and WORD.fullmatch(u["simple"]):
            wanted[family, u["simple"]].add(((u["path"], u["parent"], u["simple"]), unit))

    users = collections.defaultdict(set)  # (relation, name, changed unit) -> units
    words = {name for _, name in wanted}
    for path, n, text in grep(src, words):
        family, document = family_of(path), path.endswith((".md", ".mdx"))
        if not (family or document) or IMPORT.match(text):
            continue
        hit = words & (set(WORD.findall(text)) if document else code_words(text, family))
        unit = unit_at(path, src.file(path)[1], n) if hit else None
        if unit is None or unit in own:
            continue
        for name in hit:
            for (other, wanted_name), targets in wanted.items():
                if wanted_name != name or (not telling(name) if document else other != family):
                    continue
                for definition, target in targets:
                    if document or sees(src, path, family, definition):
                        users["mention" if document else "caller", name, target].add(unit)
    via = collections.defaultdict(dict)  # unit -> {changed unit: relation}
    for (relation, name, target), units in users.items():
        if len(units) > (MAX_MENTIONS if relation == "mention" else MAX_USERS):
            skipped["widely_used"].append({"name": name, "unit": target, "relation": relation, "elements": len(units)})
            continue
        for unit in units:
            via[unit][target] = relation

    for c in changed:
        family = family_of(c["path"])
        lines = src.file(c["path"])[0] if family and not c["deleted"] else None
        used = {w for a, b in c["lines"] for s in (lines or [])[a - 1:b] if not IMPORT.match(s)
                for w in code_words(s, family)}
        for word in sorted(used):
            seen = [d for d in src.definitions.get((family, word), ()) if sees(src, c["path"], family, d[:3])]
            if len(seen) > MAX_DEFINITIONS:
                skipped["ambiguous"].append({"name": word, "unit": c["unit"], "definitions": len(seen)})
                continue
            for path, _, _, n in seen:
                u = next((x for x in src.file(path)[1] if x["line"] == n), None)
                if u and u["unit"] not in own:
                    via[u["unit"]].setdefault(c["unit"], "callee")

    order = ("caller", "callee", "mention")
    ranked = sorted(via.items(), key=lambda x: (not gone & set(x[1]), min(order.index(r) for r in x[1].values()),
                                                -len(x[1]), x[0]))
    skipped["dropped"] = max(0, len(ranked) - MAX_RELATED)
    related = []
    for unit, found in ranked[:MAX_RELATED]:
        path = unit.split("#", 1)[0]
        info = next(d for d in described(path, *src.file(path)) if d["unit"] == unit)
        related.append({**{k: info[k] for k in SHOWN}, "lines": info["lines"],
                        "via": [{"unit": t, "relation": r} for t, r in sorted(found.items())]})
    return related, skipped


def universal_ctags():
    exe = shutil.which("ctags")
    if not exe:
        return None
    p = subprocess.run([exe, "--options=NONE", "--list-features"], capture_output=True, check=False, text=True)
    return exe if re.search(r"^json\b", p.stdout, re.MULTILINE) else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tree")
    ap.add_argument("out")
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--patch")
    which.add_argument("--files")
    ap.add_argument("--related-axis", type=int, default=2)
    a = ap.parse_args()
    exe = universal_ctags()
    if not exe:
        print("warning: no Universal Ctags with JSON output; only YAML is split, every other file is one element",
              file=sys.stderr)
    try:
        src = Source(a.tree, exe)
        with open(a.patch or a.files, encoding="utf-8", errors="replace", newline="\n") as fh:
            text = fh.read()
    except OSError as e:
        print(f"unreadable: {e}", file=sys.stderr)
        return 2
    if a.patch:
        changed, named, collapsed = changed_by_patch(src, text)
    else:
        changed, named, collapsed = changed_by_files(src, [p for p in text.split("\n") if p])
    related, skipped = relations(src, changed, named)
    files = {}
    for path in dict.fromkeys(u["path"] for u in changed + related):
        lines, units = src.file(path)
        if lines:
            files[path] = described(path, lines, units)
    summary = {"changed": len(changed), "deleted": sum(c["deleted"] for c in changed), "related": len(related),
               "files": len({c["path"] for c in changed}), "collapsed": collapsed, "dropped": skipped["dropped"],
               "ctags": bool(exe)}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump({"related_axis": a.related_axis, "changed": changed, "related": related, "files": files,
                   "skipped": skipped, "summary": summary}, fh, ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
