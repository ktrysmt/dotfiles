# Writing procedure documents

Applies to runbooks, command-order issues, and any step-by-step procedure.

## Structure
- Write the steps as one numbered list in execution order (`### 1. ...`). Do not group them under 準備 / 作業前の確認 / 手順 / 作業後の確認 headings.
- Put each read-only check inside the step it verifies, as a command with its expected value. Only a check of the whole result may stand as its own step, and it comes last.
- After the steps, add one section: 切り戻し. For each point in time, give the way back, and say from which step on the way back no longer exists. Name the approver and what is lost.
- Do not add a reference-information section (予備情報), a prerequisites section, or a section listing what was or was not verified. Write each value in the step that uses it.
- Keep one operation in one document. Split it into several documents (for example two command-order issues) only when the executor, the approver or the date differs, and state that reason in each document.
- Put where each step runs (terminal, account and role) on the step itself, never in a section heading.

## Values the executor needs
- Write every value the executor must enter in the step that uses it. Never point to a value that lives only in another document or in chat.
- State the expected value of each check.
- Make each command block run on its own: re-derive every variable it uses instead of relying on an earlier block.

## Self-review before publishing
- Compare the headings pairwise. If one item could belong to both, merge or rename them.
- Resolve every cross-reference against the current text. Re-check after anyone, including the user, edits the document.
- After renumbering, merging or splitting steps, update every other artifact that cites a step number: PR and issue bodies, tickets, and other procedure documents.
