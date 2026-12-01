# Key Presser changelog

This file lists what changed in the add-on, with the newest changes first.

## 1. Version 1.11, 1 December 2026

- Fast pressing works in games again: When the interval was shorter than the hold time, the presser pressed the key again the moment it let it go. Ordinary windows such as edit boxes still received every press, but games that check the keyboard once per frame saw the key as held down all the time, so they reacted to it only once. The key now stays up for at least as long as it was held down, both between rounds and between the steps of a sequence. This means the fastest rate is one press every two hold times, so with a hold of 30 milliseconds you get about 16 presses a second. If you need it faster and the game still reacts, lower the hold time.

## 2. Version 1.1, 28 November 2026

Your profiles and settings from earlier versions are kept as they are, and a profile behaves exactly as before until you change one of the new options. If you are coming from 1.0, the changes listed under 1.03 below are included too.

### 2.1 New features

- Pause and resume: NVDA+shift+j pauses the presser and resumes it. Unlike stopping, a pause keeps the action count and the time left before the time limit, so the run carries on from where it was. The pause takes effect at once, even in the middle of a sequence.
- Holding a key down: The new mode "Hold a key down until stopped" keeps one key or combination pressed for the whole run, for example W to walk or Shift+W to run. The key is let go when you pause or stop, and when you switch away from the target program.
- Stopping or pausing when you press a key: A new option under Limits and feedback can pause or stop the presser as soon as you press a key yourself. It tells your keys apart from its own, and it ignores commands that use the NVDA key.
- A command for each profile: Every profile now has its own command under Key Presser in Input gestures, so you can give the Attack profile a gesture and start it directly. The command follows the profile when you rename it.
- Recording a sequence: The new Record button captures the keys you press, and optionally the pauses between them, and adds them as steps.
- Repeats for each sequence: Each sequence can run several times in every round, or only once every so many rounds.
- Clicking at a position: The mouse mode can first move the mouse to a saved position or to the NVDA navigator object. A new command saves the current mouse position in the active profile.
- Stopping when the program closes: With the program restriction set, a new tick box stops the presser once none of the listed programs is running, instead of waiting forever.
- Scheduled start: A profile can start at a set time of day or after a number of minutes, instead of after the short delay.

## 3. Version 1.03, 28 November 2026

### 3.1 New features

- Export and import of profiles: The settings have two new buttons next to the profile list. Export to file saves the selected profile in a file, and Import from file adds the profiles from such a file to your list, so you can keep backups or share profiles with other people. A profile whose name already exists gets a number after its name, and imported profiles are kept once you press OK or Apply. Import also reads the add-on's own `settings.json`.
- More detail in the status report: While the presser runs, the status command now also tells you whether it is paused and waiting for the target program, the current interval, how many actions are left until the repetition limit, and how much time is left until the time limit. The last two are only mentioned when that limit is set.

### 3.2 Fixes

- Silenced announcements saved for good: If NVDA saved its configuration while the presser was running with "Silence typed character and command key announcements" ticked, for example when you pressed NVDA+Control+C or when NVDA saved on exit, the typed character and command key announcements were saved as off. The add-on now puts your own values back just before NVDA saves and silences them again right after, so only your real settings reach the disk.
- Lock and unlock while running: The commands that lock a profile to the foreground program or remove that lock used to change only the saved profile, so a run that was already going ignored them until you restarted it. They now take effect on the running presser straight away.
- The right profile while running: If you changed the active profile in the settings while the presser was running, the interval and program lock commands changed the newly selected profile and mixed its values into the run. They now change the profile that is actually running.
- Editing Control and Windows combinations: A step typed by hand as `control+a` or `windows+d` lost its modifier when you opened it with Edit and pressed OK. The chooser now recognises those spellings and ticks the right box.
- Tabs at the end of text: A text step that ended in a tab lost the tab when it was saved. It is now kept, and in the "Type the sequence" box it is written as `\t`.
- Long pauses: Editing a pause longer than 600000 milliseconds, which can only be typed in the "Type the sequence" box, opened the edit box with a value above its own limit. The box now starts at its maximum instead.

## 4. Version 1.0, fixes from 15 November 2026

These fixes were made to 1.0 after its first build, before the version number changed.

### 4.1 The warning no longer gets in the way of NVDA Remote

The warning used to be a message box that demanded an answer. While it was open, NVDA refused to open its menu, its settings, or to exit. If the box appeared on a computer you were controlling through NVDA Remote and it did not come to the front, the session became unusable.

The warning is now an ordinary small window that does not block anything. You can leave it open and keep working, and you close it with OK or Escape. It is also only remembered as seen once you actually close it, not the moment it appears, so you cannot miss it by accident.

### 4.2 Other fixes

- Secure screens: The add-on now does nothing on the Windows logon screen and on User Account Control prompts. Before, the warning could appear there if the add-on had been copied to the system configuration.
- Settings on older NVDA: NVDA+y now opens the settings on older NVDA versions too. It used to rely on a function that only newer versions have.
- Stopping during a long hold: NVDA+z now stops the presser at once, even if a key is being held down for a long time. Before, it announced that it had stopped but the key stayed down until the hold time ran out.
- Two runs at the same time: Starting again right after stopping can no longer leave the old run pressing keys alongside the new one.
- A finished run and a new one: A run that ended by itself, for example because it reached its repetition limit, can no longer mark a newer run as stopped.
- Spaces at the end of text: A text step such as "hello " now keeps its last space when it is saved. In the "Type the sequence" box, such a space is shown as `\s`. Text steps saved by earlier builds are read exactly as before.
- Spaces around the plus sign: A combination typed with spaces, such as `ctrl + ;`, is now accepted. It used to be rejected as an unknown key.

### 4.3 Documentation

The readme was rewritten in plain language, and this changelog was added.
