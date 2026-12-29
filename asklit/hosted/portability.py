"""Adapt hosted data to the established workspace and standalone bundle formats."""

import shutil
import tempfile
from pathlib import Path

from .runtime import validate_config
from .schemas import BotConfig
from .storage import object_store
from .evaluation import scaffold_scenarios, scenario_from_scaffold


def scaffold_config(config, settings, docs):
    # Imported lazily so merely starting the hosted API does not load Streamlit/Chroma.
    from asklit.scaffold.config import default_scaffold_config

    value = default_scaffold_config()
    value["app"].update(title=config["title"], welcome_message=config["welcome"], student_instructions=config.get("student_instructions", ""))
    value["branding"]["footer_text"] = config["footer"]
    preset = settings.models[config["model_preset"]]
    value["model"] = {
        "provider": preset.get("provider", "openai"),
        "name": preset["model"],
        "base_url": preset.get("base_url", ""),
        "use_local_embeddings": True,
        "local_embedding_model": docs[0].embedding_model
        if docs
        else settings.embedding_model,
    }
    value["retrieval"] = {"top_k": config["top_k"], "show_citations": config.get("show_citations", True)}
    value["prompt_profiles"] = [dict(p) for p in config["profiles"]]
    occupied = {d.knowledgebase for d in docs} | {
        p["knowledgebase"] for p in value["prompt_profiles"]
    }
    for p in value["prompt_profiles"]:
        if not p.pop("files_enabled", True):
            # Standalone workspaces interpret an empty file list as all files.
            # Use an empty knowledge base to preserve a disconnected prompt.
            suffix = 0
            name = "disconnected"
            while name in occupied:
                suffix += 1
                name = f"disconnected-{suffix}"
            occupied.add(name)
            p["knowledgebase"] = name
            p["connected_files"] = []
        if not p["connected_files"]:
            p["connected_files"] = [
                d.filename for d in docs if d.knowledgebase == p["knowledgebase"]
            ]
    return value


def workspace_yaml(config, settings, docs):
    from asklit.scaffold.workspace import export_workspace_yaml

    source = scaffold_config(config, settings, docs)
    source["hosted_source_details"] = config.get("source_details", [])
    source["hosted_evaluation"] = config.get("evaluation", {})
    if config.get("rules"):
        source["hosted_decision_rules"] = config["rules"]
    if config.get("built_in_checks"):
        source["hosted_built_in_checks"] = config["built_in_checks"]
    for key in ("tools_enabled", "rules_enabled"):
        if config.get(key) is not None:
            source["hosted_" + key] = config[key]
    source["hosted_presentation"] = {
        "show_citations": config.get("show_citations", True),
        "student_instructions": config.get("student_instructions", ""),
        "transcript_download_enabled": config.get("transcript_download_enabled", False),
        "voice_enabled": config.get("voice_enabled", True),
        "uploads_enabled": config.get("uploads_enabled", False),
        "upload_prompt": config.get("upload_prompt", ""),
        "topic_details": config.get("topic_details", {}),
        "participant_feedback_rubric": config.get("participant_feedback_rubric", ""),
        "model_preset": config.get("model_preset"),
        "default_profile": config.get("default_profile", ""),
        "multiple_prompts": config.get(
            "multiple_prompts", len(config.get("profiles") or []) > 1
        ),
        "visible_profiles": config.get("visible_profiles", []),
    }
    return export_workspace_yaml(
        source,
        scaffold_scenarios(config["scenarios"]),
        config["rubrics"],
    )


def read_workspace(value, settings):
    from asklit.scaffold.workspace import import_workspace_yaml

    imported = import_workspace_yaml(value)
    source = imported["app_config"]
    presentation = source.get("hosted_presentation") or {}
    if not isinstance(presentation, dict):
        raise ValueError("Presentation settings must be a mapping.")
    default_multiple = len(source["prompt_profiles"]) > 1
    config = BotConfig(
        tools_enabled=source.get("hosted_tools_enabled"),
        rules_enabled=source.get("hosted_rules_enabled"),
        rules=source.get("hosted_decision_rules", []),
        built_in_checks=source.get("hosted_built_in_checks", []),
        source_details=source.get("hosted_source_details", []),
        show_citations=presentation.get("show_citations", True),
        student_instructions=presentation.get("student_instructions", ""),
        transcript_download_enabled=presentation.get("transcript_download_enabled", False),
        voice_enabled=presentation.get("voice_enabled", not presentation.get("transcript_download_enabled", False)),
        uploads_enabled=presentation.get("uploads_enabled", False),
        upload_prompt=presentation.get("upload_prompt", ""),
        topic_details=presentation.get("topic_details", {}),
        participant_feedback_rubric=presentation.get("participant_feedback_rubric", ""),
        title=source.get("app", {}).get("title", "Imported AskLit"),
        welcome=source.get("app", {}).get("welcome_message", "How can I help you?"),
        model_preset=(presentation.get("model_preset") if presentation.get("transcript_download_enabled") and presentation.get("model_preset") else settings.default_model_preset),
        profiles=source["prompt_profiles"],
        default_profile=presentation.get("default_profile", ""),
        multiple_prompts=bool(presentation.get("multiple_prompts", default_multiple)),
        visible_profiles=list(presentation.get("visible_profiles", [])),
        scenarios=[scenario_from_scaffold(s) for s in imported["evaluation_scenarios"]],
        rubrics=imported["evaluation_rubrics"],
        evaluation=source.get("hosted_evaluation", {}),
        footer=source.get("branding", {}).get("footer_text", "Made with AskLit"),
        top_k=source.get("retrieval", {}).get("top_k", 5),
    )
    return validate_config(config, settings), imported["source_files_to_reupload"]


def build_export(config, docs, settings, destination):
    """Write a fresh app database/index; never export hosted users or chat logs."""
    import chromadb
    from asklit.db import init_db, get_connection
    from asklit.scaffold.bundle import create_bundle, zip_directory

    bundle = None
    with tempfile.TemporaryDirectory() as directory:
        data = Path(directory) / "data"
        data.mkdir()
        (data / "uploads").mkdir()
        database = str(data / "app.sqlite3")
        init_db(database)
        client = chromadb.PersistentClient(path=str(data / "chroma"))
        from asklit.embeddings import LiteLLMEmbeddingFunction

        collection = client.get_or_create_collection(
            "asklit_docs", embedding_function=LiteLLMEmbeddingFunction()
        )
        connection = get_connection(database)
        try:
            for doc in docs:
                filename = f"{doc.id}{Path(doc.filename).suffix.lower()}"
                with object_store(settings).materialize(doc.storage_key) as source:
                    shutil.copy2(source, data / "uploads" / filename)
                connection.execute(
                    "INSERT INTO documents (id, knowledgebase, filename, file_path, file_type, file_size, content_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        doc.id,
                        doc.knowledgebase,
                        doc.filename,
                        f"data/uploads/{filename}",
                        Path(doc.filename).suffix,
                        doc.size,
                        doc.content_hash,
                        "indexed",
                    ),
                )
                connection.executemany(
                    "INSERT INTO document_chunks (document_id, chunk_index, page_number, content) VALUES (?, ?, ?, ?)",
                    [
                        (doc.id, c["chunk_index"], c["page_number"], c["content"])
                        for c in doc.chunks
                    ],
                )
                collection.add(
                    ids=[f"{doc.id}_{c['chunk_index']}" for c in doc.chunks],
                    embeddings=doc.embeddings,
                    documents=[c["content"] for c in doc.chunks],
                    metadatas=[
                        {
                            "document_id": doc.id,
                            "knowledgebase": doc.knowledgebase,
                            "page_number": c["page_number"],
                            "chunk_index": c["chunk_index"],
                        }
                        for c in doc.chunks
                    ],
                )
            connection.commit()
        finally:
            connection.close()
        try:
            bundle = create_bundle(scaffold_config(config, settings, docs), str(data))
            zip_directory(bundle, str(destination))
        finally:
            if bundle:
                shutil.rmtree(bundle)
