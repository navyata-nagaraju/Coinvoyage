# Contributing to Coinvoyage

Thank you for helping. You don't need to be an expert. Many useful changes are a few lines of YAML.

## Set up

```bash
git clone https://github.com/<you>/coinvoyage.git
cd coinvoyage
pip install -r requirements.txt
python -m pytest -q          # all tests should pass, no API key needed
python -m coinvoyage demo && python -m coinvoyage serve --db demo.db
```

## Easy first changes

**Add shop names.** Open `coinvoyage/templates/merchants_uk.yaml`, or create `merchants_<country>.yaml`, and add lower-case words under the right category. Then add a few examples to `eval/data/categories.csv` and run `python eval/run_eval.py categorise` to check you didn't break anything.

**Add your bank.** Export a statement as CSV, remove personal details, and try it on the Add page. If it isn't read correctly, add the column names to the lists at the top of `coinvoyage/importers/bank_csv.py`. Add a small test to `tests/test_core.py` with a two-line example.

**Add a template.** Copy `coinvoyage/templates/international_student.yaml`, change the name, currencies, categories and budgets, and it appears on the setup screen.

## Changing prompts

Never edit a prompt in place. Copy it to a new version, for example `extract_v3.txt`, then run
`python eval/run_eval.py extract --prompt v2` and `--prompt v3` and include both results in your pull request.

## Rules

- Never commit real personal data. Use made-up examples.
- Keep code readable for beginners. Short functions, clear names, a comment that says why.
- Every pull request runs the tests automatically.
