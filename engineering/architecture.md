# How Launchpad fits together

Start with the [file map](layout.md) for individual modules and [decisions](decisions.md) for owner policy.

- Launchers prepare Python and open the setup page. The UI in `launchpad/ui/` calls the local API in `launchpad/utils/ui_server.py`. A fresh challenge identifies a running setup instance. A port or saved process ID alone cannot establish ownership.
- Discovery recommends files. The library indexes approved locations. A live transfer identifies an active download. Cache sizes use verified dimensions for three pinned hashes and estimates elsewhere.
- `chat_server.py` manages llama-server. Linux protects its direct child on launcher exit. Verify native Windows and macOS behaviour separately.
- The Guard checks model access and traffic. See the [security guide](../docs/guides/security.md) for limits on shared machines.
- OCR and speech run separately. The speech page allows the fixed capture module. Stopping a participating engine ends the recording. Detach it before waiting for cleanup.
- Optional apps have separate environments. Audit alerts require review even when CI passes. Test dependency changes separately.
