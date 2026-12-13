## What was wrong?

<!-- The bug, the bad output, or the missing capability. -->

## What does this change?

<!-- One or two sentences. -->

## How is it tested?

<!-- Name the test, or paste the command and result. -->

```
python3 -m unittest discover -s tests -v
```

## Checklist

- [ ] Python 3.9 compatible (no `match`, no `str.removeprefix`)
- [ ] Standard library only, or an optional import that fails clearly
- [ ] New behaviour has a test (fixture added under `tests/fixtures/` if needed)
- [ ] No copyrighted book text, GPL dictionary data, or downloaded EPUBs added
- [ ] README / CONTRIBUTING updated if behaviour or setup changed
