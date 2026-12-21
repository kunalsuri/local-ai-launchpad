# Ask a decision model typed questions: the Decisions page

A decision model does not write sentences. You give it a text (the *state*) and typed questions about it, and it answers
each question with probabilities. It is one HTML file (`launchpad/ui/decisions/index.html`) that talks to the model
through the Guard. Back to the [documentation home](../README.md).

## What a decision model is

llama.cpp's `llama-server` runs some models natively as decision models: they answer `POST /v1/systemone` with typed
answers. When `llama-server` is ready, the setup page asks it what the model can produce (`GET /v1/models`, the
`output_modalities` of the model). If it reports `decisions` and no `text`, the model is a decision-only model: it has
no chat, so the setup page offers no **Open the chat**, **Translate** or **Tasks** link for it. A model that reports
both `text` and `decisions` keeps its chat links and gets the Decisions link as well. A model that only writes text
has no Decisions link, because it has no `/v1/systemone`.

## Open it

1. On the setup page, start the model with **Start the Model**, like any other model.
2. When it runs and the guarded address is up, click **Open Decisions**. The page opens in a new tab. Its address is the
   guarded address followed by `/decisions/` (`http://127.0.0.1:8080/decisions/` when the chat is on port 8080).
   While the guarded address is not up, no link is shown.

The licence of the model is not known to the page, so it always says: *Check this model's licence on its Hugging Face
page before you use its answers: several decision models are for non-commercial use only (CC-BY-NC-4.0).* Read the
licence of the model you started before you use its answers for anything beyond trying it.

## Use it

1. Write or paste the text in **State**, or press **Try an example** (a customer message and three questions).
2. Under **Questions**, give each question an **Id** (a short name for its answer), a **Type** and its
   **Instructions** (the question itself). **Add question** adds another; **Remove** takes one away.
3. Press **Decide** (or **Ctrl+Enter** in the State box; **⌘+Enter** on a Mac). **Decide** is disabled while the state is
   empty or there is no question.

The three types, as llama.cpp's README describes them:

| Type | Options you give | What comes back |
| --- | --- | --- |
| *Choice* | Two or more options, each with an optional description | The option with the highest probability, the probability of each option, and a confidence from 0 to 1 (0 means all options are equally likely) |
| *Score* | 2 to 10 levels, lowest first, each with a description | The expected level (it can lie between two levels), the probability of each level with its description, and a confidence |
| *True or false* | Optionally, what true means and what false means | The probability that the answer is true |

The questions of one request are answered independently, except for the models the README lists as reading all
questions together. Before it sends anything, the page checks that every question has an id, that ids are not used twice,
that a choice has at least two options with different names, and that every score level has a description; it says what
is wrong instead of sending.

## Read the answer

Each question gets a card with its id and type, the verdict, and one row per option or level with a bar and the
probability as a number. Below the cards the page shows the model's name and how many tokens it read. The
probabilities are scaled with the temperatures stored in the model file and are not guaranteed to be calibrated for your
data. Everything the model sends back is shown as text.

## Limits

- **No image input.** This first version sends text only. `/v1/systemone` can take images for some models; this page
  does not send any.
- The request is not saved: the page keeps no history.

## When it fails

| The page says | Meaning |
| --- | --- |
| *llama-server did not accept these questions (HTTP 400)* | The request was invalid for this model, for example too many options. llama-server's own message follows. |
| *This model is not a decision model (HTTP 501)* | The running model has no `/v1/systemone`. Start a decision model on the setup page. |
| *Could not reach llama-server* | The model stopped, or the page was not opened from the guarded address. Check the setup page and start it again. |
| *llama-server answered HTTP N* | Any other error, with its message when it sent one. |

Every request goes through the Guard, which records it as the operation `decision`
([Watch what the local AI does](security.md)).
