# Privacy

Skills2Market runs on your PC. It has no account, no server and no tracking, and it sends the author nothing.

## What stays on your PC

Your files are in `%LOCALAPPDATA%\Skills2Market`. Paste that into the address bar of a folder window to see them. They include:

- your profile, and the files and notes you add
- the jobs it found, your answers, and the ones you marked as applied
- the resumes and cover letters it made, with notes about how they were scored
- your settings, and a log for finding errors

They are ordinary files without a password. Anyone who can use your Windows account can open them.

A few small things are kept elsewhere on your PC:

- Windows remembers the window's size, and that the app should open when you sign in, if you turned that on.
- **Preview** on the Templates page leaves test PDFs in your temporary folder, under `skills2market-preview`.
- **Claude Code keeps its own records** of what it did in `%USERPROFILE%\.claude\projects`, for 30 days unless you change that. They can include text
  from your resume.

If you choose to use an Anthropic API key instead of a plan, the key is kept in Windows Credential Manager and given only to Claude
Code. **Remove key** on the Check setup page deletes it.

## What goes to Anthropic

The app runs your own copy of Claude Code, signed in to your own account. It sends Anthropic what is needed for the task:

- **When you add a file or note:** its text, or the file itself if it is a picture or a scan, along with what you already saved.
- **When it makes documents:** the job posting, your saved experience and skills, your answers, and your profile. That includes
  your name, email, phone number and work eligibility, such as citizenship.
- **If you turn on scoring by Claude** in the settings file: job postings and a summary of your skills.

Anthropic handles this under your agreement with them, not with this project. **On personal plans, a setting decides whether Anthropic may
use your data to train its models.** Look at it before you start:
[claude.ai/settings/data-privacy-controls](https://claude.ai/settings/data-privacy-controls). Anthropic explains how long it keeps data in
[Claude Code's data usage page](https://code.claude.com/docs/en/data-usage). Claude Code also sends Anthropic its own usage and error reports, and that page
says how to turn them off.

Skills2Market never asks for, reads or keeps your Claude password or login.

Don't add anything you don't want sent, such as your Social Security number, or an employer's confidential report.

## What goes to other websites

- **Finding jobs:** the app downloads a public internship list from GitHub and reads the public job pages of the companies in its
  settings. It also opens the postings it finds, to read them and to check whether they are still open.
- **Making documents:** Claude may search the web and open pages to check a fact about the company. The Live page shows what
  it searched for.
- **Installing:** Python packages and other programs come from their own websites.

These sites see what any website sees: your internet address, the time and the page asked for. Job sites also see the name
"Skills2Market". The app doesn't send them your resume or profile.

## What goes to the author

Nothing, unless you choose to send it:

- **Send feedback** opens a Google Form in your browser. It is optional and doesn't ask for your name. The author reads the answers, and
  Google's own privacy policy applies.
- **Report a bug** opens a public GitHub page. Anyone can read what you post there, under your GitHub username.

GitHub shows the author how many times each release was downloaded, but not by whom.

## Delete everything

1. Copy out any resumes and cover letters you want to keep.
2. Close the app and delete the folder `%LOCALAPPDATA%\Skills2Market`.
3. In `%USERPROFILE%\.claude\projects`, delete each folder whose name ends in `AppData-Local-Skills2Market` or `Skills2Market-kit`.
4. Delete `skills2market-preview` in your temporary folder. Paste `%TEMP%` into the address bar to get there.
5. To delete what Anthropic holds, use the settings of your Claude account.
