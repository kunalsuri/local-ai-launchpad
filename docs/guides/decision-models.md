# Ask a decision model typed questions: the Decisions page

A decision model does not write sentences. You give it a text (the *state*) and questions about it. It answers each
question with probabilities. Back to the [documentation home](../README.md).

## What a decision model is

llama.cpp's `llama-server` can run some models as decision models. They answer at `POST /v1/systemone`. When the model is
ready, the setup page asks `llama-server` what it can produce:

| The model produces | Links on the setup page |
| --- | --- |
| Only decisions | **Open Decisions** |
| Text and decisions | **Open the chat**, **Translate**, **Tasks** and **Open Decisions** |
| Only text | **Open the chat**, **Translate**, **Tasks** |

## Open it

1. On the setup page, press **Start the Model**, as for any other model.
2. When it runs, press **Open Decisions**. The page opens in a new tab, at the guarded address:
   `http://127.0.0.1:8081/decisions/` when the chat is on port 8080. While the guarded address is not up, there is no link.

**Read the model's licence on its Hugging Face page before you use its answers.** The page does not know the licence.
Several decision models are for non-commercial use only (CC-BY-NC-4.0).

## Use it

1. Write or paste the text in **State**, or press **Try an example**.
2. Under **Questions**, give each question an **Id** (a short name), a **Type** and its **Instructions** (the question
   itself). **Add question** adds one. **Remove** takes one away.
3. Press **Decide**, or **Ctrl+Enter** in the State box (**⌘+Enter** on a Mac).

There are three types:

| Type | Options you give | What comes back |
| --- | --- | --- |
| *Choice* | Two or more options, each with an optional description | The most probable option, the probability of each option, and a confidence from 0 to 1 (0 = all options are equally likely) |
| *Score* | 2 to 10 levels, lowest first, each with a description | The expected level (it can be between two levels), the probability of each level, and a confidence |
| *True or false* | Optionally, what true means and what false means | The probability that the answer is true |

The model answers each question on its own. Some models read all questions together: llama.cpp's README lists them.

The page checks your questions first. If something is wrong, it says what, and sends nothing:

- Every question needs an id, and no id can be used twice.
- A choice needs at least two options with different names.
- Every level of a score needs a description.

## Read the answer

Each question gets a card with the verdict, and one row with a bar and a number for each option or level. Below the cards
are the model's name and the number of tokens it read.

The probabilities are not guaranteed to be right for your data. Test them on examples that you know.

## Limits

- **No image input.** Some models can take images, but this page sends only text.
- The page keeps no history.

## When it fails

| The page says | What to do |
| --- | --- |
| *llama-server did not accept these questions (HTTP 400)* | Something in the questions does not suit this model, for example too many options. Read the message of llama-server below it. |
| *This model is not a decision model (HTTP 501)* | Start a decision model on the setup page. |
| *Could not reach llama-server* | The model stopped, or you did not open the page from the guarded address. Check the setup page and start the model again. |
| *llama-server answered HTTP N* | Another error. Read its message, when there is one. |

Every request goes through the Guard, which records it as the operation `decision`
([Watch what the local AI does](security.md)). The Guard does not check the text or the answer of a decision yet.
