# -*- coding: utf-8 -*-
import os
import re
from pathlib import Path

workspace_game = Path("D:/llm/renpy_translate/workspace/game")
tl_base = Path("D:/llm/renpy_translate/workspace/game/tl/ukrainian")
tl_base.mkdir(parents=True, exist_ok=True)

SKIP_DIRS = {"Backend", "cache", "saves", "tl", "images", "audio", "fonts", "gui"}
SKIP_FILES = {"gui.rpy", "options.rpy", "dev_labels.rpy", "copy_paste.rpy"}

count = 0
for root, dirs, files in os.walk(workspace_game):
    dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
    for filename in files:
        if not filename.endswith(".rpy"):
            continue
        if filename in SKIP_FILES:
            continue
        rpy_path = Path(root) / filename
        rel_path = rpy_path.relative_to(workspace_game)
        tl_path = tl_base / rel_path
        try:
            with open(rpy_path, encoding="utf-8-sig") as f:
                content = f.read()
        except Exception as e:
            print("  Skip %s: %s" % (rel_path, e))
            continue
        lines = content.splitlines()
        dialogue_items = []
        string_items = []
        for i, line in enumerate(lines):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith(("$", "init", "define", "default", "python")):
                continue
            # Dialogue pattern with speaker: allow leading whitespace
            match = re.match(r'^\s*(\w+)\s+"((?:\\.|[^"\\])*)"\s*:?', line)
            if match:
                speaker = match.group(1)
                text = match.group(2)
                if text and not text.startswith("["):
                    dialogue_items.append((speaker, text, i))
                continue
            # Standalone string literal (narration)
            match = re.match(r'^\s*"((?:\\.|[^"\\])*)"\s*$', line)
            if match:
                text = match.group(1)
                if text and not text.startswith("["):
                    string_items.append((text, i))
        if not dialogue_items and not string_items:
            continue
        tl_path.parent.mkdir(parents=True, exist_ok=True)
        with open(tl_path, "w", encoding="utf-8") as f:
            f.write("# Generated translation template for %s\n" % rel_path)
            f.write("# DO NOT EDIT THIS HEADER\n\n")
            if dialogue_items:
                f.write("translate ukrainian %s:\n" % rel_path.stem)
                for speaker, text, line_no in dialogue_items:
                    f.write("    # %s \"%s\"\n" % (speaker, text.replace('"', '\\"')))
                    f.write("    %s \"\"\n" % speaker)
                f.write("\n")
            if string_items:
                f.write("translate ukrainian strings:\n")
                for text, line_no in string_items:
                    f.write("    old \"%s\"\n" % text.replace('"', '\\"'))
                    f.write("    new \"\"\n")
                f.write("\n")
        count += 1
        print("  Created template: %s" % rel_path)
print("templates: %d files created" % count)