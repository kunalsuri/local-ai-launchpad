# Test and review record

## PR 36 · CI fixture follow-up

Windows Chromium stalled during the 8.4 GB stand-in download on e16d581 and main. CPython 3.14 FileIO.truncate uses _chsize_s on Windows. The CRT fills extensions with zeros even after marking the file sparse. Seek across the hole and write one byte instead. Keep NTFS sparse marking, catalog ranking, all large sizes and timing gates. The 8 GiB regression failed on the original extension and passed after the change. Review caught a mock descriptor in 0958cd0 and approved the revised 26fd9ed using a real file. Four sparse checks passed. Linux Chromium and page checks passed 18 with the changed helper. Merge f66084c passed 175 sparse, chat API and model setup checks. Counts overlap. See [PR checks](https://github.com/kunalsuri/local-ai-launchpad/pull/36/checks) for native results.

## Linux acceptance · 20 December 2026

Final records passed 112 focused documentation and ledger checks.
**PASS at [bcc8f1e](https://github.com/kunalsuri/local-ai-launchpad/commit/bcc8f1eef77a2f6575b1fb47dce03a942d26543b0dbf9d828811869088f1aff7)**. Clean tree 8411b5c0b9bb. Managed Python 3.14.10. One run of `.venv/bin/python launchpad/tests/run.py --quiet --jobs auto` returned 0. All 14 groups passed, 2,354 test runs, zero reported failures or errors. No retries. Passing group output hides skip totals. A separate TestBootstrapBat, TestBootstrapSh and TestRealProcess selection confirmed three cmd.exe skips and ten passes. Do not add overlapping selections. Later commits update review records only. No candidate CI without a pull request.

## Linux integration · 3965c6a
- Chromium required with LP_REQUIRE_BROWSER=1. TestBrowser, TestPageScript and TestSharedUiIsInSync passed 22 checks in 75.5 seconds with no skips. Started on 3262664. The later close-error fix leaves this UI unchanged.

- L01 first merge 105ab86 passed 321 checks. See [process evidence](sessions/S01.md). Injected close errors initially interrupted readiness and Stop. Follow-up 27aec2f passed 41 checks. L06 independently approved after 18 checks. Combined lifecycle, source audit and ledger selection passed 88.
- L08 reproduced the heading “Open WebUI 9.8.7 Installed” using only a recipe pin. Commit 9fe4688 labels the version to install separately. The author passed 16 page and sync checks and nine API checks. Independent L06 review passed five checks. Merge 3262664 keeps the API and package pins.
- Repeated the real CPU probe and both SIGKILL cases on 3965c6a. Both terminated servers exited with signal 9. A 512-token context gave a conservative 428 MiB estimate including the approved 400 MiB allowance. Resident memory after generation was 59,628 and 59,664 KiB. This small model does not measure peak allocation or justify tuning the shared allowance.

## Linux opening evidence · 16b5c0d

Managed CPython 3.14.10 in .python, .venv and hashed requirements. Counts overlap. Use launchpad/tests/run.py with separate -k filters.

- TestSetupPageAddress, TestLauncherArguments, TestLauncherExitStatus, TestLaunchpadLauncher and test_llama_install passed 134 checks. test_source_audit, concurrent_launch_reopens and wrong_instance_proof passed 43.
- test_local_models, test_router, test_gguf, test_recommend and test_library passed 119 checks. Real CPU probe used the official stable v1.2.0 pointer to b13368, verified Ubuntu x64 archive digest and all three ggml-org/models tinyllamas/split stories15M Q8_0 LFS hashes. Router accepted the group. ChatServer rejected a missing file, then served two cycles on one port. Each rejected a wrong key with 401 and answered two concurrent authenticated completion requests. These small weights cannot validate large-model estimates.
- L03 ran 74 checks per round three times with three workers and unchanged limits. All 222 passed. The Guard group took 17, 12 and 12 seconds. Speech and transfer fixtures covered interruption, stream reuse, range recovery, hashes and cancellation. A separate Linux trace confirmed close before unlink of the cancelled partial file.
- [Main CI](https://github.com/kunalsuri/local-ai-launchpad/actions/runs/50655300260) at 07ccb45 passed Ubuntu Python, Linux and Linux ARM personas, Chromium on Ubuntu, coverage, audit and all Mac jobs. Windows Python exceeded 30 minutes. Windows Chromium hit 15 second selector waits during phone and desktop download navigation and history. Job logs came from the GitHub CLI run archive. Branch pushes cannot start this suite.

## Earlier evidence

## Linux opening checks · 07ccb45

24 passed in 15.706 seconds using project-managed Python 3.14.10. Used launchpad/tests/run.py --quiet with repeated -k for TestLaunchpadLauncher, TestLauncherExitStatus, TestLauncherArguments, TestApiKeyFile, test_launcher_exit_releases_only_our_port, test_a_two_megabyte_line_is_scanned, test_a_short_file_keeps_its_part and test_inherited_pipe_limits. The Guard test took 9.5 seconds overall. The forced-exit test covers a ready stand-in. No startup kill or GPU claim.

[Back to status](STATUS.md) · 20 December 2026 UTC · Linux, CPython 3.14.10

Run the selectors below from the applicable checkout after `.venv/bin/python launchpad/tests/run.py`. Browser tests used Playwright 1.66 and headless Chromium 160. The separate worktrees shared the installed browser packages through NODE_PATH. Loopback tests ran with sandbox permission where needed.

## S00

The original baseline run and documentation correction are in [the review](../../REVIEW.md). Earlier main CI results predate these changes. The coordinator reviews each branch before integration and checks the combined diff and documentation links.

## S01

At aa51098, `--quiet -k test_concurrent_launch_reopens_only` failed because the second launch constructed another App. The worker also corrected lock-open error handling after review. The independent instance reviewer approved 2a4f8a2. The worker and S08 each passed 204 tests with the following command.

```sh
.venv/bin/python launchpad/tests/run.py --quiet -k test_ui_server.TestServe -k test_ui_server.TestRouteTable -k test_source_audit -k test_harness.TestEveryModuleHasTests -k test_docs -k test_state
```

For the CLI check, reserve a loopback port with another listener. In a temporary home with an isolated STATE_FILE, run `.venv/bin/python -u launchpad/utils/model_setup.py --ui --no-browser --port PORT` twice with that port. The baseline printed 56580 and 56581. On the integrated revision both printed 38966 for requested port 38965. After a normal stop the next start reused 38966. Four simultaneous starts with 35749 occupied all printed 35750. Three exited successfully and one remained running. The harness checked the setup URL separately from the Guard and tracing URLs and stopped only its own test processes.

At 0eb4869 two simulated setup starts used actual adjacent loopback ports. A forced parent exit left the fake server listening. A new controller returned 409 on restart. The exact test child was cleaned up. See [the reproduction](../../REVIEW.md#findings).

For c6b8016 the original regression selected by `-k test_forced_exit_releases_only` failed after five seconds. The final test is `test_launcher_exit_releases_only_our_port`. It forces exit on Linux and checks ordinary shutdown elsewhere. The worker repaired the local interpreter path after the launcher bootstrap detected a different checkout. The following selection passed 289 Linux tests.

```sh
UV_OFFLINE=1 .venv/bin/python launchpad/tests/run.py --quiet -k test_chat_server -k test_source_audit -k TestEveryModuleHasTests -k TestLaunchers -k TestProjectOwnPython -k TestLauncherExitStatus -k test_docs
```

S08 independently launched the stand-in from a temporary request thread, waited for the thread to exit and the server to report ready, then killed the disposable launcher. At 04751a2 the child survived a four-second wait and restart returned 409. At adb7cd1 the child exited within the wait and restart returned 202 and reached running. An unrelated loopback listener accepted a connection in both trials. The harness held a Linux process descriptor for cleanup. No GPU or real model was used.

## S02

At 56ef896 the browser reported script-processor. Requiring worklet failed before ff543f5. The worker then passed 175 Linux checks with `-k TestSpeechPage -k test_speech_page_scenarios -k TestGuards -k TestRouteTable -k test_source_audit -k test_docs`. Chromium used the worklet. Node covered both missing support and module loading failure. The browser used a simulated microphone.

At 3e633de, the two engine stop routes and setup shutdown left stale sessions. A separate test reproduced two calls to finish the same stream during concurrent stop and finish. At 93678b4 the worker ran `--quiet -k test_speech_lab -k TestSpeechApi -k TestWhisperApi -k TestTranscribeApi -k test_source_audit -k test_docs`. The run succeeded with a browser skip. S08 included the browser dependencies in its own run below.

The independent API check used the TestSpeechApi stand-ins and half a second of synthetic PCM. Start both engines and a joint recording. Send audio, stop one engine, then start a recording on the other engine and send audio with the previous ID. Repeat with the engines reversed. In a third run close the setup application during recording.

| Check | Before | After |
|---|---|---|
| Start on the remaining engine, both directions | 409 | 200 with a fresh session |
| Send audio using the old session | 200 | 404 |
| Session after closing the application | Still present | Cleared |

The new recordings each accepted audio and finished successfully. Unit tests also cover delayed startup, a stuck stream, simultaneous finish and stop, and preserving a recording when an unused engine stops.

At 6609eda the regression `-k test_speech_lab.TestStart` initially showed two successes. One of ten failed. After the change, `-k test_speech_lab -k TestSpeechApi -k test_source_audit` reported a successful 79-test run with one browser skip. Socket errors on the restricted run cleared on the permitted rerun. Review covered reservation release on error and retry.

## S03

For 763c740, the first two checks selected by `--quiet -k test_split_refusal` failed before the change. The added-folder case then exposed a stale saved row that still allowed a draft to start. After correction all three checks passed. The wider selection `--quiet -k test_library -k test_router -k test_local_models -k TestModelsApi -k TestCompareApi -k TestChatApi -k TestRouterApi -k test_a_chat_start_and_an_install_at_the_same_moment_do_not_both_run --jobs 4` passed 140 tests. The worker also passed six checks with `--quiet -k TestConflictMatrix -k test_split_refusal`. These selections overlap.

Before 2b14471, `-k test_unsupported_tensor_in_second_shard` listed an incompatible model. Afterward `--quiet -k test_router -k test_local_models -k test_a_file_llama_server_cannot_load_alone` passed 43 checks with loopback access. The reviewer checked the refusal reason and sidecar exclusions.

## S04

At ed77f13, `-k test_pinned_cache` went from failing to passing. The worker passed 370 tests with `--quiet --jobs 4 -k test_model_setup -k test_hf_discover -k test_docs -k TestApi -k test_source_audit`. A 32 KiB range read of each pinned model verified the dimensions used below. S00 recalculated the cache from the saved headers with gguf.read_header, gguf.shape and gguf.kv_cache_bytes. Unknown hashes still use the parameter estimate. No full model download or GPU measurement was required.

From the checkout at 0eb4869, run the following synthetic comparison.

```sh
PYTHONPATH=launchpad/utils .venv/bin/python -B -c 'import hf_discover as h,gguf as g;print([(p,c,h.kv_cache_mb(p,c),g.kv_cache_bytes(dict(n_head_kv=[8]*n,k_len=128,v_len=128),c)//2**20) for p,n in [(1.7,28),(4,36),(14,40)] for c in (4096,8192)])'
```

| Parameters | 4K estimate / synthetic MiB | 8K estimate / synthetic MiB |
|---|---|---|
| 1.7B | 214 / 448 | 428 / 896 |
| 4B | 342 / 576 | 685 / 1,152 |
| 14B | 683 / 640 | 1,366 / 1,280 |

These inputs are illustrative. No model was loaded.

## S05

At 1fc0f1c the failing download scenario was fixed. All three checks passed with `--quiet -k test_only_the_active_part_says_downloading -k test_split_and_duplicates -k TestPageScript.test_scenarios`. The wider selection passed 352 tests with `--quiet --jobs 4 -k test_library -k test_downloads -k test_state -k TestPageScript.test_scenarios -k test_source_audit -k TestSharedUiIsInSync -k test_docs -k TestInstall -k TestCancel`. UI sync and diff checks passed. Transfers were simulated.

Before 86c1a67 one test failed with `-k test_progress_reaches_the_state_file -k test_download_progress_bar_still_reaches_a_terminal`. All three passed after the change and in independent review. The wider run `-k test_ui_server.TestInstall -k test_ui_server.TestCancel -k test_source_audit --quiet` passed 57 checks. The first sandbox attempt could not open loopback sockets.

## S06

On 56ef896 the Linux runner passed all nine runs with `--quiet --repeat 3 -k test_a_two_megabyte_line_is_scanned -k test_ocr_engine.TestStartStop.test_start_twice_is_409 -k test_start_chatting_in_a_real_browser`. No thresholds changed. These checks do not exclude intermittent failures on other runners.

Before 789d193, `-k test_details_visibility_in_a_real_browser` flagged the hidden body button. Afterward `-k test_browser.TestBrowser` passed all six checks. One navigation logged a broken pipe. The reviewer checked that visible summary controls still trigger accessibility checks.

## S07

Before 638cf2d, `-k TestCiAuditsEveryWeek` found one combined step instead of two. Afterward `-k TestCiAuditsEveryWeek -k TestRepoCanBeCheckedOutByCi` passed eight tests. A second reviewer reran the three weekly checks.

The original command with both requirements files stopped at duplicate alembic pins. Run the following separately for each app.

```sh
for app in mlflow open-webui; do
  uvx pip-audit==2.10.1 --disable-pip --no-deps --progress-spinner off -r "launchpad/external-apps/$app/requirements.lock"
done
```

MLflow reported six rows across one package. Open WebUI reported 58 across 13 packages. Counting unique package, version and advisory triples gave three and 51 respectively. Findings can overlap across apps. These are scanner results. Applicability and remediation still need review.

## S08

At 93678b4 all 239 selected Linux tests passed in 70 seconds with no skips. Chromium used a simulated microphone and local engine stand-ins. The browser scenario accepts either supported recording path. This result does not establish AudioWorklet selection or real transcription quality.

```sh
NODE_PATH=/workspace/local-ai-launchpad/launchpad/node_modules .venv/bin/python launchpad/tests/run.py --quiet -k test_speech_lab -k TestSpeechApi -k TestWhisperApi -k TestTranscribeApi -k test_source_audit -k test_docs -k TestSpeechPage -k test_speech_page_scenarios -k TestRouteTable
```

At adb7cd1 all 13 groups passed, covering 414 targeted Linux test runs. The independent forced-exit check is recorded under S01.

```sh
NODE_PATH=/workspace/local-ai-launchpad/launchpad/node_modules .venv/bin/python launchpad/tests/run.py --quiet --jobs 4 -k test_chat_server -k test_source_audit -k test_library -k test_router -k test_local_models -k TestModelsApi -k TestCompareApi -k TestChatApi -k TestRouterApi -k TestConflictMatrix -k test_a_chat_start_and_an_install_at_the_same_moment_do_not_both_run -k test_docs -k TestEveryModuleHasTests
```

Combined targeted command on 7b1ba37 passed all 151 tests in 114 seconds on Linux, including Chromium.

```sh
NODE_PATH=/workspace/local-ai-launchpad/launchpad/node_modules .venv/bin/python launchpad/tests/run.py --quiet -k test_browser.TestBrowser -k test_speech_lab -k TestSpeechApi -k test_router -k test_local_models -k test_ui_server.TestInstall -k test_ui_server.TestCancel -k TestCiAuditsEveryWeek -k TestRepoCanBeCheckedOutByCi -k test_source_audit
```

S08 full Linux run at 11183df

```sh
.venv/bin/python launchpad/tests/run.py --quiet --jobs auto
```

The run reported 2,343 tests and four failures across three groups. Passing groups suppress skip counts. No second full run was made.

- The first recommendation had changed to a 14B model. S04 fixed the preset fixture in 941d84b and added a split placement check. `--quiet --jobs 4 -k TestChatApi -k test_source_audit` passed 92 tests. Replaying the saved class list for group six on S04 ran 258 with one skip and no failures. The individual preset test passed on 4fdfbc0.
- Two CLI progress checks expected the completed byte count at each part start. S05 included the count in 178ba2c. `--quiet --jobs 4 -k TestDownloadCliResolvesTheRequestedFile -k test_downloads -k test_library -k test_state -k test_source_audit` passed 170 tests.
- Guard took 1.91 s against a 1.51 s relative limit for Remove-Item. With other tests running, a retry on 4fdfbc0 failed on curl at 1.41 s against 1.29 s. No thresholds changed.

At d018e32 all 17 checks passed in 17.9 seconds without competing test jobs. This includes all four previous failures. Guard timing remains an open risk. Run `--quiet -k test_a_two_megabyte_line_is_scanned -k test_each_preset_says_how_much_memory -k TestDownloadCliResolvesTheRequestedFile`.

The merge preserved the product and tests from d018e32. Git ancestry and whitespace checks passed. No additional suite ran during the merge. Windows, macOS, hardware trials and CI on the merged revision still need verification.

## Final phase · Linux Python 3.14.10
Use launchpad/tests/run.py with -k for each selection below.
- F01 f0676f0 test_chat_server and test_guard_run passed 167. After review 2a0a147 TestApiKeyFile passed 11. The failed-start test now captures the file at creation. The interrupted worker's initial red run is unconfirmed.
- F03 2e241c1 both new cases failed before the change. test_chat_server passed 118 after it.
- F05 b648d9d TestFindWhisperServer passed 8 after reproducing selection of an extensionless file and a false positive in the status list. Simulated Windows only.
- F06 6e2561d TestDownloadCliResolvesTheRequestedFile passed 16 after reproducing a prefix keyword TypeError with an occupied destination.
- F04 pip-audit 2.10.1 with CI arguments reported no known vulnerabilities in the shared developer and engine pins. MLflow had 6 rows (3 distinct IDs for cryptography). Open WebUI had 58 rows across 13 packages. Counts include duplicates. No exploitability tests. No Actions results returned for 8a762d1. Branch pushes do not trigger this workflow.

F01 regression replay using the new tests on 8a762d1 failed as expected because the directory remained. F02 detected double overlap on seven rules. All 317 test_guard selections passed on a7c26f0. The large-line timing test took 10.4 seconds total. No limits changed. This does not establish a stable runtime across machines.

Combined 5fb0bfa selection of 333 reported one failure. TestAgentGuide detected my extra .venv314 directory. Moving the virtual environment to the standard .venv path resolved it. All 14 TestAgentGuide checks passed. No test exceptions added.

## Acceptance · 20 December 2026
- Linux Python 3.14.10 at 3f20aed. One launchpad/tests/run.py --quiet --jobs auto run reported 2,348 tests. **Failed** in groups 3, 4, 7, 11 and 13. Six distinct failing methods. Passing groups suppress skips.
- TestLaunchpadLauncher, TestLauncherArguments and TestLauncherExitStatus covered four failing methods. The first checkout used Python installed outside the project. Bootstrap tried to fetch Python again. Connections failed and another launcher timed out waiting for the setup lock. A separate checkout used UV_PYTHON_INSTALL_DIR=$PWD/.python, uv python install --no-bin 3.14, a managed .venv and hashed requirements. All eight launcher checks passed there.
- TestDevLedger rejected two internal identifiers in the review records. TestParallelRunner repeated that failure. Removed the identifiers at 97cce19.
- At 3f20aed LP_REQUIRE_BROWSER=1 with -k test_browser passed 14 checks on Linux using Playwright 1.66.0 and Chromium. Browser flows use fixtures. No microphone or real model verification.
- F08 6215027 after the full run. Both simulated inherited pipe checks expected two seconds and observed ten before the fix. OCR passed 30 tests and transcription passed 26. Mock joins verify the wait argument, not native pipe timing.
- At 97cce19 all 178 focused checks passed with --quiet --jobs 3 and repeated -k for TestDevLedger, TestParallelRunner, TestLauncherArguments, TestLauncherExitStatus, TestLaunchpadLauncher, test_ocr_engine, test_transcribe_engine, test_source_audit, TestRules, TestApiKeyFile, TestDownloadCliResolvesTheRequestedFile, TestFindWhisperServer and TestLifecycle. No second full run.
