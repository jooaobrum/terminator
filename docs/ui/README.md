# Captures of the real tool (criterion 66)

`ubuntu/` holds captures of real runs of `terminator` on Ubuntu 24.04, made by `tools/capture_ui.py` in a
110-column terminal: the sample agent in `tests/toyproject`, with the scripted stand-in CLIs on PATH. They need no
agent session, so a stand-in is enough: the screens are the tool's own.

| Screen | Ubuntu | Windows | Needs a signed-in CLI |
| --- | --- | --- | --- |
| 01 `terminator version` | [png](ubuntu/01_version.png) | owner | no |
| 02 `terminator init` questions | [png](ubuntu/02_init_questions.png) | owner | no |
| 03 `init` done | [png](ubuntu/03_init_done.png) | owner | no |
| 04 `doctor` with problems | [png](ubuntu/04_doctor_problems.png) | owner | no |
| 05 `doctor` after setup | [png](ubuntu/05_doctor_green.png) | owner | no |
| 06 `baseline` | [png](ubuntu/06_baseline.png) | owner | no |
| 07-13 `watch`, review, `final` | owner | owner | yes: a real round |
| 14 `status --json` | [png](ubuntu/14_status_json.png) | owner | no |
| 15 `upgrade` | [png](ubuntu/15_upgrade.png) | owner | no |
| 16 `remove` | [png](ubuntu/16_remove.png) | owner | no |

Windows captures need a real console (the questions use one), so they are taken by the owner in Windows
Terminal; the screens 07-13 need a real round with a signed-in CLI (criterion 49).

To make the Ubuntu set again: `uv pip install pyte`, then `python tools/capture_ui.py docs/ui/ubuntu`.
