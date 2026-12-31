# Helping out

Thank you for wanting to help. The two most useful things are:

- **[Report a bug](https://github.com/Aaron-M1/Skills2Market/issues).** Say what you did, what you expected and what happened. Look for an existing report first.
- **[Send feedback](https://docs.google.com/forms/d/e/1FAIpQLSf1cDVt-uKEhbN5EISsYrxiVjrVs4EzRQ8d_LXSHt45ssGJQA/viewform).** It is short and optional.

**Bug reports are public.** Never include your resume, cover letter, contact details or files from your data folder. Look at every
screenshot and error message before you post it. File paths often contain your name.

For a security problem, follow [SECURITY.md](SECURITY.md) instead.

## Code changes

This project doesn't take code from other people for now. One student looks after it and can't review changes properly. Pull
requests are closed with a short thank-you, however good they are. If you found a fix, describe it in a bug report.

You are welcome to make your own version under the [license](LICENSE).

## Running the tests

For anyone changing their own copy, in the app's folder:

```powershell
python -m pip install -r requirements.txt pytest
$env:QT_QPA_PLATFORM = "offscreen"
python -m pytest -q
```

The tests use made-up people and a temporary folder. They don't use Claude or the internet. The few that need LaTeX are skipped when
it isn't installed.

To take the README's pictures again, run `python docs/take_screenshots.py` and look at each one before you use it.
