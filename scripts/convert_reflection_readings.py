#!/usr/bin/env python3
"""Convert local student_reflections reading groups to an AskLit workspace draft.

No network, accounts, transcript data, or model credentials are read.
Upload the manifest's files into the indicated knowledge bases in Studio.
"""
import argparse
import json
import re
from pathlib import Path
import yaml


# Running as python scripts/convert_reflection_readings.py adds scripts/
# rather than the repository root to sys.path.
if not __package__:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asklit.participant_instructions import reading_links_markdown


REFLECTION_RUBRIC = (
    "Assess only the student's own turns against the assigned topic. "
    "Look for a specific connection to a reading passage or idea on reading weeks, "
    "or concrete event or peer observations (or an instructor-approved alternative) on observation weeks. "
    "Look for reasoning, a limitation or counterpoint, and engagement with the reflection question. "
    "Do not require reading citations on observation weeks. If evidence is missing, ask one focused question. "
    "Be strict but fair; do not supply a model reflection or claim a grade."
)


def convert(readings, weeks, title, model_preset=None):
    if not 1 <= len(weeks) <= 20 or len(set(weeks)) != len(weeks):
        raise ValueError("Choose 1–20 distinct week keys.")
    profiles, assignments, uploads = [], {}, []
    for week in weeks:
        if not re.fullmatch(r"[a-z0-9-]{1,100}", week):
            raise ValueError("Invalid week key.")
        folder = readings / week
        info = yaml.safe_load((folder / "metadata.yaml").read_text(encoding="utf-8"))
        question = "\n".join(str(q) for q in info.get("questions") or [])
        if not question.strip():
            raise ValueError(f"Missing reflection question for {week}.")
        prompt_file = folder / "prompt.txt"
        prompt = prompt_file.read_text(encoding="utf-8").strip() if prompt_file.exists() else info.get("prompt")
        if not prompt:
            raise ValueError(f"Missing coaching prompt for {week}.")
        files = sorted(folder.glob("*.pdf"))
        links = info.get("links") or []
        if not isinstance(links, list):
            raise ValueError(f"Expected a list of reading links for {week}.")
        assignments[week] = {"question": question, "participant_instructions": reading_links_markdown([
            {"label": item.get("label") or item["url"], "url": item["url"]}
            if isinstance(item, dict) else {"label": item, "url": item}
            for item in links
        ])}
        profiles.append({"key": week, "label": info.get("title") or week,
                         "knowledgebase": week, "prompt": prompt,
                         "conversation_starters": [], "connected_files": [f.name for f in files]})
        uploads.extend({"knowledgebase": week, "path": str(Path(week) / f.name)} for f in files)
    workspace = {"asklit_workspace": {
        "schema_version": 1,
        "app_config": {
            "app": {"title": title, "welcome_message": "",
                    "student_instructions": "Follow the course reflection instructions. Download the full discussion PDF and upload it to your course site."},
            "prompt_profiles": profiles,
            "hosted_presentation": {"transcript_download_enabled": True, "voice_enabled": False, "uploads_enabled": False, "topic_details": assignments,
                "participant_feedback_rubric": REFLECTION_RUBRIC, "model_preset": model_preset,
                "student_instructions": "Follow the course reflection instructions. Download the full discussion PDF and upload it to your course site.",
                "default_profile": weeks[0], "multiple_prompts": len(weeks) > 1, "visible_profiles": weeks},
            "hosted_tools_enabled": False, "hosted_rules_enabled": False,
        },
        "evaluation_scenarios": [], "evaluation_rubrics": [],
        "source_files_to_reupload": sorted({Path(u["path"]).name for u in uploads}),
    }}
    return workspace, uploads


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--readings", required=True, type=Path)
    p.add_argument("--week", action="append", required=True, help="Repeat in syllabus order.")
    p.add_argument("--title", default="Weekly reading reflections")
    p.add_argument("--model-preset", required=True, help="Exact approved hosted model preset.")
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    workspace, files = convert(args.readings, args.week, args.title, args.model_preset)
    args.output.write_text(yaml.safe_dump(workspace, sort_keys=False, allow_unicode=True), encoding="utf-8")
    args.output.with_suffix(".uploads.json").write_text(json.dumps(files, indent=2), encoding="utf-8")
    print(f"Prepared {len(args.week)} weekly profiles and {len(files)} source upload entries.")


if __name__ == "__main__":
    main()
