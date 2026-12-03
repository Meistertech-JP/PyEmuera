"""Independent translation service for committed public display nodes.

CLI integration: run_translation_jsonl(profile, stdin=..., stdout=...).
Requests use {id, method, params}; replies use {id, ok, result/error}.
observe accepts session, epoch, nodes, deleted, visible and stable. submit
accepts target {session,epoch,node_id,node_revision} and source_text.
Events are translation.{queued,started,result,failed,cancelled}.
"""

PROTOCOL_VERSION = "pyemuera.translation.1"


def run_translation_jsonl(profile=None, *, stdin=None, stdout=None):
    """Serve JSONL using an optional profile path or profile object."""
    from .service import serve
    return serve(profile, stdin=stdin, stdout=stdout)
