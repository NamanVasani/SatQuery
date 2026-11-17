# Invalidated for independent qualification

The initial model passed its lexical gates, but a subsequent input-identity audit found four encoded-image hashes shared between the publisher's training and evaluation archives. Preserve these predictions and metrics as a diagnostic run, not independent qualification evidence.

Correction: exclude matching training copies using image hashes only, retain every official evaluation image/reference, and repeat the same frozen architecture/hyperparameters/gates. No evaluation caption text is used for training or checkpoint selection. Prior aggregate test-score exposure is disclosed; the test cannot be described as never previously opened.

Original export artifacts are preserved in `export-artifacts/`. Original training protocol and checkpoint remain in `../vrs-caption-v1/`.
