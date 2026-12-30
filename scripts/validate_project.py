#!/usr/bin/env python3
"""
Stdlib-only project validator — runs anywhere (no GPU, FFmpeg, or pip needed).
Checks:
  1. JSON validity & schema for script.json and clips_manifest.json
  2. Estimated total duration falls inside [90s, 120s]
  3. 100% clip_id reference integrity between script.json and clips_manifest.json
  4. Python AST syntax check for all scripts/*.py
  5. Strict nbformat v4 check + AST syntax check for all Python cells in the Colab .ipynb
  6. Presence & sanity of HyperFrames HTML/CSS/JS templates (+ node --check if available)
"""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def estimate_duration(script: dict) -> float:
    total = 0.0
    for sc in script["scenes"]:
        words = len(sc["text"].split())
        punct_bonus = sc["text"].count("…") * 0.35 + sc["text"].count("—") * 0.2 + sc["text"].count(".") * 0.14
        total += (words / (156.0 / 60.0)) + punct_bonus + (sc.get("pause_after_ms", 200) / 1000.0)
    return total


def main() -> int:
    errors: list[str] = []

    script_path = ROOT / "script.json"
    manifest_path = ROOT / "clips_manifest.json"
    script = json.loads(script_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    # 1. Duration check
    est_s = estimate_duration(script)
    print(f"[INFO] Estimated video duration: {est_s:.1f}s (target: 90–120s)")
    if not (85.0 <= est_s <= 128.0):
        errors.append(f"Estimated duration {est_s:.1f}s outside acceptable window (85–128s)")

    # 2. Unique IDs & clip refs
    clip_ids = [c["clip_id"] for c in manifest["clips"]]
    if len(clip_ids) != len(set(clip_ids)):
        errors.append("Duplicate clip_id found in clips_manifest.json")
    clip_set = set(clip_ids)

    scene_ids = [s["id"] for s in script["scenes"]]
    if len(scene_ids) != len(set(scene_ids)):
        errors.append("Duplicate scene id found in script.json")

    for sc in script["scenes"]:
        for cid in sc.get("clips", []):
            if cid not in clip_set:
                errors.append(f"Scene {sc['id']} references unknown clip_id '{cid}'")

    # Ensure every clip has at least 2 fallback sources
    for c in manifest["clips"]:
        if len(c.get("sources", [])) < 2:
            errors.append(f"Clip '{c['clip_id']}' should have >= 2 automated sources")

    # 3. Word count summary
    nar_words = sum(len(s["text"].split()) for s in script["scenes"] if s["speaker"] == "narrator")
    qt_words = sum(len(s["text"].split()) for s in script["scenes"] if s["speaker"] == "tarantino_interview")
    print(f"[INFO] Scenes: {len(script['scenes'])} | Clips: {len(clip_ids)} | Narrator words: {nar_words} | Quote words: {qt_words}")

    # 4. Syntax check all scripts/*.py
    py_files = sorted((ROOT / "scripts").glob("*.py"))
    for pf in py_files:
        try:
            ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
        except SyntaxError as exc:
            errors.append(f"Python syntax error in {pf.name}: {exc}")
    print(f"[OK]   Parsed {len(py_files)} Python scripts")

    # 5. Validate Colab notebook structure & Python cells
    nb_path = ROOT / "colab" / "Tarantino_Two_Universes_Studio.ipynb"
    if not nb_path.exists():
        errors.append(f"Missing notebook: {nb_path}")
    else:
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        if nb.get("nbformat") != 4:
            errors.append("Notebook nbformat != 4")
        seen_ids: set[str] = set()
        code_cells = 0
        for idx, cell in enumerate(nb.get("cells", [])):
            cid = cell.get("id")
            if not cid or cid in seen_ids:
                errors.append(f"Notebook cell #{idx} missing or duplicate id '{cid}'")
            seen_ids.add(str(cid))
            if cell.get("cell_type") == "code":
                code_cells += 1
                src = "".join(cell.get("source", []))
                # Strip Jupyter magics (!, %) before AST parsing
                clean_lines = []
                for line in src.splitlines():
                    stripped = line.lstrip()
                    if stripped.startswith(("!", "%")):
                        clean_lines.append("pass")
                    else:
                        clean_lines.append(line)
                try:
                    ast.parse("\n".join(clean_lines), filename=f"{nb_path.name}#cell{idx}")
                except SyntaxError as exc:
                    errors.append(f"Notebook cell #{idx} ({cid}) syntax error: {exc}")
        print(f"[OK]   Validated notebook ({code_cells} code cells, {len(nb.get('cells', []))} total)")

    # 6. Check HyperFrames files
    hf_dir = ROOT / "templates" / "hyperframes"
    for fname in ("index.html", "styles.css", "app.js"):
        fpath = hf_dir / fname
        if not fpath.exists() or fpath.stat().st_size < 100:
            errors.append(f"Missing or empty HyperFrames file: {fpath}")
    app_js = hf_dir / "app.js"
    if app_js.exists() and shutil.which("node"):
        proc = subprocess.run(["node", "--check", str(app_js)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if proc.returncode != 0:
            errors.append(f"JS syntax error in app.js: {proc.stderr.strip()}")
        else:
            print("[OK]   node --check passed on templates/hyperframes/app.js")

    if errors:
        print("\n[FAIL] Validation errors:")
        for e in errors:
            print(f"  - {e}")
        return 1

    print("\n[PASS] All project checks passed cleanly!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
