# Dofus Profits: codebase audit

Audited on 2026-12-10, at commit `0070202`. A report only: no fix is applied here. Finding IDs (such as PRC-01) are used throughout.

> **Incident during the audit.** Two probe scripts skipped the test isolation and overwrote files in the real `config/` and `data/`. All were restored, and match their pre-audit hashes; no price file was touched. See TST-01 and DATA-01.

## A. Executive summary

| Aspect | Assessment |
|---|---|
| Overall health | **Good**: no Critical findings, 3 High |
| Architecture | Mature for its size; layers are clean and enforced by a test |
| Reliability | Good, though a misplaced item window can abort a whole update (OCR-01) |
| Security | Good for a local program; no remotely exploitable flaw found |
| Data integrity | Strong per file; weak on restoring and on data location |
| Test quality | Strong; weakest on real desktops and OCR errors |
| Production readiness | Fine for personal use; **not ready to distribute** |

The three High findings:
1. **CI-01:** CI is blocked by GitHub billing, so current `main` has never run on Windows.
2. **PRC-01:** the OCR safeguards accept prices that are wrong by 100–1000×.
3. **AUT-01:** on Wayland without KDE, automation can't be stopped reliably, and the program says it can.

## B. Architecture

```
views (PySide6) → controllers → services (OCR, input, API, ntfy) → models (pricing, files, config)
        each layer imports only the layers below it (tests/test_layers.py)
```

- The structure fits the project, so I recommend no rewrite. All price writes during an update happen in one worker thread, and the window is locked meanwhile.
- **Brief vs. code:** the terminal interface was removed in PRs #99–101. "Options 1, 4, 5" are now **Update prices…** and **Reread selected prices**.
- **Weak spots:** `AllProfessions` and `ItemBooks` inherit file-backed classes without being file-backed. The default data folder is the source folder.

## C. Findings by severity

"Reproduced" means I ran it; "by reading" means I traced the code. Fixes are backward-compatible unless noted.

### High

**CI-01: CI isn't running, and merges don't wait for it**
- **Confidence / category:** High (reproduced) · CI
- **Where:** GitHub run 48578271330; `.claude/skills/deploy/SKILL.md` §5
- **Problem:** GitHub refuses to start jobs ("account payments have failed or your spending limit needs to be increased"). All nine runs since PR #98 failed. The deploy skill merges without waiting, which contradicts CONTRIBUTING.
- **Scenario and consequence:** PRs #99–101 removed the CLI and changed the update loop, and were merged with no Windows test run. A Windows-only break would reach players unseen.
- **Fix:** resolve billing, rerun CI on `main`, and make the skill wait for checks. Branch protection isn't available on your current plan.
- **Regression test:** a green Windows run on `main`.

**PRC-01: wrong OCR prices can be saved as valid**
- **Confidence / category:** High that the rules accept them (reproduced); frequency in practice unknown · financial correctness
- **Where:** `app/services/market_reading.py:108-121, 160-165`
- **Problem:** the digit-loss guard only covers unit prices below 10, and the cheapest lot wins even when other lots contradict it.
- **Scenario:**

| What OCR read | Saved price | Should be |
|---|---|---|
| Lot ×1 as 17 (really 17,000), lot ×10 as 160,000 | 17 | about 16,000 |
| Equipment 17.500 as 17 | 17 | 17,500 |
| Lot ×10 misread as ×100 | 50 | about 480 |

- **Consequence:** craft costs and profit rankings are wrong with no warning. README says failed readings are never saved.
- **Fix:** mark a reading suspicious if the cheapest lot is far below the next one, if a lot size repeats, or if the price differs hugely from the saved one. Large real price moves would then need typing.
- **Regression test:** the three rows above must return `SUSPICIOUS`.

**AUT-01: no dependable stop on Wayland without KDE**
- **Confidence / category:** Medium (by reading; not run on GNOME) · automation safety
- **Where:** `desktop.py:164-195`, `automation.py:45-47, 239-245`, `window.py:1061-1075`
- **Problem:** focus is unknown, so it's never checked. The pointer is unknown, so the mouse corner never fires. F8 is watched through X, which can't see keys typed in native Wayland windows. The consent dialog still promises both F8 and the corner.
- **Scenario and consequence:** another window takes focus, and clicks, Ctrl+A and Ctrl+V go into it, which could replace a document's contents. My probe, with unknown focus and another window active, sent the whole sequence. **Stop** only acts before the next item.
- **Fix:** on GNOME, take the focus from X, which is stale on KDE but reportedly cleared elsewhere when a native Wayland window has the focus. Wherever the focus still isn't known, refuse and fall back to typing.
  - **Self-check:** each automation session starts while this program has the focus, so X must then report no window. If it names one, X can't be trusted and nothing is sent. This needs Qt to run natively on Wayland.
  - **Game by its process:** ask X (XRes extension) which process owns the window, and use the title only when that's unknown. This also covers most of AUT-08.
  - **F8 and the corner:** X sees F8 while the game has the focus, and losing the focus stops the run. The corner still can't work there, so stop promising it, and drop the consent dialog on Wayland.
  - **Compatibility:** other Wayland desktops, and KDE when KWin doesn't answer, lose automation instead of running unchecked.
- **Still to check:** GNOME itself. Focus the game, then a native Wayland window, and compare `xprop -root _NET_ACTIVE_WINDOW`.
- **Regression test:** Wayland with unknown focus sends no input; on GNOME, X naming a window at the start sends no input, and losing the focus stops the run.

### Medium

**OCR-01: an item window near the top of the screen aborts the update**
- **Confidence / category:** High for the crash (reproduced); Medium for how often · OCR
- **Where:** `market_screen.py:130-158`
- **Problem:** alternative title positions can have a negative `y`. The crop is empty and OpenCV raises an error.
- **Scenario and consequence:** the first price row is about 180 px from the top and the plain title doesn't match. The whole update ends instead of one item failing.
- **Fix:** skip title cells outside the image.
- **Regression test:** rows at y=160–180 give `NOT_FOUND`.

**AUT-02: clicks don't check the pointer is still on target**
- **Confidence / category:** High (reproduced) · automation safety
- **Where:** `auto.py:202-206, 290-292, 313-315`
- **Scenario and consequence:** you move the mouse during the 0.33–0.5 s pause, and the click lands where you moved it. In the probe it landed at (1595, 5) instead of near (649, 222). On a second monitor it clicks another program.
- **Fix:** abort if the pointer has moved away from the target.
- **Regression test:** move the fake mouse during the pause and expect no click.

**AUT-03: on Wayland with a French keyboard, Ctrl+A becomes Ctrl+Q**
- **Confidence / category:** High for the key mapping; effect in the game not tested · automation
- **Where:** `uinput_input.py:35, 65-71`
- **Problem:** it sends physical key positions, and on AZERTY the "A" position is "Q".
- **Consequence:** an unintended shortcut reaches the game, and searches after the first append instead of replacing. The title check prevents wrong prices.
- **Fix:** choose the key from the active layout, or clear the field without Ctrl+A.
- **Regression test:** key codes under an AZERTY layout.

**DEP-01: missing tkinter breaks automation on Linux**
- **Confidence / category:** High (import exit reproduced) · dependencies
- **Where:** `auto.py:151`; mouseinfo `__init__.py:280`
- **Problem:** pyautogui, used only for the screen size, imports mouseinfo. That calls `sys.exit` without tkinter, and `except Exception` doesn't catch it.
- **Consequence:** updates end with "interrupted by an error" and no cause. README doesn't list tkinter.
- **Fix:** remove pyautogui, which also removes the need for `overrides.txt`. Keep the Windows DPI-awareness call it makes.
- **Regression test:** `problems()` with tkinter blocked.

**DATA-01: backups have no restore path**
- **Confidence / category:** High (by reading) · persistence
- **Where:** `scripts/backup_data.py`, `path_utils.py:22-30`
- **Problem:** error messages say to restore from a backup, but there's no script or instructions. The header of `state.yaml` says it can be deleted safely, yet it holds your servers, thresholds and blacklists.
- **Consequence:** recovery is manual. The audit's own incident could be undone only because a copy had been made.
- **Fix:** add a verified restore script and correct that header.
- **Regression test:** back up, damage, restore, compare hashes.

### Low

Confidence is High unless noted.

| ID | Where | Problem and consequence | Fix | Regression test |
|---|---|---|---|---|
| PRC-02 | `market_reading.py:121` | Unit price 1.4 is saved as 1, so cheap ingredients look cheaper and profit higher (reproduced) | Round buy prices up | 1.4 → 2 |
| UPD-02 | `updates.py:442-485` | Stopping mid-market skips copying prices already read to the ingredient prices (by reading; my probe was inconclusive) | Copy in a `finally` | Abort after one read |
| GUI-01 | `price_dialogs.py:199-206, 248-252` | After a failed save, retrying the same text does nothing and closing loses it (reproduced) | Set `handled` only on success | Fail, then retry |
| GUI-02 | `window.py:922-932` | Saves run on the UI thread: 0.75–1 s for 3,169 items in RAM, slower on disk | Save in one batch | Count writes |
| GUI-03 | `game_api.py:85-108` | The window can't close during a download, and long server `Retry-After` waits are honoured | Cap the wait | Fake 429 |
| CFG-01 | `config.py:366-367`; `recipes.py` | Some hand-edited values crash with `TypeError`; server names from `config.yaml` can point outside the data folder (reproduced) | Validate them | Bad values give a clear error |
| NET-01 | `game_api.py:97-99`, `notifier.py:38` | Redirects may downgrade to HTTP, against SECURITY.md (by reading) | Refuse non-HTTPS redirects | Redirect to `http://` |
| AUT-04 | `desktop.py:180-195` | If F8 can't be watched, the warning may never show (Medium) | Wait for the listener to start | Listener fails |
| AUT-05 | `kwin_focus.py:132, 202` | A KWin script left by a crash is never unloaded | Constant plugin name | Crash, then restart |
| AUT-06 | `auto.py:136-179` | Screen size is cached, so clicks drift after a resolution change | Re-read per session | Change size |
| AUT-07 | `auto.py:341, 363, 387`; `clipboard.py:49, 55` | No timeout on Tesseract or xclip | Add timeouts | Hanging fake |
| AUT-08 | `desktop.py:137-161` | On X11, any window titled "Dofus" counts as the game (documented) | Check the process | Browser window titled "Dofus" |
| I18N-01 | `names.py:17-20` | œ and ß are dropped, so "oeuf" doesn't find "Œuf" (143 French, 366 German names) | Map to oe/ss | Search "oeuf" |
| TST-01 | `conftest.py:33-44` | Real data is protected only by a fixture, and the guard detects damage afterwards. The audit's probes bypassed it | Set the data folder at import time | Subprocess check |
| TST-02 | tests of `profession.py`, `pricing.py`, `numbers.py` | Mutation testing found gaps (listed after this table) | Add the tests | The tests listed |
| DEP-02 | `constraints.txt`, `ci.yml` | No hashes; actions pinned by tag | Dependabot, hashes, SHAs | n/a |
| DOC-01 | `README.md:91, 272, 304`; `bug_report.yml:31`; `price_book.py:9` | Still describe two windows and menu options | Update | Text search |
| DEAD-01 | `profession.py:112, 387`; `config.py:116` | Unused `add_recipe`, `owner`, `current_server` | Delete | Existing tests |

**TST-02: deliberate bugs the tests missed.** The other misses were reworded messages, or had little or no effect. None was in the OCR price rules, but those tests confirm the rules as written, which PRC-01 finds too lenient.

| Where | Deliberate bug the tests missed | Test to add |
|---|---|---|
| `profession.py`, `ingredients()` | Stops at the first repeated ingredient, so the rest never get updated. Fix this one first | Two recipes sharing an ingredient, each with others |
| `pricing.py`, `value_item()` | Loses the sell price of an item with missing ingredients | The sell price of an incomplete item |
| `profession.py`, `bought_rows()` | Leaves out ingredients exactly at the first or last level | Ingredients at both limits |
| `numbers.py`, `parse_price()` | Refuses a typed price of 1 | Type `1` |

**Informational:** an image on the clipboard is lost when automation restores it (`automation.py:198-200`).

**Checked and ruled out:** two windows opening after 30 s (the lock held at 35 s), and live recipes using unknown ingredients.

## D. Findings by subsystem

| Subsystem | Findings |
|---|---|
| Domain logic | PRC-01, PRC-02, UPD-02 |
| Persistence | DATA-01, CFG-01 |
| Automation / OCR | AUT-01, AUT-02, AUT-03, AUT-06, AUT-07, OCR-01 |
| OS integration | AUT-04, AUT-05, AUT-08 |
| GUI | GUI-01, GUI-02, GUI-03 |
| API | GUI-03, NET-01 |
| Security | NET-01, CFG-01, DEP-02 |
| i18n | I18N-01; all 333 texts translated in 4 languages |
| Testing | TST-01, TST-02 |
| Dependencies | DEP-01, DEP-02, DEAD-01 |
| Packaging / CI | CI-01; only a packaging proof exists |
| Documentation | DOC-01 |

## E. Tests and static analysis

| Check | Result | Details |
|---|---|---|
| `pytest` | ✅ Pass | 1053 passed, 1 skipped, 99.08% coverage (`desktop.py` is excluded) |
| `ruff check` | ✅ Pass | |
| `ruff format --check` | ✅ Pass | 107 files |
| `mypy --platform linux` | ✅ Pass | 97 files |
| `mypy --platform win32` | ✅ Pass | 97 files, run on Linux |
| `deptry` | ✅ Pass | 54 files |
| `scripts/check_stubs.py` | ✅ Pass | 31 modules, Linux half only |
| `mutmut` (scratch copy) | ✅ Ran | 992 deliberate bugs in the critical code: 943 caught (95%), 49 missed (TST-02) |
| `pip-audit` | ❌ Not run | Blocked by this session's permission rules |
| Windows tests | ❌ Not run | No Windows machine; CI blocked |
| Real game session, GNOME, PyInstaller | ❌ Not run | Would send real input, not available, and not attempted |

I also ran `gh` queries, downloaded the public API data, and ran scratch probes.

## F. Risk assessment

| Risk | Level | Why |
|---|---|---|
| Data integrity | Low–Medium | Atomic, validated writes; weak recovery |
| Financial correctness | **Medium–High** | Sound arithmetic, but PRC-01 feeds it wrong prices |
| Automation safety | Low on KDE and Windows, **High** on other Wayland | AUT-01 |
| Cross-platform | **Medium–High** | Windows currently untested |
| User experience | Low–Medium | Some errors give no cause |
| Maintainability | Low | Clean, typed, documented |

## G. Roadmap

| Priority | Findings | Benefit | Size | Depends on | Regression risk |
|---|---|---|---|---|---|
| **P0** | CI-01 | Windows tested again | S | Billing | None |
| **P0** | AUT-01 | No input to other windows | S | – | Other Wayland desktops lose automation; GNOME needs a manual test |
| **P0** | PRC-01 | Trustworthy prices | M | – | More prices to type |
| **P1** | AUT-02 | No stray clicks | S | – | False aborts if too strict |
| **P1** | OCR-01 | One item can't end an update | S | – | Low |
| **P1** | DATA-01, TST-01 | Recoverable, protected data | M | – | Low |
| **P2** | DEP-01 | Simpler install | S | CI-01 | Windows DPI scaling |
| **P2** | AUT-03, AUT-04, AUT-05, AUT-06, AUT-07 | Sturdier automation | M | AUT-01 | Medium; needs manual tests |
| **P2** | PRC-02, UPD-02, GUI-01, GUI-03, CFG-01, NET-01 | Correct edge cases | M | – | Low |
| **P3** | Everything else | Polish | S–M | – | Low |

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
3. **Pricing trustworthy?** The calculations are; the OCR input isn't fully, until PRC-01.
4. **Persistence safe enough?** Yes for saving; recovery needs DATA-01.
5. **Automation safe enough?** On KDE and Windows, yes with AUT-02 fixed. On other Wayland desktops, no.
6. **Cross-platform reliable?** Not proven while CI is down.
7. **Tests meaningful?** Yes, though they can't show that real desktops or OCR behave.
8. **Distribution blockers?** CI-01, PRC-01, AUT-01, DEP-01, plus a real package and a per-user data folder.
9. **Top five improvements?** CI-01, PRC-01, AUT-01, AUT-02, DATA-01.
10. **Don't change:** the layers, JSON storage, exact title matching, "unknown is not zero", and the single worker thread. Don't add a database or plugin system.

**Overall:** a well-built, carefully tested personal tool. Its main risks are where it meets the outside world (OCR, desktops and CI), and all three P0 fixes are small or medium.
