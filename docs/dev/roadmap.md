# Future ideas

These are proposals. The owner chooses the next feature. Check [what ships](features.md) first.
Use the [template](specs/README.md) only for the chosen scope.

## Next candidates

- Compare models on repeatable tasks with recorded speed, memory and quality results.
- Use measured hardware performance to tune settings and explain model recommendations.
- Chat with local documents and cite the source passages. Test with disconnected drives.

## Later

- Manage storage across drives with a preview before any removal.
- Give local assistants explicit permissions and make Guard decisions visible.
- Route local API requests across models and show app compatibility in one place.

## Speech

The owner moved these here from the backlog on 2026-12-24. The Speech lab works without them.

- Voxtral Realtime through llama-server's `/v1/realtime` WebSocket, as a third engine. It needs a WebSocket client from
  the standard library, which needs `base64` in one `launchpad/utils/` module. The source audit bans that today.
- WebSockets through the guarded address, needed for the idea above: the Guard's proxy drops the `Upgrade` header.
- Speech on macOS. whisper.cpp publishes no macOS server program, and Homebrew builds it without `whisper-server`.
- "Send to chat" on the Speech page. No page can hand text to the chat yet.

## Exploration

- Combine text, images and speech in a multimodal workspace.
- Save playground experiments and turn repeated tasks into local workflows.
