# Ask Sensy: make it feel like ChatGPT or Claude, with your studio's data

Status: **being built** on one branch, step by step. See section 9 for progress. Checked on 25 Dec 2026 against version 0.36.0.
The chat is called **Ask Sensy**. The AI itself is called **Sensy**.
This builds on `CHAT_V2_PLAN.md`. The safe parts underneath (saved turns, approval tickets, access checks, spending limits) stay.
`AGENTS.md` rules still apply: the AI proposes, a person approves.

## 1. The short answer

The chat does not feel like ChatGPT for four reasons, in this order:

1. **It answers badly.** It asks "which project?" when it could look, and sometimes replaces a good answer with an error-like message.
2. **Its memory is thin.** The AI sees the last 4 messages, each cut to 300 characters, plus a 600-character summary of older ones.
3. **It feels dead while working.** You see "Working…", then the whole answer at once. Nothing types out, and it never says what it is checking.
4. **The screen is crowded.** On a 1366 px laptop the conversation gets 607 px, 44% of the width.

A new look alone will not fix this. The order below is: correct answers, then live feel, then the screen, then deeper features.

## 2. What I tested

I ran the app with invented projects and tasks, all chat switches on, signed in as the owner. The AI was Groq `gpt-oss-120b`, the app's default Groq model.

| I asked | What happened | Verdict |
| --- | --- | --- |
| Hi, what can you do? (1st run) | "I have not drafted anything yet, so there is nothing to approve…" | Wrong: a safety check replaced the answer |
| Hi, what can you do? (2nd run) | A long table naming internal tools such as `open_form` | Reads like a manual |
| Which tasks are overdue and who has them? | "Which project would you like to check?" (both runs) | Wrong: it never looked. Four tasks were overdue |
| Which of those is the most urgent, and why? | Asked for the project again (both runs) | Wrong |
| How is Lake House going? Give me a proper summary. | 30 to 37 seconds, then "AI service is busy or its limit was reached" (both runs) | Failed |
| The overdue question with AI switched off | A table of 5 tasks, one of them already **done** | Wrong data |
| Write a short polite message to the client about the tile delay | A tidy letter in 0.8 s, but with `[Client Name]` blanks, and it claimed the team was "actively working with the supplier", which no record says | Half right: it never used your data |
| My name for this project is Blue House. Remember it. | Promised to use it "from now on" | Promises more than it can keep: there is no lasting memory across chats |
| What did I ask you first in this chat? | Correct | Good |
| How should an architect charge for design changes after sign-off? | Sensible general advice, under stiff "Conclusion" and "Scope & Evidence" headings | Good content, robotic style |

**The pattern:** it handles general writing well and quickly. It fails when the answer needs your data, which is the whole point of having it in the app.

**Not tested:** Claude, OpenAI or Gemini (the Gemini key available to me was refused), your live server and its settings, a real phone, voice, file uploads, and roles other than owner. One model on a small made-up studio is enough to show the faults, not to measure overall quality.

## 3. What is wrong, and where

### Answers
| # | Problem | Where |
| --- | --- | --- |
| A1 | The "false draft" check looks for phrases such as "review and approve" or "ready to review". It throws away the **whole** reply, even for "The drawing set is ready to review." | `agent_chat.py`, `_CLAIMS_A_DRAFT` |
| A2 | Memory is 4 messages of 300 characters plus a 600-character summary, pasted in as one block of text. Short facts survive; long answers and tables do not. Answers shown as record cards are left out completely, so "which of those?" has nothing to refer to. | `agent_chat.py` `with_history`, `context_manager.py` |
| A3 | The AI can ask a question back without first trying a lookup. Its instructions are long and mostly about forms, and phrases leak out ("**Conclusion:**", "**Evidence:**"). | `agent_chat.py` prompts |
| A4 | "Overdue" and "late" in the no-AI answer only check the date, so finished tasks are included. | `views_core.py`, about line 207 |
| A5 | That table shows raw values: `in_progress`, `2026-12-19`, `(none)`. | the same answer path |
| A6 | Every request carries about 19 KB (about 4,000 tokens) before any real conversation. The free Groq limit is 8,000 tokens a minute and 100 requests a day, so a question needing two or three lookups can fail by itself. | prompt, tool list, AI account |
| A7 | Fixed-phrase matchers run before the AI for some questions, so similar questions can get answers in different styles. | `main.py` `_chat_turn` |

### Feel
| # | Problem | Where |
| --- | --- | --- |
| B1 | No live typing. The AI is called without streaming, and the finished text is sent once. A `text_delta` event is reserved but never sent. | `agent_loop.py`, `providers.py`, `turn_worker.py` |
| B2 | The only progress words for a question are "Thinking…", "Waiting…" and "Working…". | `chat.js` `cxTurnEvent` |
| B3 | The server checks for new events once a second. An answer ready in 1.0 s appeared after 2.2 s. | `ai_turn_routes.py` `SSE_POLL_SECONDS` |
| B4 | You cannot type your next message while it answers. | `chat.js` `cxComposer` |
| B5 | The same three suggestions follow every answer. | `chat_controls.py` `next_questions` |
| B6 | Replies cannot show italics, links, nested lists or code blocks. | `chat.js` `cxFormatReply` |

### Screen
| # | Problem |
| --- | --- |
| C1 | Four columns: menu, dark chat list, conversation, and a Context panel that is usually empty ("No cited records yet"). |
| C2 | A new chat opens scrolled to the bottom, so the logo is cut off on a laptop and the heading on a phone. |
| C3 | On a phone the **New** button is hidden. You must open the chat list to start again. |
| C4 | It has four names: Ask Studio, Ask StudioOS, StudioOS AI and Sense AI. |
| C5 | Every message shows a full date and time and a row of buttons, plus the avatar and name. |
| C6 | The start screen is six form shortcuts. Only two are questions, and none come from your real work. |
| C7 | The input area has a "Find actions" button, hints and sometimes a separate voice panel, so it takes 163 px of a 768 px screen. |
| C8 | Chats cannot be renamed or pinned. The title is just the first message, and search covers titles only. |

### Data
| # | Problem |
| --- | --- |
| D1 | The chat knows the chosen project and an open task. It does not know which invoice, client, report or list you are looking at. |
| D2 | There is no way to point at a record, such as typing `@Lake House`. |
| D3 | Sources sit in the side panel, not next to the sentence they support. |
| D4 | You cannot drop in a PDF or photo and ask about it. Files are kept for review or drafted as a receipt. |

## 4. What other products do

I could only read search results, because this session blocks opening the product pages. Check a detail before copying it exactly.

| Product | How its AI works | What to take |
| --- | --- | --- |
| **Notion** | Uses the page you are on by default, or the blocks you selected. `@` adds pages and people. You can pick sources. It has the same permissions as you. [Notion help](https://www.notion.com/help/notion-agent) | Current screen as context, `@` mentions |
| **Linear** | Opens anywhere with Ctrl/Cmd+J. Shows progress as it works. Each chat is a tab, with history. A good conversation can be saved as a reusable skill, run with `/`. [Docs](https://linear.app/docs/linear-agent), [launch note](https://linear.app/changelog/2026-03-24-introducing-linear-agent) | One shortcut, visible steps, `/` commands |
| **Linear, inside** | Loads only the abilities a request needs, and puts limits in the tools rather than in long instructions. [How they built it](https://linear.app/now/how-we-built-linear-agent) | Exactly the fix for A3 and A6 |
| **Zoho CRM (Zia)** | One chat window for insights, help and actions. Answers can be charts, with follow-ups such as "add a filter" or "save as a view". [Zoho](https://help.zoho.com/portal/en/community/topic/unveiling-the-next-iteration-of-ask-zia-in-zoho-crm) | Useful follow-ups based on the answer |
| **Zoho Books (Zia)** | Opens from the right sidebar. Answers "how many invoices are overdue this week?" and creates transactions in the background. [Zoho Books help](https://www.zoho.com/books/help/ai-features/ai-features.html) | Money questions must simply work |

StudioOS already has something worth keeping: **every change becomes a draft card that a person approves.** I found no clear description of an equivalent step in the pages above.

## 5. How it should feel

**Asking a question**
```
You:   Which tasks are overdue and who has them?

       ✓ Checked tasks in 3 projects                    (tap to see the steps)

       Four tasks are overdue. Ravi's Lighting plan is the
       furthest behind, at 9 days.

       Task                   Project       Who     Late by
       Lighting plan          Hill Office   Ravi    9 days
       Kitchen tile layout    Lake House    Asha    6 days
       Electrical drawings    Lake House    Ravi    2 days
       Mood board             Garden Villa  Neha    1 day

       [Move the Lighting plan date]  [Draft a reminder to Ravi]
```

**The screen**
```
Laptop                                      Phone
┌──────┬────────────────────────────┐       ┌──────────────────┐
│ Menu │ ☰ Chats    Ask Sensy    ✎ │       │ ☰  Ask Sensy   ✎ │
│      │                            │       │                  │
│      │     conversation, one      │       │   conversation   │
│      │     column, max 760 px     │       │                  │
│      │                            │       │                  │
│      │  ┌──────────────────────┐  │       │ ┌──────────────┐ │
│      │  │ Ask anything…        │  │       │ │ Ask anything │ │
│      │  │ +  @Lake House  🎤 ↑ │  │       │ │ +        🎤 ↑│ │
│      │  └──────────────────────┘  │       │ └──────────────┘ │
└──────┴────────────────────────────┘       └──────────────────┘
```
- The chat list opens and closes. The Context panel goes away: sources appear under the answer, and drafts appear as cards.
- The same chat opens as a side panel on every screen with Ctrl/Cmd+J, and says what it can see: "Looking at: Invoice 24, Lake House".

## 6. The plan

All steps are built on one branch, each as its own commit with tests. Steps 1 to 3 make the biggest difference.

### Step 1. Correct answers
- **Failing tests first**, from the table in section 2, added to `tests/chat_eval`.
- Replace the phrase check (A1). A draft card appears only when a real draft exists, so the words matter less. If the reply says *this turn* made a draft and none exists, correct that sentence only. Keep all current tests on false draft claims.
- Look before asking (A3): a question about records must try a lookup before it may ask which project. Enforce this in the loop, not only in the instructions.
- Fix overdue (A4) using the shared `CLOSED_TASK_STATUSES`, and show labels and readable dates (A5).
- Rewrite the instructions to be short and natural, with no fixed "Conclusion / Evidence" layout.
- Letters and messages about a project use its real client name and recorded facts, and never add facts of their own.

**Done when** all the studio-data questions in section 2 are answered correctly, five runs in a row, on the model you choose.

### Step 2. Real memory
- Send the conversation as proper back-and-forth messages, up to a size limit instead of short cut-off pieces. Summarise older parts.
- Do not promise to remember something for ever unless the app can. Lasting personal notes can come later as a separate choice.
- Include what record cards and tables showed, **re-read under the person's current access**, so "which of those?" works.
- Send only the tools a question needs, to make room for memory (A6). Turn on prompt caching for the agent on AI services that support it.
- Privacy masking stays as it is.

**Done when** a 15-message conversation can still refer to its first answer, and losing access to a project removes it from memory.

### Step 3. Live feel
- Stream the answer word by word through the existing saved-turn events, for all four AI services.
- Show real steps in plain words: "Checking tasks…", "Reading Lake House…". They fold into one line when finished.
- Deliver events as soon as they exist, not once a second.
- Let people type while it answers. Stop keeps what is already on screen, marked "Stopped".
- Hidden values (`[CLIENT_1]`) are restored **before** text is sent, and access is rechecked during the reply, as today.

**Done when** the first sign of work shows within half a second and lookup-free answers start typing within about 1.5 seconds, on a normal connection.

### Step 4. New screen
- The layout in section 5, one name everywhere, and **New** always visible.
- Time and buttons appear on hover or tap. Actions: copy, try again, edit, good or bad.
- The start screen greets you and offers three or four questions from your real work, such as "4 tasks are overdue. Who should I chase?". Form shortcuts move into the **+** menu.
- Full formatting (B6), still built safely with no raw HTML.
- Tables show about 8 rows, then "Show all". Every record opens in the side panel.
- Checked in Light, Dark and Sunlight, at 360, 390, 768, 1366 and 1920 px, by keyboard and screen reader.

### Step 5. Knows what you are looking at
- Pass the open screen and record to the chat, shown as a small label you can remove. The server checks access to it.
- `@` to mention a project, task, client, supplier or invoice. `/` for common jobs.
- Sources directly under the answer, each one opening the record.
- Follow-up buttons based on the answer, replacing the fixed three.

### Step 6. Files and chat history
- Ask about a photo or PDF in the conversation, with the current private storage and safety scan.
- Automatic short titles, rename, pin, and search inside messages. Rename and pin use new database fields (approved on 25 Dec 2026).

### Step 7. Tidy up
- Send all questions down one path and retire the old phrase matchers, but only where tests show the new path is as good.
- Keep a simple no-AI answer for when the AI service is down, and say so clearly.

### What will not change
Approval before anything is saved, the two-person money rule, role and project access, permanent chat history, and the daily spending limit.

## 7. How we will know it is better
A fixed set of 40 invented studio questions (owner, manager, architect, site engineer, accounts; English, Hindi, Telugu and mixed) is run before and after each step:
- Right answer, matching the normal screen exactly.
- No needless question back.
- No false claim of a draft, and no data the person may not see. **Both must be zero.**
- Time to first word, time to finish, and cost per question.

## 8. Decisions

| Question | Answer |
| --- | --- |
| One name | **Ask Sensy**. The AI is **Sensy**. |
| New database fields for rename and pin | Yes |
| How much to build | Everything, steps 1 to 7, including the chat screen |
| Which AI service the live app uses | **Still open.** A free Groq account cannot run a chat like this. I recommend a paid key with a stronger model, chosen by running the same questions on two or three models. Your daily limit still caps the cost. |

## 9. Plan re-checked against the code

Checking each step against the code before building changed these points:

1. **Memory also has an age limit.** After 24 hours, or when a person's access changes, only their own words are kept, with names and amounts hidden. That is a deliberate privacy rule, so it stays.
2. **There is a second size limit.** A request may be at most 30,000 bytes (a setting). Longer memory must fit inside it, so memory gets whatever room the instructions and tools leave, newest messages first.
3. **Streaming is safe for saving.** The person's message is saved before the AI is called, and nothing else is being written while text arrives. Text shown live is only a preview: the saved reply always replaces it, after the draft and access checks.
4. **Stop cannot keep a half answer in the history.** History is permanent, and a stopped reply is refused by design. The half answer stays on screen, marked as stopped and not saved.
5. **Photos and PDFs differ.** Text can be read from a PDF on the server. A photo needs either text reading on the server or an AI service that accepts pictures, and names inside a photo cannot be hidden from the AI service. So photos follow the existing "Read bill photos in chat" setting.

## 10. What was built

| Step | Built |
| --- | --- |
| 1. Correct answers | One set of instructions for Sensy, instead of one per tool. Questions get reading tools only. |
| 2. Real memory | The conversation is sent as real turns, newest first, within the size limit. The 24-hour privacy rule is unchanged. |
| 3. Live feel | The reply appears as it is written, with the current step under it. Stop works, and you can type the next message while it answers. Set `STUDIOOS_CHAT_STREAM=off` to turn live text off. |
| 4. New screen | One reading column, a light chat list you can hide, and one message box. Long tables show 8 rows with a button for the rest. Sources sit under the answer; the Context panel is gone. |
| 5. Knows what you mean | Type `@` to pick a record, client invoices and supplier bills included (by number, amount or name), `/` for an action. Ctrl+J (Cmd+J on a Mac) opens Sensy beside any screen. Sensy knows the project, task, contact or Books report that is open; an invoice or bill has its own **Ask Sensy** button. A label above the message box shows what it is using, with an ✕ to leave it out. |
| 6. Files and chats | Ask about an attached PDF or photo. Rename, pin and search inside chats (database change 117 adds two fields). |
| 7. Tidy up | If the AI cannot be reached, Sensy says so. A plain request such as "show tasks" still gets its list from the records. |

Limits to know about:
- **Older phrase matchers stay.** With the AI on, Sensy is asked first. They are the only answers when no AI key is set or the AI is down, so removing them would leave those cases with nothing.
- **Photos are read as text only.** The picture itself is not sent to the AI service.
- **The 40-question comparison was not run.** The AI account available for testing allows too few requests a day. Run it once the AI service in section 8 is chosen.
- **Amounts in an open invoice or report are hidden from the AI service**, like all amounts. StudioOS works out the order of the rows (largest first) itself; Sensy cannot do other sums with them.
- **Long reports are shortened** to about 40 rows, and the totals are always kept.
