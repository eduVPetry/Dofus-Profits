# Dofus Profits: codebase audit

Audited on 2026-12-10, at commit `0070202`. Solved findings were removed on 2026-12-10, and again on 2026-12-20 at commit `13bdf8e`, the one tagged v1.0.0 (CI-01 and DEP-02). That day only the open findings and the checks of section E were gone over: the code written since was not audited. The findings left keep their IDs (such as AUT-01), so the numbers have gaps.

## A. Executive summary

| Aspect | Assessment |
|---|---|
| Overall health | **Good**: no Critical or High findings open |
| Architecture | Mature for its size; layers are clean and enforced by a test |
| Reliability | Good; the one crash found in reading prices is gone |
| Security | Good for a local program; no remotely exploitable flaw found |
| Data integrity | Strong: safe files, and the package keeps the player's data out of its own folder |
| Test quality | Strong; weakest on real desktops and OCR errors |
| Production readiness | **Ready to distribute**: v1.0.0 is published, built from its tag for both systems, and the maintainer tried its packages on computers without Python or Tesseract |

The High finding, **CI-01** (CI was blocked by GitHub billing), is solved: the tests run on Linux and Windows again, and passed on both at `13bdf8e`. So is **DEP-02** (nothing said when a pinned package was vulnerable): `pip-audit` checks the pins every day (`.github/workflows/audit.yml`).

## B. Architecture

```
views (PySide6) → controllers → services (OCR, input, API, ntfy) → models (pricing, files, config)
        each layer imports only the layers below it (tests/test_layers.py)
```

- The structure fits the project, so I recommend no rewrite. All price writes during an update happen in one worker thread, and the window is locked meanwhile.
- **Brief vs. code:** the terminal interface was removed in PRs #99–101. "Options 1, 4, 5" are now **Update prices…** and **Reread selected prices**.
- **Weak spots:** `AllProfessions` and `ItemBooks` inherit file-backed classes without being file-backed.

## C. Findings by severity

"Reproduced" means I ran it; "by reading" means I traced the code. Fixes are backward-compatible unless noted.

### Low

Confidence is High unless noted.

| ID | Where | Problem and consequence | Fix | Regression test |
|---|---|---|---|---|
| AUT-01 | `desktop.py`, `_x_tells_the_focus()` | The focus check on GNOME under Wayland has never run on GNOME; it refuses to send input if X names a window at the start (Medium) | Try it on GNOME: focus the game, then a native Wayland window, and compare `xprop -root _NET_ACTIVE_WINDOW` | Manual |

**Informational:** an image on the clipboard is lost when automation restores it (`automation.py`, `Session.start()` and `close()`).

**Checked and ruled out:** two windows opening after 30 s (the lock held at 35 s), and live recipes using unknown ingredients.

## D. Findings by subsystem

| Subsystem | Findings |
|---|---|
| Automation / OCR | AUT-01 |
| Security | None open |
| Dependencies | None open |
| Packaging / CI | None open |

## E. Tests and static analysis

Run on 2026-12-20 at commit `13bdf8e`, except `mutmut`, from the audit at `0070202`: it does not cover the code added since, such as `app/services/image.py`.

| Check | Result | Details |
|---|---|---|
| `pytest` | ✅ Pass | 1680 passed, 2 skipped, 99.39% coverage (`desktop.py` is excluded) |
| `ruff check` | ✅ Pass | |
| `ruff format --check` | ✅ Pass | 154 files |
| `mypy --platform linux` | ✅ Pass | 130 files |
| `mypy --platform win32` | ✅ Pass | 130 files, run on Linux |
| `deptry` | ✅ Pass | 71 files |
| `scripts/check_stubs.py` | ✅ Pass | 31 modules; the Windows half runs in CI |
| `mutmut` (scratch copy) | ✅ Ran | 992 deliberate bugs in the critical code: 943 caught (95%), 49 missed |
| `pip-audit` | ✅ Pass | No known vulnerability in the 101 pinned versions; run after `13bdf8e`, when it was added |
| Windows tests | ✅ Pass | In CI, at `13bdf8e` |
| Real game session, GNOME | ❌ Not run | Would send real input, and not available |
| The Linux package | ✅ Pass | v1.0.0, tried by the maintainer on a computer without Python or Tesseract; prices and settings survived replacing the folder |
| The Windows package | ✅ Pass | The same |

For the audit itself, I also ran `gh` queries, downloaded the public API data, and ran scratch probes.

## F. Risk assessment

| Risk | Level | Why |
|---|---|---|
| Data integrity | Low | Atomic, validated writes; verified restore |
| Financial correctness | Low | Sound arithmetic, and prices that lost digits are refused; a wrong digit in a first price can still pass |
| Automation safety | Low on KDE and Windows; untested on GNOME | AUT-01; other Wayland desktops send no input |
| Cross-platform | **Medium** | The tests pass on both systems, reading prices was tried in the game on both, and the v1.0.0 packages were tried on computers without Python; GNOME and X11 are untried with the game |
| User experience | Low | Unexpected errors and warnings now show in the window |
| Maintainability | Low | Clean, typed, documented |

## G. Roadmap

| Priority | Findings | Benefit | Size | Depends on | Regression risk |
|---|---|---|---|---|---|
| **P1** | AUT-01 | Polish | S–M | – | Low |

## H. What's good
- **Honest prices:** an unknown price is never treated as zero, and tax is integer arithmetic rounded up.
- **Safe files:** atomic writes, strict validation, and damaged files never overwritten.
- **Cautious reading:** the opened item's title must match exactly before a price is saved.
- **Central safety check:** it runs before every click and key, and stops if KWin tracking fails.
- **Meaningful tests:** real-capture replay, strict typing for both systems, and checks that texts are translated.
- **Performance:** ranking all professions takes about 0.15 s.

## I. Final verdict

1. **Well-architected?** Yes.
2. **Separation of concerns?** Yes, and it's enforced.
3. **Pricing trustworthy?** Yes, though a digit read as another one can pass in the first price of an item nothing can be checked against.
4. **Persistence safe enough?** Yes.
5. **Automation safe enough?** On KDE and Windows, yes. GNOME still needs a real test (AUT-01); other Wayland desktops send no input.
6. **Cross-platform reliable?** Mostly: the tests pass on Linux and Windows. GNOME and X11 are untried with the game.
7. **Tests meaningful?** Yes, though they can't show that real desktops or OCR behave.
8. **Distribution blockers?** None: v1.0.0 is published, and its packages were tried on both systems.
9. **Top improvements?** AUT-01.
10. **Don't change:** the layers, JSON storage, exact title matching, "unknown is not zero", and the single worker thread. Don't add a database or plugin system.

**Overall:** a well-built, carefully tested personal tool. Its main risks are where it meets the outside world (OCR and desktops).
