# Dofus Profits: codebase audit

Audited on 2026-12-10, at commit `0070202`. Solved findings were removed on 2026-12-10, last checked on 2026-12-11 at commit `189db9d` (PRC-01 and AUT-02, later that day); the others keep their IDs (such as AUT-01), so the numbers have gaps.

## A. Executive summary

| Aspect | Assessment |
|---|---|
| Overall health | **Good**: no Critical findings, 1 High |
| Architecture | Mature for its size; layers are clean and enforced by a test |
| Reliability | Good; the one crash found in reading prices is gone (OCR-01, now Low) |
| Security | Good for a local program; no remotely exploitable flaw found |
| Data integrity | Strong: safe files, and the package keeps the player's data out of its own folder |
| Test quality | Strong; weakest on real desktops and OCR errors |
| Production readiness | Fine for personal use; **not ready to distribute**: nothing is tagged, so no package is built from a tag, and the Windows one, now built (PR #123), has no recorded try on a computer without Python |

The one High finding is **CI-01:** CI is blocked by GitHub billing, so the tests of current `main` have never run on Windows.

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

### High

**CI-01: CI isn't running, and merges don't wait for it**
- **Confidence / category:** High (reproduced) · CI
- **Where:** GitHub runs 48674821273 and 48730861585 (`main` at `189db9d`); `.claude/skills/deploy/SKILL.md` §5
- **Problem:** GitHub refuses to start jobs ("account payments have failed or your spending limit needs to be increased"). Every run since PR #98 has failed. The deploy skill merges without waiting, which contradicts CONTRIBUTING.
- **Scenario and consequence:** PRs #99–101 removed the CLI and changed the update loop, and were merged with no Windows test run, and so was every PR since. A Windows-only break would reach players unseen: PR #123 fixed three in the build that no automatic check had shown, one of which stopped the packaged program from downloading the recipes.
- **Fix:** resolve billing, rerun CI on `main`, and make the skill wait for checks. Branch protection isn't available on your current plan.
- **Regression test:** a green Windows run on `main`.

### Low

Confidence is High unless noted.

| ID | Where | Problem and consequence | Fix | Regression test |
|---|---|---|---|---|
| AUT-01 | `desktop.py`, `_x_tells_the_focus()` | The focus check on GNOME under Wayland has never run on GNOME; it refuses to send input if X names a window at the start (Medium) | Try it on GNOME: focus the game, then a native Wayland window, and compare `xprop -root _NET_ACTIVE_WINDOW` | Manual |
| OCR-01 | `market_screen.py`, `title_cells()`; `image.py`, `otsu_threshold()` | Some of the places the title may be can fall above the screen. This crashed OpenCV and ended the update; without OpenCV it only divides by zero (a warning) or reads another part of the screen, and the exact title check refuses the result | Skip title cells outside the image | Cells above the screen are not read |
| DEP-02 | `constraints.txt`, `ci.yml` | Nothing proposes updates when a pinned version turns out vulnerable or old; Dependabot's update runs need GitHub Actions (CI-01) | Dependabot, once CI-01 is solved | n/a |

**Informational:** an image on the clipboard is lost when automation restores it (`automation.py`, `Session.start()` and `close()`).

**Checked and ruled out:** two windows opening after 30 s (the lock held at 35 s), and live recipes using unknown ingredients.

## D. Findings by subsystem

| Subsystem | Findings |
|---|---|
| Automation / OCR | AUT-01, OCR-01 |
| Security | DEP-02 |
| Dependencies | DEP-02 |
| Packaging / CI | CI-01 |

## E. Tests and static analysis

Run on 2026-12-11 at commit `189db9d`, except `mutmut`, from the audit at `0070202`: it does not cover the code added since, such as `app/services/image.py`.

| Check | Result | Details |
|---|---|---|
| `pytest` | ✅ Pass | 1296 passed, 1 skipped, 99.27% coverage (`desktop.py` is excluded) |
| `ruff check` | ✅ Pass | |
| `ruff format --check` | ✅ Pass | 141 files |
| `mypy --platform linux` | ✅ Pass | 115 files |
| `mypy --platform win32` | ✅ Pass | 115 files, run on Linux |
| `deptry` | ✅ Pass | 60 files |
| `scripts/check_stubs.py` | ✅ Pass | 31 modules, Linux half only |
| `mutmut` (scratch copy) | ✅ Ran | 992 deliberate bugs in the critical code: 943 caught (95%), 49 missed |
| `pip-audit` | ❌ Not run | Blocked by this session's permission rules |
| Windows tests | ❌ Not run | No Windows machine; CI blocked |
| Real game session, GNOME | ❌ Not run | Would send real input, and not available |
| The Linux package | ✅ Starts | Rebuilt on 2026-12-11 with the code of `189db9d`; only started, without a screen |
| The Windows package | ❌ Not started | Built for PR #123, by its description; not available here |

I also ran `gh` queries, downloaded the public API data, and ran scratch probes.

## F. Risk assessment

| Risk | Level | Why |
|---|---|---|
| Data integrity | Low | Atomic, validated writes; verified restore |
| Financial correctness | Low | Sound arithmetic, and prices that lost digits are refused; a wrong digit in a first price can still pass |
| Automation safety | Low on KDE and Windows; untested on GNOME | AUT-01; other Wayland desktops send no input |
| Cross-platform | **Medium–High** | The tests don't run on Windows; only the package's build has been tried there (PR #123) |
| User experience | Low | Unexpected errors and warnings now show in the window |
| Maintainability | Low | Clean, typed, documented |

## G. Roadmap

| Priority | Findings | Benefit | Size | Depends on | Regression risk |
|---|---|---|---|---|---|
| **P0** | CI-01 | The tests run on Windows again | S | Billing | None |
| **P1** | Everything else | Polish | S–M | – | Low |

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
6. **Cross-platform reliable?** Not proven while CI is down.
7. **Tests meaningful?** Yes, though they can't show that real desktops or OCR behave.
8. **Distribution blockers?** CI-01, and packages built from a tag and tried on a computer without Python, on both systems (`ROADMAP.md`).
9. **Top improvements?** CI-01.
10. **Don't change:** the layers, JSON storage, exact title matching, "unknown is not zero", and the single worker thread. Don't add a database or plugin system.

**Overall:** a well-built, carefully tested personal tool. Its main risks are where it meets the outside world (OCR, desktops and CI), and the one P0 fix, CI-01, is small.
