"""What a "sensitive conversation" actually guarantees (09-Nov-2026 audit).

Tarek: "Audit what 'sensitive session' means across application databases, native CLI histories and logs, attachments and
deliverables, temporary files, audio, backups. Explain the actual guarantees accurately. Distinguish 'not retained' from
'processed locally'. Do not promise privacy or deletion that the application cannot enforce."

Each row was checked against the code on 09-Nov (file references in `basis`). Levels:
  not retained        nothing is written to disk by Agent Studio
  processed locally   it stays on this computer, but it IS written to disk
  kept by the agent   the agent's own CLI keeps it under its own retention rules (Agent Studio cannot delete it)
  sent out            it leaves this computer (to the agent provider) as part of normal agent use
"""

AREAS = [
    {"area": "Conversation messages and agent replies (Agent Studio databases)", "level": "not retained",
     "detail": "Bodies of a sensitive conversation stay in memory and are lost when the app closes. The database keeps "
               "only metadata: the title 'Sensitive session', event types, times, agents, task statuses and file names.",
     "basis": "store.py: retention 'ephemeral' -> Store.mem; meta.sqlite rows have no bodies"},
    {"area": "Review records", "level": "not retained",
     "detail": "An agent's criterion and evidence texts are replaced by '(not retained)'; automated file checks keep their "
               "short technical result (for example 'opens as a Word document').",
     "basis": "reviews.py add(): ephemeral sessions"},
    {"area": "Claude and Codex own histories", "level": "not retained",
     "detail": "Calls run with no native history (claude --no-session-persistence, codex --ephemeral), unless you gave "
               "written authorization for native history in that conversation.",
     "basis": "orchestrator.native_plan no_native -> ask_peer --no-native-history"},
    {"area": "agy own history", "level": "kept by the agent",
     "detail": "agy has no mode without history. Under your standing authorization (02-Nov) agy takes part and keeps its "
               "own copy in its conversations folder; Agent Studio cannot delete it.",
     "basis": "config.native_auth AGY_HISTORY_STANDING_AUTH; ask_peer refuses agy with --no-native-history"},
    {"area": "Attachments you upload or paste", "level": "processed locally",
     "detail": "Uploaded files are written to the uploads folder and stay there after the conversation ends. Use "
               "'delete this conversation's files' to remove them.",
     "basis": "server.py /api/uploads writes DATA/uploads"},
    {"area": "Files the agents produce (deliverables)", "level": "processed locally",
     "detail": "Agent files are copied to the deliverables folder and kept. They are excluded from ordinary backups.",
     "basis": "orchestrator.save_deliverable; backup.py excludes sensitive sessions' files"},
    {"area": "Agents' working folders", "level": "processed locally",
     "detail": "Each agent works in a folder under native/<conversation>/; whatever it writes there stays until deleted.",
     "basis": "orchestrator.native_plan folder"},
    {"area": "Temporary call files (brief and live events)", "level": "processed locally",
     "detail": "Written to the tmp folder for each call and deleted when the call ends; a crash can leave them behind "
               "until the next cleanup.",
     "basis": "adapters.py Handle cleanup (os.remove)"},
    {"area": "ask_peer logs", "level": "processed locally",
     "detail": "ask_peer logs call metadata (task id, agent, status, timing); full content logging is off.",
     "basis": "adapters.py calls ask_peer without --log-full"},
    {"area": "Your voice", "level": "processed locally",
     "detail": "Recordings go to the local speech worker on this computer and are not saved by Agent Studio. Replies of a "
               "sensitive conversation are never sent to Gemini for speech; they are spoken by the local voice.",
     "basis": "voice.listen -> 127.0.0.1:25610; server voice_speak refuses Gemini for sensitive"},
    {"area": "Backups", "level": "not retained",
     "detail": "Ordinary backups leave out every row and file of sensitive conversations.",
     "basis": "backup.py create_backup"},
    {"area": "Sending to the agents", "level": "sent out",
     "detail": "What you write and attach is sent to the agent you address (Anthropic, OpenAI, Google) like any agent use. "
               "'Sensitive' does not keep it on this computer; it limits what Agent Studio and the agents' histories keep.",
     "basis": "every call goes to the provider's CLI"},
]


def guarantees():
    return {"areas": AREAS,
            "summary": "A sensitive conversation is not kept in Agent Studio's databases, backups or Claude's and Codex's "
                       "histories. It is still sent to the agents, agy keeps its own copy, and attachments and agent files "
                       "stay on disk until you delete them."}
