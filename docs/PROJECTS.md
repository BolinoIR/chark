# Projects

Hark Projects are conversation records with `kind="project"`. They use the
same message/history operations and IDs as the persistent main conversation;
the SDK does not implement a separate Project transport.

## Supported operations

```python
from hark import HarkClient

with HarkClient() as client:
    projects = client.chat.list_projects(include_archived=False)
    if not projects:
        print("No active Projects")
    else:
        project = projects[0]
        if project.id is None:
            raise RuntimeError("Hark returned a Project without an ID")

        history = client.chat.get_history(project.id)
        for message in history.messages:
            print(message.role, message.content)

        client.send_message("Summarize this Project", conversation_id=project.id)
        client.chat.mark_conversation_viewed(project.id)
        client.chat.archive_conversation(project.id)
        # Later, to restore it:
        client.chat.unarchive_conversation(project.id)
```

Available conversation-scoped actions include:

* list Projects with `chat.list_projects()`; archived Projects are included by
  default for compatibility, or pass `include_archived=False`;
* fetch Project metadata with `chat.get_conversation(id)` (the SDK falls back
  to the conversation collection when the detail route returns 405), fetch
  history / iterate messages, and send messages using the Project ID;
* archive or unarchive, mark viewed or unread;
* monitor Project updates with `RealtimeMonitor(conversation_ids=[id])` or
  `poll_events(..., conversation_id=id)`;
* use message-scoped SDK operations (feedback/PDF) with message IDs from that
  Project's history.

Both sync and async chat services support the same operations. A `Project` is
currently returned as a `Conversation` model; known fields are typed and the
full response remains available on `.raw`.

## Lifecycle boundaries

The web client currently creates Projects through Hark in chat (an assistant
tool action); no direct create endpoint or deterministic create payload has
been verified. Send a natural-language request through `client.send_message()`
and refresh `chat.list_projects()` to see whether Hark created the Project. The
SDK intentionally does not label this assistant-driven request as a guaranteed
`create_project()` operation.

No verified rename or hard-delete action is exposed by the inspected web
client/API. Archiving is supported, but is not equivalent to deletion. The
bundle-referenced `GET /api/conversations/{id}` detail route returned HTTP 405
for a live Project ID; use the collection response from
`GET /api/conversations` for Project metadata. These limits are captured in
[`endpoints.md`](endpoints.md).
