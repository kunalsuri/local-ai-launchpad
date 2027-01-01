# Find out which model you like more: Blind Test

Open **Labs**, then **Blind Test**. Two of your models answer the same prompts. You pick the better answer without
knowing who wrote it. Then the page shows the names. Your votes build a scoreboard. Back to the
[documentation home](../README.md).

The result is your personal opinion, not a benchmark.

## What you need

- Two models in your models folder that llama.cpp can run. The page does not list models from other folders.
- Free memory for the larger of the two. Only one model is in memory at a time.
- No other job that needs the memory: stop the chat, the OCR model and the speech engines first, and let a download, a
  model comparison or a llama.cpp install finish. Stop a model that [`serve`](serve.md) runs in a terminal (**Ctrl+C**
  there). The page says which one is in the way. During a test the
  chat, model downloads and these engines cannot start.

## Run a test

1. Open the setup page (`./launchpad.sh`, or `launchpad.bat` / `launchpad.command`), then choose **Labs** → **Blind Test**.
2. Choose the *First model* and the *Second model*.
3. Type 1 to 5 prompts, one per line, in any language. A prompt can have up to 500 characters. **Use example prompts**
   fills in three.
4. Press **Start the blind test**. The page shows which model works and how many prompts it has answered.
   **Stop the test** ends it. A stopped test counts no votes.
5. Read answer **A** and answer **B**. The order is random and drawn again for each prompt.
6. Press **A is better**, **B is better**, **Tie** or **Both are bad**. The names and the speeds of that prompt appear.
   You can vote once for each prompt.
7. Press **Next round**. After the last vote you see the final score of this test. **Play another test** or **New test**
   starts again. Until you start it, **Back to the answers** takes you back.

The answers appear only when both models have finished. An answer that appeared earlier would tell you who wrote it.

## Read the scoreboard

The scoreboard adds up all your blind tests: wins, losses, ties, *Both bad* and votes for each model. It is still there
after a restart. With fewer than 30 votes a model is marked *Few votes*, and the page says that the result is not
reliable yet. Even at 30 votes, chance alone moves a win rate by about 18 points up or down.

Models meet different opponents, so a model that only met weak ones can lead. Compare two models directly when it matters.

**Clear the scoreboard** asks first, then deletes all votes. You cannot undo it.

## What is saved

Only the vote counts and the model file names, in `config/.launchpad-state.votes.json` on this computer (beside the file
that [`STATE_FILE`](../reference.md) names). Your prompts and the answers stay in memory. They are gone when you start
another test or close the setup page.

## How the models are asked

Both models get the same settings: a context of 4096 tokens, at most 512 tokens for an answer and temperature 0.
Thinking is off when your llama-server can do that. An answer that reached the limit is marked. Each prompt is a new
conversation without a system prompt.

A model can still give itself away, for example when you ask for its name. Ask about something else.

## When something goes wrong

| You see | What to do |
| --- | --- |
| *A blind test needs two models that can run* | Download another model on Home, then press **Check again** |
| *Stop the chat first*, or another job in the way | Stop that job or let it finish, then start again. Your prompts are still there |
| *The test failed* with the name of a model | The reason and the output of llama-server are on the page. Often the model is too large for the memory. No vote is counted |
| *There is no vote on this prompt* | One model did not answer this prompt. The page shows the reason. You can vote on the other prompts |
| *The scoreboard file cannot be read* | The file is damaged, and no vote is counted. **Clear the scoreboard** starts a new one |

To see answers side by side with the names, use **Compare** in [My models](../setup-page.md).
