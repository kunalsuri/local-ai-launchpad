"""Tests for utils/clients.py: what to type into other programs to use the running llama-server.

Formats checked against each program's own documentation (November 2026):
  - Continue: docs/customize/model-providers/more/llamacpp.mdx (provider llama.cpp, apiBase without /v1)
  - aider: aider/website/docs/llms/openai-compat.md (OPENAI_API_BASE, OPENAI_API_KEY, --model openai/<name>)
  - llama-server: "model" is required in router mode and ignored with a single model (tools/server/README.md)
  - OpenCode: the Config / ProviderConfig / PermissionConfig types of @opencode-ai/sdk 1.19.6 (npm, dist/v2/gen/
    types.gen.d.ts): provider.<id>.{npm, name, options.{baseURL, apiKey}, models}, model, share "disabled",
    autoupdate "notify", permission keys edit / bash / webfetch / websearch / external_directory / doom_loop with
    "ask" | "allow" | "deny". Not in those types, so not verified here: the file name opencode.json.
"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "utils"))
import clients  # noqa: E402


def by_id(rows):
    return {r["id"]: r for r in rows}


class TestSnippets(unittest.TestCase):
    def test_the_address_key_and_model_name_for_any_openai_compatible_program(self):
        r = by_id(clients.snippets(8080, ["Qwen3-4B-Q4_K_M"], "Linux", lambda n: ""))["openai"]
        self.assertIn("http://127.0.0.1:8080/v1", r["text"])
        self.assertIn("Qwen3-4B-Q4_K_M", r["text"])
        self.assertNotIn("not checked", r["text"], "llama-server has a key of its own now")
        self.assertIn("key of its own", r["text"])
        self.assertIn("guarded address", r["text"], "without the guard it says what to do about the key")

    def test_open_webui_with_the_docker_address_too(self):
        r = by_id(clients.snippets(9000, ["m"], "Linux", lambda n: ""))["open-webui"]
        self.assertIn("http://127.0.0.1:9000/v1", r["text"])
        self.assertIn("http://host.docker.internal:9000/v1", r["note"])
        self.assertIn("needs llama-server's own key", r["note"])

    def test_continue_config_as_its_docs_give_it(self):
        r = by_id(clients.snippets(8080, ["m-Q4"], "Linux", lambda n: ""))["continue"]
        self.assertEqual(r["kind"], "file")
        self.assertIn("provider: llama.cpp", r["text"])
        self.assertIn("apiBase: http://127.0.0.1:8080\n", r["text"])
        self.assertIn('model: "m-Q4"', r["text"])
        self.assertIn("schema: v1", r["text"])

    def test_continue_config_quotes_model_names(self):
        """A name is a file's name. Unquoted, ": " makes YAML refuse the whole file, " #" cuts the name off, and a line
        break adds lines of its own. A JSON string is a YAML string in double quotes."""
        names = ["a: b #1", 'say "hi"\\now', "x\n  - name: y"]
        lines = by_id(clients.snippets(8080, names, "Linux", lambda n: ""))["continue"]["text"].splitlines()
        for key in ("  - name: ", "    model: "):
            self.assertEqual([json.loads(line.removeprefix(key)) for line in lines if line.startswith(key)], names)

    def test_aider_command_only_when_aider_was_found(self):
        """Rule 3: a command is shown only when its program was found, and then in this OS's shell."""
        found = lambda n: "/usr/bin/aider" if n == "aider" else ""      # noqa: E731
        r = by_id(clients.snippets(8080, ["m"], "Linux", found))["aider"]
        self.assertEqual(r["kind"], "cmd")
        self.assertEqual(r["text"], "OPENAI_API_BASE=http://127.0.0.1:8080/v1 OPENAI_API_KEY=sk-local aider --model openai/m")
        r = by_id(clients.snippets(8080, ["m"], "Windows", lambda n: "C:\\aider.exe" if n == "aider" else ""))["aider"]
        self.assertEqual(r["text"], '$env:OPENAI_API_BASE="http://127.0.0.1:8080/v1"; $env:OPENAI_API_KEY="sk-local"; '
                                    'aider --model openai/m')
        r = by_id(clients.snippets(8080, ["m"], "Linux", lambda n: ""))["aider"]
        self.assertEqual(r["kind"], "missing")
        self.assertIn("aider was not found", r["text"])
        self.assertNotIn("--model", r["text"])

    def test_a_model_name_with_shell_characters_cannot_add_a_command(self):
        """A model's name is a file name from models/, and the aider command is pasted into a shell: `;`, `$()`,
        spaces and quotes in it must be data, not syntax. Plain names stay unquoted (the test above)."""
        found = lambda n: "/usr/bin/aider" if n == "aider" else ""      # noqa: E731
        posix = by_id(clients.snippets(8080, ["x;touch pwned $(id) it's"], "Linux", found))["aider"]["text"]
        self.assertTrue(posix.endswith("aider --model 'openai/x;touch pwned $(id) it'\\''s'"), posix)
        ps = by_id(clients.snippets(8080, ["x;calc $(id) it's"], "Windows", found))["aider"]["text"]
        self.assertTrue(ps.endswith("aider --model 'openai/x;calc $(id) it''s'"), ps)
        # PowerShell also closes a '...' string at a typographic single quote, so each one is doubled as well.
        curly = by_id(clients.snippets(8080, ["a’;calc‘b‚‛"], "Windows", found))["aider"]["text"]
        self.assertTrue(curly.endswith("aider --model 'openai/a’’;calc‘‘b‚‚‛‛'"), curly)

    def test_router_mode_names_every_model_and_says_the_name_matters(self):
        rows = by_id(clients.snippets(8080, ["alpha", "beta"], "Linux", lambda n: ""))
        self.assertIn("alpha", rows["openai"]["text"])
        self.assertIn("beta", rows["openai"]["text"])
        self.assertIn("names the model", rows["openai"]["note"])
        single = by_id(clients.snippets(8080, ["alpha"], "Linux", lambda n: ""))
        self.assertIn("any name", single["openai"]["note"])


class TestOpenCode(unittest.TestCase):
    """OpenCode is the agent: it reads files, runs commands and edits code on what the model says. Its config goes
    through the guard's address when the guard runs, and asks before anything that acts."""

    def config(self, guarded=8081, models=("Qwen3-Coder-30B",)):
        r = by_id(clients.snippets(8080, list(models), "Linux", lambda n: "", guarded=guarded))["opencode"]
        self.assertEqual(r["kind"], "file")
        return r, json.loads(r["text"])

    def test_it_is_valid_json_that_talks_to_the_guarded_address(self):
        r, cfg = self.config()
        p = cfg["provider"]["launchpad"]
        self.assertEqual(p["npm"], "@ai-sdk/openai-compatible")
        self.assertEqual(p["options"]["baseURL"], "http://127.0.0.1:8081/v1")
        self.assertEqual(list(p["models"]), ["Qwen3-Coder-30B"])
        self.assertEqual(cfg["model"], "launchpad/Qwen3-Coder-30B")
        self.assertIn("Guard page", r["note"])

    def test_anything_that_acts_needs_a_yes_and_nothing_leaves_the_project(self):
        _, cfg = self.config()
        perm = cfg["permission"]
        for key in ("edit", "bash", "webfetch", "doom_loop"):
            self.assertEqual(perm[key], "ask", key)
        self.assertEqual(perm["external_directory"], "deny")
        self.assertEqual(perm["websearch"], "deny")
        self.assertEqual(cfg["share"], "disabled")
        self.assertEqual(cfg["autoupdate"], "notify")

    def test_without_the_guard_it_says_the_address_is_not_watched(self):
        r, cfg = self.config(guarded=0)
        self.assertEqual(cfg["provider"]["launchpad"]["options"]["baseURL"], "http://127.0.0.1:8080/v1")
        self.assertIn("not watched", r["note"])

    def test_model_names_with_quotes_stay_valid_json(self):
        _, cfg = self.config(models=['odd"name\\x', "b"])
        self.assertEqual(list(cfg["provider"]["launchpad"]["models"]), ['odd"name\\x', "b"])

    def test_model_names_with_control_characters_stay_valid_json(self):
        """A file name on Unix may hold a newline or a tab."""
        names = ["two\nlines", "tab\there", "bell\x07\x1f"]
        _, cfg = self.config(models=names)
        self.assertEqual(list(cfg["provider"]["launchpad"]["models"]), names)

    def test_the_guarded_address_is_offered_to_any_openai_program_too(self):
        r = by_id(clients.snippets(8080, ["m"], "Linux", lambda n: "", guarded=8081))["openai"]
        self.assertIn("http://127.0.0.1:8081/v1", r["text"])
        self.assertIn("checked by the guard", r["text"])

    def test_with_the_guard_running_every_program_gets_the_guarded_address_and_the_placeholder_key(self):
        """llama-server's own port needs a key made for each run, which nobody is shown: the guarded address (where
        the guard adds it) is the one that works, with any key, e.g. sk-local."""
        rows = by_id(clients.snippets(8080, ["m"], "Linux", lambda n: "/usr/bin/aider" if n == "aider" else "",
                                      guarded=8081))
        openai = rows["openai"]["text"]
        self.assertTrue(openai.startswith("Address (base URL): http://127.0.0.1:8081/v1"), openai)
        self.assertIn("sk-local", openai)
        self.assertIn("http://127.0.0.1:8080", openai, "the direct address is named, as the one that needs the key")
        self.assertIn("needs", openai)
        self.assertNotIn("not checked", openai)
        self.assertIn("http://127.0.0.1:8081/v1", rows["open-webui"]["text"])
        self.assertIn("apiBase: http://127.0.0.1:8081\n", rows["continue"]["text"])
        self.assertIn("OPENAI_API_BASE=http://127.0.0.1:8081/v1", rows["aider"]["text"])
        for row in ("open-webui", "continue", "aider"):
            self.assertNotIn("127.0.0.1:8080/v1", rows[row]["text"], row)

    def test_open_webui_in_docker_is_told_it_cannot_use_the_guarded_address(self):
        """The guard answers only requests addressed to 127.0.0.1 or localhost, so host.docker.internal is refused."""
        r = by_id(clients.snippets(8080, ["m"], "Linux", lambda n: "", guarded=8081))["open-webui"]
        self.assertNotIn("host.docker.internal:8081", r["text"])
        self.assertIn("cannot reach the guarded address", r["note"])


class TestAnythingLLM(unittest.TestCase):
    """AnythingLLM (desktop app): the "Generic OpenAI" LLM provider. Field labels from its source,
    frontend/src/components/LLMSelection/GenericOpenAiOptions/index.jsx ("Base URL", "API Key", "Selected Model",
    "Model context window", "Max Tokens"); the base URL includes /v1 (docs.anythingllm.com, setup/llm-configuration/
    cloud/openai-generic); its built-in embedder downloads a model on the first embed and it collects anonymous
    telemetry that can be turned off (docs.anythingllm.com embedder-configuration/local/built-in and
    features/privacy-and-data-handling). Read 2026-12-12 on the master branch."""

    def test_its_provider_and_fields_point_at_the_guarded_address(self):
        r = by_id(clients.snippets(8080, ["Qwen3-4B"], "Windows", lambda n: "", guarded=8081))["anythingllm"]
        self.assertEqual(r["kind"], "values")
        for words in ("Generic OpenAI", "Base URL: http://127.0.0.1:8081/v1", "API Key: sk-local", "Selected Model: Qwen3-4B",
                      "Model context window", "Max Tokens"):
            self.assertIn(words, r["text"])
        self.assertNotIn("127.0.0.1:8080/v1", r["text"], "never llama-server's own address, which needs its key")

    def test_it_says_what_anythingllm_itself_may_contact(self):
        """The guard sees what AnythingLLM sends to the model, not what AnythingLLM does on its own: the note says so."""
        note = by_id(clients.snippets(8080, ["m"], "Linux", lambda n: "", guarded=8081))["anythingllm"]["note"]
        for words in ("embed", "download", "telemetry", "Guard page"):
            self.assertIn(words, note)

    def test_without_the_guard_it_says_the_address_is_not_watched(self):
        r = by_id(clients.snippets(8080, ["m"], "Linux", lambda n: ""))["anythingllm"]
        self.assertIn("not watched", r["note"])


if __name__ == "__main__":
    unittest.main()
