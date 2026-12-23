"""Adds DeepSeek to LM Studio Bionic. Other models stay as they are; a backup is made first."""
import json, os, shutil, time
from pathlib import Path

NAME = "DeepSeek V4.1 Flash (Colab)"
FILE = Path.home() / ".lmstudio/apps/bionic/external-api-models.json"


def link(port, file=FILE):
    """Returns 'linked', 'missing' (no Bionic), 'consent' (external models are off) or 'error'."""
    if not file.exists():
        return "missing"
    try:
        data = json.loads(file.read_text(encoding="utf-8-sig"))
        if data.get("CONSENT") is not True:  # that choice is the user's
            return "consent"
        if NAME in data.setdefault("models", {}):
            return "linked"
        shutil.copy2(file, file.with_name(f"{file.name}.backup-{time.strftime('%Y%m%d-%H%M%S')}"))
        data["models"][NAME] = {
            "enabled": True,
            "comments": "Runs on Google Colab; only works while the starter is running",
            "apiStyle": "chatCompletions",
            "baseUrl": f"http://127.0.0.1:{port}/v1",
            "apiKey": None,
            "model": "DeepSeek-V4.1-Flash-1214",
            "maxContextLength": 131072,
            "maxOutputTokens": 32768,
            "vision": True,
            "reasoningLevels": ["low", "medium", "high"],
        }
        new = file.with_name(file.name + ".tmp")
        new.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(new, file)
        return "linked"
    except (OSError, ValueError, AttributeError, TypeError):
        return "error"
