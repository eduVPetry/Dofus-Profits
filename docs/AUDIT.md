# Dofus Profits: codebase audit

Audited on 2026-12-10, at commit `0070202`. Solved findings were removed on 2026-12-10, and again on 2026-12-20 at commit `13bdf8e`, the one tagged v1.0.0 (CI-01). That day only the open findings and the checks of section E were gone over: the code written since was not audited. The findings left keep their IDs (such as AUT-01), so the numbers have gaps.

## A. Executive summary

| Aspect | Assessment |
|---|---|
| Overall health | **Good**: no Critical or High findings open |
| Architecture | Mature for its size; layers are clean and enforced by a test |
| Reliability | Good; the one crash found in reading prices is gone |
| Security | Good for a local program; no remotely exploitable flaw found |
| Data integrity | Strong: safe files, and the package keeps the player's data out of its own folder |
| Test quality | Strong; weakest on real desktops and OCR errors |
| Production readiness | **Nearly ready to distribute**: v1.0.0 is built from its tag for both systems and waits as a draft; its packages still have to be tried on a computer without Python |

The High finding, **CI-01** (CI was blocked by GitHub billing), is solved: the tests run on Linux and Windows again, and passed on both at `13bdf8e`.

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
| DEP-02 | `constraints.txt`, `ci.yml` | `scripts/check_updates.py` lists newer versions once a week, before a push, but nothing says when a pinned version is vulnerable: Dependabot alerts are on, but GitHub's dependency graph shows the packages without the versions pinned | Dependabot updates, or `pip-audit` in CI | n/a |

**Informational:** an image on the clipboard is lost when automation restores it (`automation.py`, `Session.start()` and `close()`).

**Checked and ruled out:** two windows opening after 30 s (the lock held at 35 s), and live recipes using unknown ingredients.

## D. Findings by subsystem

| Subsystem | Findings |
|---|---|
| Automation / OCR | AUT-01 |
| Security | DEP-02 |
| Dependencies | DEP-02 |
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
| `pip-audit` | ❌ Not run | Blocked by this session's permission rules |
| Windows tests | ✅ Pass | In CI, at `13bdf8e` |
| Real game session, GNOME | ❌ Not run | Would send real input, and not available |
| The Linux package | ❌ Not tried | v1.0.0 built and signed by the release workflow; waits for a try (`ROADMAP.md`) |
| The Windows package | ❌ Not tried | The same |

For the audit itself, I also ran `gh` queries, downloaded the public API data, and ran scratch probes.

## F. Risk assessment

| Risk | Level | Why |
|---|---|---|
| Data integrity | Low | Atomic, validated writes; verified restore |
| Financial correctness | Low | Sound arithmetic, and prices that lost digits are refused; a wrong digit in a first price can still pass |
| Automation safety | Low on KDE and Windows; untested on GNOME | AUT-01; other Wayland desktops send no input |
| Cross-platform | **Medium** | The tests pass on both systems, and reading prices was tried in the game on both; the v1.0.0 packages are still to be tried |
| User experience | Low | Unexpected errors and warnings now show in the window |
| Maintainability | Low | Clean, typed, documented |

## G. Roadmap

| Priority | Findings | Benefit | Size | Depends on | Regression risk |
|---|---|---|---|---|---|
| **P1** | AUT-01, DEP-02 | Polish | S–M | – | Low |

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
8. **Distribution blockers?** Trying the v1.0.0 packages on a computer without Python, on both systems (`ROADMAP.md`).
9. **Top improvements?** That try, then AUT-01 and DEP-02.
10. **Don't change:** the layers, JSON storage, exact title matching, "unknown is not zero", and the single worker thread. Don't add a database or plugin system.

**Overall:** a well-built, carefully tested personal tool. Its main risks are where it meets the outside world (OCR and desktops).
