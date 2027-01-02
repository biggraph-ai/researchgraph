# KEL benchmark

KEL is a small engineering language with one text for each meaning record (`kgec/kel.py`). This benchmark tests both halves of the claim: correct records and texts go around the loop unchanged, and everything outside the language is refused for the right reason.

Run it offline in about 30 seconds. It uses no model and no network.

```
python benchmarks/kel/run.py            # print the results
python -m kgec.kel render benchmarks/kel/lexicon.json record.json
python -m kgec.kel parse  benchmarks/kel/lexicon.json text.txt
```

| File | Holds |
|---|---|
| `accept.json` | 24 documents (58 statements) in six areas. The record and the text were both written by hand |
| `reject.json` | 80 cases, each one change to an accepted document, with the reason it must be refused. 60 change the text and 20 change the record |
| `lexicon.json` | The words these documents may use |
| `grammar.bnf` | The grammar, read by `run.py` to count derivations without using the parser |
| `results.json` | The last recorded run |

`run.py` also renders every valid clause over a small lexicon whose terms overlap, tries lexicons drawn without care, makes every single-field change to the 24 records, and damages correct texts at random.

What the results do not show:

- The same author wrote the language, the compiler and the cases, so the gold scores show that they agree, not how KEL does on other people's documents.
- The round trip cannot find a wrong extraction. All 673 valid changed records go around the loop as well as the originals do. They differ in the text, so a person can see them.
- KEL says little of what a paper says. In a sample of 60 sentences from four papers, one reader (a language model) found 4 that KEL could state in full.
