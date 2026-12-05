# HARU Korean intent v2 — actual CPU experiment

Fixed new synthetic corpus: 80 human-authored template families, 544 rows (384 train / 64 validation / 96 test), four intents balanced, split-specific entity vocabulary. Normalized exact template and entity overlap checks pass. Semantic independence and representativeness are not established. No previous held-out set used for training. All three models train on identical 384 rows. MLP 541,252 parameters, 30 epochs, seed 42. Character TF-IDF logistic regression, combined character/Jamo/word TF-IDF logistic regression, and hashed character MLP. No external API calls.

| Model | Validation correct | Test correct | Test macro F1 | Cancel recall | All-correct test families |
|---|---:|---:|---:|---:|---:|
| Character logistic | 55/64 | 85/96 | .8743 | 13/24 | 14/16 |
| Hybrid logistic | 53/64 | 80/96 | .8048 | 8/24 | 13/16 |
| MLP | 57/64 | 84/96 | .8601 | 12/24 | 13/16 |

MLP did not exceed character baseline on held-out data. MLP chosen by validation accuracy alone would be 84/96 on test. 7 of 24 cancel requests predicted create (character baseline 6/24). No execution or permission use. Unlike v1, this is intent-only on a different dataset, so accuracy is not a directly comparable improvement. Next experiment: collect distinct cancellation/creation/negation/quoted intent contrast families, train only with new train families, freeze a new test set; no tuning on this test. No production changes.

Run from this directory: `OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 python -c 'import experiment; experiment.main()'`, then `python -m unittest -v`. Python dependencies torch, numpy, scikit-learn, joblib. Use the import-based command to preserve the Jamo preprocessing callable's module path in joblib. Only load artifacts from trusted sources. Predictions and report included. 7/7 tests passed including artifact reload and report reconstruction.
