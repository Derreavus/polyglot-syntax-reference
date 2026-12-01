# tests

Run everything from the repository root:

```
python -m unittest discover -s tests
```

| Folder | What it covers |
|---|---|
| `core/` | The site's architecture rules (code stays language-neutral), the data source, and the site identity. |
| `version_history/` | Version history. `test_versioning.py` holds the general rules that apply to any language; each language that has version history adds one file, such as `test_python_versioning.py` or `test_rust_versioning.py`. |
| `checkers/` | Tests that prove the per-language checkers in `scripts/check/` catch wrong data, by feeding them deliberately wrong data. |

## Running part of the suite

```
python -m unittest discover -s tests -p "test_python*.py"    # everything about one language
python -m unittest discover -s tests -p "test_identity.py"   # one file
cd tests && python -m unittest discover -s core               # one folder
cd tests && python -m unittest core.test_architecture         # one module
```

## Notes

- `support.py` holds helpers shared by several files. `add_made_up_language(data, versions=False)` builds a language that has no version history, which is how tests get one now that every real language has it. `skip_unless_toolchain(name, available, reason)` is `skipUnless` for tests that need a real toolchain, with the extra rule described below.
- Each folder is a package (it has an `__init__.py`), which is why `unittest` finds the tests inside it. A new test folder needs one too.
- Do not name a test folder after a module in `renderer/` (for example `versioning`): test discovery puts `tests/` first on the import path, so the folder would hide the renderer module and break imports.
- Some tests run a real toolchain: the Python checker on Python 3.12, which CI uses, the Rust checker on a `rustc` that knows the 2021 edition, the C# checker on the .NET SDKs and Mono's reference assemblies, and the C++ checker on all 18 compiler configurations. On a machine without the toolchain those tests are skipped, and a skipped test counts as a pass. CI sets `REQUIRE_PYTHON_TOOLCHAIN`, `REQUIRE_RUST_TOOLCHAIN`, `REQUIRE_CSHARP_TOOLCHAIN` or `REQUIRE_CPP_TOOLCHAIN` in the job that installs that toolchain. With the variable set, a missing toolchain makes the test module fail instead of skipping, so a broken install step can't hide behind a green run. `checkers/test_toolchain_requirements.py` checks the helper and checks that CI sets each variable in the right job.
