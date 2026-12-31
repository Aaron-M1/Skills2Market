# Security

## Report a problem privately

If you find a way to make the app reveal someone's files, run commands it shouldn't, or send data somewhere it shouldn't,
please don't describe it in a public issue.

1. Open [a private report](https://github.com/Aaron-M1/Skills2Market/security/advisories/new). You need a free GitHub account.
2. Say what you did, what happened and which version you have.
3. Leave out real resumes, passwords and personal details. A made-up example is best.

If that page doesn't open, post a [public issue](https://github.com/Aaron-M1/Skills2Market/issues) that says only "I have a security report", with no details.

One student looks after this project, so there is no promised reply time and no reward. Fixes go into the newest version only.

Problems in Claude Code itself go to [Anthropic](https://code.claude.com/docs/en/legal-and-compliance#security-vulnerability-reporting).

## What to know before you use it

- **Strangers write the job postings, and Claude reads them.** A posting could contain hidden instructions meant to mislead it, so the app
  limits what Claude can do while it writes your documents:
  - It can read files only in the app's data folder.
  - It can change files only in the folder of the application it is working on. Your profile, your saved experience, your other
    applications and the app's own rules are out of its reach.
  - The only programs it can start are LaTeX, the app's own check tools and a few harmless commands that show files or basic facts about
    the PC. The tools always run from the program's folder, for the one application being made.
  - LaTeX accepts only a list of ordinary text commands and what your templates use. It works on a copy in a temporary folder with your
    template's layout file, and if it opens a file from anywhere else, the result is thrown away.

  These limits come partly from Claude Code's permission rules and partly from the app, and the app's tests try to get around its part.
  No such list is ever complete, so please report a way through.
- **What the limits don't stop.** Claude can open web pages, so a hostile posting could still try to send out what is in your profile. It
  could also get something untrue into a document. The app looks for new names and numbers in the reviewer's changes that your facts don't back up, but it can't
  catch everything, such as a name in small letters. Pick jobs from companies you recognize, and read every document before you send it.
- **Files you add are read with fewer powers.** Claude can't run commands, open web pages or change files in that step. You approve each fact before it is saved.
- **Only download the app from** `github.com/Aaron-M1/Skills2Market`.
- **Never share your data folder.** It holds your resume and contact details.
