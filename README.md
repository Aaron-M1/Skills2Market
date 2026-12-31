# Skills2Market

A free Windows app that finds internships and writes a resume and cover letter for each one you choose.
You check them, then you apply yourself.

It is for students who apply to many internships and don't want to rewrite their resume every time. It runs on your
own PC and uses your own Claude plan.

**This is an early test version.** Expect rough edges, and please [tell me about them](#feedback-and-bugs).

![The Jobs page: a list of internships with a fit score, and details of the selected one](docs/screenshots/jobs.png)

*The companies, jobs and people in these pictures are made up.*

## What it does

- **Finds internships** on a public list kept by volunteers and on the job pages of about 30 companies. Many of them are
  tech companies, so some majors will find fewer jobs here than others.
- **Scores how well each one fits you**, from 0 to 100, and leaves out poor fits.
- **Writes a resume and cover letter** for each job you pick, as PDF files.
- **Reviews its own work.** A second pass scores the documents, suggests fixes and scores them again. You can read every change.
- **Asks you** when it needs a fact only you know. If you don't know either, it is told to leave the fact out.
- **Shows skill gaps:** what postings often ask for that you haven't told it about.
- **Warns you** when it notices that a posting limits the use of AI, or asks for something you don't have.

## What it does not do

- It does not fill in or submit applications. You do that on the company's website.
- It does not promise an interview or a job. The scores are Claude's opinion or simple rules, not the employer's.
- It does not run on a Mac or a phone.
- It does not have accounts or a website, and it sends the author nothing.

## Check everything before you send it

Claude makes mistakes. It can overstate what you did, get a date wrong or misread a posting. **You are responsible for
what you send.** For each job:

1. Read the whole resume and cover letter. Remove anything that isn't true.
2. Check your name, email, phone number, dates and GPA.
3. Read the posting yourself, including any rule about using AI.
4. Read any "Check before applying" note the app shows for the job.

## What it costs

The app is free. It needs **Claude Code**, a program made by Anthropic, and Claude Code needs a paid Claude plan. See
[Anthropic's prices](https://claude.com/pricing).

Making documents uses a lot of your plan:

- **Each resume and cover letter uses a noticeable part of a Pro plan's 5-hour limit.** Expect to make a handful before you
  have to wait, not dozens. Plans also have a weekly limit.
- Anything else you do with Claude counts against the same limits. Anthropic can change them at any time.
- When you reach a limit, the app waits and then carries on by itself. Press **Pause** if you don't want it to start anything else.
- If you have turned on paid extra usage in your Claude account, or set up Claude Code with an API key, you can be charged
  beyond your plan.
- **Auto create** makes documents without asking you first. It is off until you turn it on, and then stops at 10 jobs a day unless
  you change that. Jobs you pick yourself aren't counted against that stop.
- Finding and scoring jobs uses none of your plan with the standard settings. Reading a file you add uses a little.

## Install it

You need a 64-bit Windows 10 or 11 PC and some patience. You use a terminal once. A terminal is a window where you type
commands. You don't need administrator rights for Skills2Market itself.

### Try the demo first

The demo shows made-up jobs. It needs no Claude plan and sends nothing.

1. Install [Python 3.11 or newer](https://www.python.org/downloads/windows/) (64-bit).
2. Open the [Releases page](https://github.com/Aaron-M1/Skills2Market/releases) and download the newest zip file. Right-click it,
   choose **Extract All**, and put the folder somewhere you will keep it, such as Documents.
3. Open the extracted folder, the one that has `setup.ps1` in it. Click the address bar at the top of the window, type
   `powershell` and press Enter. A terminal opens.
4. Paste this line and press Enter:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup.ps1
   ```

   The `-ExecutionPolicy Bypass` part lets this one script run. It doesn't change your PC's settings.
5. Read what it will install, type `y` and press Enter. It uses about 250 MB, inside the app's folder.
6. Open **Skills2Market demo** from the Start menu.

### Get ready to make real documents

| Program | Why | How |
|---|---|---|
| Claude Code | Writes the documents | Open PowerShell, paste `irm https://claude.ai/install.ps1 \| iex` and press Enter. This is Anthropic's own installer. [Its guide](https://code.claude.com/docs/en/setup) |
| Git for Windows | Claude Code uses it to run commands | Install it from [git-scm.com](https://git-scm.com/downloads/win). The installer's own choices are fine, and you don't need a GitHub account |
| MiKTeX | Turns the documents into PDF files | Install it from [miktex.org](https://miktex.org/download). When it asks about installing missing packages, choose **Always**. Then open **MiKTeX Console**, check for updates and install them |

1. Install the three programs in the table.
2. Open **Skills2Market** from the Start menu and choose **Check setup**. Choose **Sign in to Claude** if it shows that button. Then
   choose **Check again** until nothing says "Needs fixing".
3. Under **Try it**, choose **Make test documents** (the first time can take a few minutes), then **Send a test message**.

You need a paid Claude plan. An Anthropic API key also works, but it is billed by use, and one resume and letter can cost several
dollars. Skills2Market never asks for your Claude password: you sign in inside Claude Code itself.

If you move the folder or download a new version, run `setup.ps1` again. If the window doesn't open, run
`.\.venv\Scripts\python.exe -m skills2market doctor` in the folder to see what is wrong.

## Use it

### 1. Tell it about yourself

The app opens on **Set up** until it knows enough to start. You can close it at any step and carry on later.

1. **Basics:** your name, school, contact details and the jobs you want.
2. **Documents:** add resumes, cover letters, transcripts or project reports. No documents? Skip this step.
3. **In your own words:** describe anything that isn't in a document. Say what you did yourself, with which tools, and what came of it.
4. **Questions** and **Conflicts:** fill in what only you know, and pick the right one when two sources disagree.
5. **Review:** tick what is right. **Nothing is saved until you approve it.**

Later, add more under **Your profile**.

![The Set up page: the steps on the left and the first form](docs/screenshots/setup.png)

The more real detail you add, the less the documents have to leave out.

![Reviewing the facts found in a note before saving them](docs/screenshots/review.png)

### 2. Find jobs

Press **Find listings**. New matches appear on the **Jobs** page with the best fit first. You can filter them by the website
the application is on, such as Workday or Greenhouse. Change the season and the lowest fit under **Settings**.

### 3. Make documents

Tick the jobs you want and press **Create documents**. The **Live** page shows each step and each change. Some websites don't let apps
read their postings. For those, the app asks you to paste the posting in.

![The Live page: the steps for one job and the changes made to its documents](docs/screenshots/live.png)

### 4. Answer questions

The **Questions** page lists facts that only you know. After you answer the ones for a job, press **Regenerate documents** to
use your answers. That uses your plan again.

![The Questions page](docs/screenshots/questions.png)

### 5. Check, apply, keep track

Open the resume and cover letter, [check them](#check-everything-before-you-send-it), and apply on the company's website. Then press **I already applied** to
move the job to the **Applied** page.

The **Skill gaps** tab under **Your profile** shows what postings keep asking for. Say so if you have it, or hide it if you don't.

![The Skill gaps tab](docs/screenshots/skill-gaps.png)

## Privacy

- Your files stay on your PC, in `%LOCALAPPDATA%\Skills2Market`.
- The text needed to make your documents goes to Anthropic, under your own Claude account.
- Searching for jobs contacts the job websites, like opening them in a browser would.
- The app sends nothing to the author. There is no tracking.

[PRIVACY.md](PRIVACY.md) has the details, including how to delete everything.

## Feedback and bugs

- **[Send feedback](https://docs.google.com/forms/d/e/1FAIpQLSf1cDVt-uKEhbN5EISsYrxiVjrVs4EzRQ8d_LXSHt45ssGJQA/viewform):** a short, optional form. Leave out your name and anything from your resume.
- **[Report a bug](https://github.com/Aaron-M1/Skills2Market/issues):** needs a free GitHub account. **Reports are public.** Don't include your resume, personal details or a
  screenshot you haven't checked.

Both links are also in the app under **Settings**. For a security problem, read [SECURITY.md](SECURITY.md) first.

## Remove it

1. In the app, under **Settings**, untick **Open Skills2Market when I sign in to Windows** if you turned it on.
2. If you saved an API key, open **Check setup** and choose **Remove key** before you close the app.
3. Delete the app's folder. In the Start menu, right-click **Skills2Market** and **Skills2Market demo**, choose **Open file location**,
   and delete both shortcuts.
4. To delete your own files too, follow [PRIVACY.md](PRIVACY.md#delete-everything). Copy out any resumes you want to keep first.

## License and credits

Skills2Market is free software under the [GNU Affero General Public License, version 3](LICENSE) (AGPL-3.0). You may use, change and share it. If
you share a changed version, or let people use one over a network, you must offer them its source code under the same license.
It comes with no warranty.

**Not made or endorsed by Anthropic.** Claude and Claude Code are Anthropic's. The app runs your own copy of Claude Code, which is
not included here and has its own terms.

These parts are other people's work, under their own terms:

| Part | License | Notes |
|---|---|---|
| `kit/` | MIT, [kit/LICENSE](kit/LICENSE) | A **changed** copy of [claude-resume-kit](https://github.com/ARPeeketi/claude-resume-kit) by Akhil Reddy Peeketi. The original's author isn't responsible for the changes |
| `resume.cls` and `cv.cls` in `kit/resume_builder/templates/` | Free to copy and change if the notice at the top stays | By Trey Hunner, changed by LaTeXTemplates.com |
| [PySide6 Essentials](https://pypi.org/project/PySide6-Essentials/) (Qt) | LGPL-3.0 (or GPL) | Draws the window. Not included: installed from PyPI |
| [requests](https://pypi.org/project/requests/) | Apache-2.0 | Not included: installed from PyPI |
| [PyYAML](https://pypi.org/project/PyYAML/) | MIT | Not included: installed from PyPI |
| [keyring](https://pypi.org/project/keyring/) | MIT | Not included: installed from PyPI |
| [pypdf](https://pypi.org/project/pypdf/) | BSD-3-Clause | Not included: installed from PyPI |
| [Summer2027-Internships](https://github.com/vanshb03/Summer2027-Internships) list | MIT | Not included: downloaded when you search |

The badges for application platforms, such as the W for Workday, are letters on a colored square drawn for this app by
`tools/make_platform_icons.py`. They are not the companies' logos. The names belong to those companies, which have no
connection to this app.
