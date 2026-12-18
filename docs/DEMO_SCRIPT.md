# One Cent | Demo script

Follows the "strong demo" list of the Imploa brief: two people on two laptops, one shared project live; an
agent asks a question and a teammate answers from the interface; every task shows who, which agent and a live
status; at least one real coding agent connected.

Cast (demo identities): **Maya** (PM) on laptop A, **Jonas** (developer, Claude Code) on laptop B. Sara, Lena
and Clara are picked from the "You are" menu on laptop A when needed.

## Pre-flight checklist (before recording or going on stage)

- [ ] Both laptops on the same private hotspot. No public Wi-Fi, no tunnel.
- [ ] Laptop A: hub started with `python -m uvicorn app.server:app --host <lan ip> --port 8000`; bridge token
      noted.
- [ ] `XAI_API_KEY` set on laptop A (checkout agent). Check with `python -m app.probe`.
- [ ] Laptop B: client repo cloned, `claude` CLI installed and signed in, one manual headless run done today.
- [ ] Laptop B: bridge started **before** recording:
      `python -m bridge --server http://<host>:8000 --token <t> --as jonas --agent claude-code --repo <clone>`.
      Terminal then minimized; it is not shown again.
- [ ] Lena's bridge running (`--agent grok-build`) on laptop A or a third machine, or Grok Build shown as
      registered; `grok` CLI signed in.
- [ ] "Seed demo project" pressed; no agent working; H-2 is Up next.
- [ ] Both browsers on `http://<host>:8000/project`: A as Maya, B as Jonas. Both show 2+ people online.
- [ ] H-2's description is phrased so the agent will ask one question (for example a wording choice for the
      receipt line). Rehearsed at least twice with the real CLI. **To be verified.**
- [ ] Screen recorder captures both screens (side by side or picture-in-picture). Notifications off. Font
      size up.
- [ ] Fallback ready: a second bridge command with `--agent fake` typed in a hidden terminal (see Fallback).

## 2-minute recording

Times are targets. **[CUT]** marks where waiting is cut in editing; say so in the video description ("waiting
times shortened").

| Time | Screen | Action | Voice-over |
| --- | --- | --- | --- |
| 0:00–0:12 | A | `/project` overview | "Coding agents live in one person's terminal. The rest of the team can't see who works on what or where an agent is stuck. One Cent is one shared page for the whole team and their agents." |
| 0:12–0:25 | A then B | Client request at the top; task board; point at person, agent, status on each card. Cut to B: same page, same state. | "Clara's request, the tasks, and on every task: the person, the agent and a live status. Jonas sees the same page on his own laptop." |
| 0:25–0:35 | A | Agents panel: Claude Code (Jonas, his laptop, live), Grok Build (Lena, live), Checkout agent (Sara, server). | "Every agent in one panel: who it works with, where it runs, and what it is doing now. Claude Code and Grok Build are real CLIs on the developers' laptops." |
| 0:35–0:45 | A | Maya clicks Start on H-2 "Add receipt line for loyalty credit" (Jonas · Claude Code). | "Maya starts Jonas's task from the page. No terminal." |
| 0:45–1:05 | A and B | Status In progress on both screens; agent activity lines stream ("Reading shop/receipt.py"). **[CUT]** shorten the agent's work. | "Claude Code is working in its own git worktree on Jonas's laptop. Both screens stream what it does." |
| 1:05–1:20 | B | Card turns Needs input, question card with options. Jonas clicks one option. | "The agent needs a decision. It asks on the page, not in a terminal. Jonas answers with one click." |
| 1:20–1:35 | A | Status back to In progress, then Done. Open the diff. **[CUT]** shorten the wait. | "The agent resumes the same session and finishes. The diff and the changed files are on the task." |
| 1:35–1:50 | A | Sara's checkout task: Needs input from Clara. Switch to Clara, decision card "Keep free delivery". | "Sara's checkout agent found that one cent of credit costs a customer €5.99 more. It asks the client, and Clara decides on the same page." |
| 1:50–2:00 | A | Whole page. | "One project, one place, everyone and every agent live. One Cent." |

If the checkout segment does not fit, drop 1:35–1:50 and end at 1:50 on the done task. The brief's demo items
are all covered before 1:35.

## 4-minute live finalist script

Two presenters: presenter 1 at laptop A (Maya), presenter 2 at laptop B (Jonas). Projector shows laptop A;
switch to B for the answer, or show both.

**0:00–0:30 Problem.** Presenter 1: terminal agents are single-player; the team can't see who works on what,
with which agent, where it's stuck. "Here is one client project with five people and four agents."

**0:30–1:10 Who works on what, one place.** Client request at the top. Walk the board: each task's person,
agent, status. Point at a seeded done task and say it is seeded ("this one we prepared earlier, it says so on
the card"). Show presence: two laptops online.

**1:10–1:40 Every agent.** Agents panel: Claude Code on Jonas's laptop (host name visible), Grok Build on
Lena's, the checkout and content agents on the server. Live vs fake label visible.

**1:40–2:40 Steer without commands, real agent, question round trip.** Presenter 1 starts H-2 on laptop A.
Presenter 2 holds laptop B up / switches projector: the same card moves to In progress, the activity streams.
While waiting, presenter 1 explains the bridge in one sentence: "Jonas's real Claude Code runs headless in a
git worktree on his laptop; the bridge streams its work here." **Time cut:** if the agent is slow, move to the
checkout segment and come back. The question arrives; presenter 2 answers with one click on laptop B; both
screens show it continuing; Done with diff.

**2:40–3:20 Client decision.** Sara's checkout task asks; switch to Clara; the card shows the verifier's
evidence (€60.00 → €65.99 for €0.01 credit). Clara clicks "Keep free delivery". The agent repairs; the checks
pass on 10,000 order values. **Time cut:** if the run is still working, show the decision card only and say
the repair continues in the background.

**3:20–3:45 Optional: anyone can create a task.** Presenter 2, as Jonas, creates a task for Lena and Grok
Build from laptop B; it appears on laptop A instantly. Skip if behind time.

**3:45–4:00 Close.** "Five must-haves, one page: who works on what, every agent, steering without commands,
one project, two laptops live. Built with Claude Code and Grok Build."

## Fallback (no network to the model, CLI fails, agent slow)

1. Stop Jonas's bridge and start it with the fake driver:
   `python -m bridge --server http://<host>:8000 --token <t> --as jonas --agent fake --repo <clone>`.
2. Say it out loud and leave it on screen: "This is the fake driver for an offline demo; the agents panel marks
   it as not live." Never present it as Claude Code.
3. Run the same flow: start, activity, question card, one-click answer, done with diff.
4. If the hub itself fails: show the recorded video.

If `XAI_API_KEY` is missing or the model is down, the checkout agent refuses to start and says why; skip the
client decision segment.

## After the demo

Note what was live (which CLIs, which tasks) in the video description and in `docs/SUBMISSION.md`.
