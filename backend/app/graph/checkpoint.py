import sqlite3
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver


def create_workflow_checkpointer(path: Path) -> tuple[SqliteSaver, sqlite3.Connection]:
    """Create the durable SQLite saver used by the application workflow."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, check_same_thread=False)
    return SqliteSaver(connection), connection
