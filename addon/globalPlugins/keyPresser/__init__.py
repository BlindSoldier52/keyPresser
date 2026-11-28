import addonHandler
import core
import globalPluginHandler
import globalVars
import gui
import ui
import wx
from scriptHandler import script

from . import sendinput
from .keymap import describeStep
from .engine import PressEngine
from .settingsgui import KeyPresserPanel, closeNotice, showNotice, showNoticeIfNeeded
from .store import getStore

try:
	addonHandler.initTranslation()
except Exception:
	pass

INTERVAL_STEP = 50
NOTICE_DELAY = 4000
PROFILE_SCRIPT_PREFIX = "script_startProfile_"


def describeDuration(seconds):
	total = int(seconds + 0.999)
	hours, rest = divmod(total, 3600)
	minutes, seconds = divmod(rest, 60)
	parts = []
	if hours:
		parts.append(_("{count} hours").format(count=hours) if hours != 1 else _("1 hour"))
	if minutes:
		parts.append(_("{count} minutes").format(count=minutes) if minutes != 1 else _("1 minute"))
	if seconds or not parts:
		parts.append(_("{count} seconds").format(count=seconds) if seconds != 1 else _("1 second"))
	return " ".join(parts)


def makeProfileScript(profileId, name):
	def script(self, gesture):
		self.toggleProfile(profileId)
	script.__name__ = PROFILE_SCRIPT_PREFIX + profileId
	script.__doc__ = _("Starts or stops the Key Presser profile {name}").format(name=name)
	script.description = script.__doc__
	return script


class GlobalPlugin(globalPluginHandler.GlobalPlugin):

	scriptCategory = _("Key Presser")

	def __init__(self):
		super().__init__()
		self.store = getStore()
		self.engine = PressEngine()
		self._noticeTimer = None
		self.bindProfileScripts()
		self.store.listeners.append(self.bindProfileScripts)
		if KeyPresserPanel not in gui.settingsDialogs.NVDASettingsDialog.categoryClasses:
			gui.settingsDialogs.NVDASettingsDialog.categoryClasses.append(KeyPresserPanel)
		if not self.store.warningAccepted:
			self._noticeTimer = core.callLater(NOTICE_DELAY, self._openNotice)

	def _openNotice(self):
		self._noticeTimer = None
		wx.CallAfter(showNoticeIfNeeded)

	def _cancelNotice(self):
		if self._noticeTimer is None:
			return
		try:
			self._noticeTimer.Stop()
		except Exception:
			pass
		self._noticeTimer = None

	def bindProfileScripts(self):
		cls = type(self)
		for name in [name for name in cls.__dict__ if name.startswith(PROFILE_SCRIPT_PREFIX)]:
			delattr(cls, name)
		for profile in self.store.profiles:
			setattr(cls, PROFILE_SCRIPT_PREFIX + profile["id"], makeProfileScript(profile["id"], profile["name"]))

	def toggleProfile(self, profileId):
		index, profile = self.store.findProfile(profileId)
		if profile is None:
			ui.message(_("This profile no longer exists"))
			return
		if self.engine.running:
			sameProfile = self.engine.profileId == profileId
			self.engine.stop()
			if sameProfile:
				return
		if self.store.activeProfileIndex != index:
			self.store.activeProfileIndex = index
			self.store.save()
		self._start(profile)

	def _start(self, profile):
		try:
			self.engine.start(profile)
		except ValueError as error:
			ui.message(_("Cannot start: {reason}").format(reason=str(error)))

	def terminate(self):
		self._cancelNotice()
		closeNotice()
		try:
			self.store.listeners.remove(self.bindProfileScripts)
		except ValueError:
			pass
		self.engine.terminate()
		try:
			gui.settingsDialogs.NVDASettingsDialog.categoryClasses.remove(KeyPresserPanel)
		except ValueError:
			pass
		super().terminate()

	def openSettings(self):
		popup = getattr(gui.mainFrame, "popupSettingsDialog", None) or gui.mainFrame._popupSettingsDialog
		popup(gui.settingsDialogs.NVDASettingsDialog, KeyPresserPanel)

	@script(
		description=_("Opens the Key Presser settings"),
		gesture="kb:NVDA+y",
	)
	def script_openSettings(self, gesture):
		wx.CallAfter(self.openSettings)

	@script(
		description=_("Stops the Key Presser immediately"),
		gesture="kb:NVDA+z",
	)
	def script_stop(self, gesture):
		if not self.engine.stop():
			ui.message(_("Key presser is not running"))

	@script(
		description=_("Starts or stops the Key Presser with the active profile"),
		gesture="kb:NVDA+j",
	)
	def script_toggle(self, gesture):
		if self.engine.running:
			self.engine.stop()
			return
		self._start(self.store.activeProfile)

	@script(
		description=_("Pauses or resumes the Key Presser, keeping the action count and the time limit"),
		gesture="kb:NVDA+shift+j",
	)
	def script_togglePause(self, gesture):
		if self.engine.togglePause() is None:
			ui.message(_("Key presser is not running"))

	@script(
		description=_("Switches to the next Key Presser profile"),
		gesture="kb:NVDA+alt+z",
	)
	def script_nextProfile(self, gesture):
		if self.engine.running:
			ui.message(_("Stop the key presser before switching profiles"))
			return
		profile = self.store.selectNextProfile()
		ui.message(_("Profile {name}, every {interval} milliseconds").format(
			name=profile["name"], interval=profile["intervalMs"]
		))

	@script(description=_("Reports the Key Presser status"))
	def script_reportStatus(self, gesture):
		profile = self.store.activeProfile
		if self.engine.running:
			ui.message(self._runningStatus())
			return
		ui.message(_("Stopped, profile {name}, every {interval} milliseconds").format(
			name=profile["name"], interval=profile["intervalMs"]
		))

	def _runningStatus(self):
		engine = self.engine
		startsIn = engine.startsIn
		if startsIn is not None:
			state = _("Waiting to start, {time} left").format(time=describeDuration(startsIn))
		elif engine.held:
			state = _("Paused")
		elif engine.paused:
			state = _("Paused, waiting for the target program")
		else:
			state = _("Running")
		parts = [state, _("profile {name}").format(name=engine.profileName)]
		if engine.mode == "hold":
			parts.append(_("holding {key}").format(key=describeStep(engine.holdKey)))
		else:
			parts.append(_("every {interval} milliseconds").format(interval=engine.interval))
			parts.append(_("{count} actions sent").format(count=engine.count))
		actions = engine.remainingActions
		if actions is not None:
			parts.append(_("{count} actions left").format(count=actions))
		seconds = engine.remainingSeconds
		if seconds is not None:
			parts.append(_("{time} left").format(time=describeDuration(seconds)))
		return ", ".join(parts)

	@script(description=_("Increases the interval of the active profile"))
	def script_increaseInterval(self, gesture):
		self._changeInterval(INTERVAL_STEP)

	@script(description=_("Decreases the interval of the active profile"))
	def script_decreaseInterval(self, gesture):
		self._changeInterval(-INTERVAL_STEP)

	def _targetProfile(self):
		if self.engine.running:
			for profile in self.store.profiles:
				if profile["name"] == self.engine.profileName:
					return profile
		return self.store.activeProfile

	def _changeInterval(self, delta):
		profile = self._targetProfile()
		value = max(1, min(3600000, profile["intervalMs"] + delta))
		profile["intervalMs"] = value
		self.store.save()
		self.engine.setInterval(value)
		ui.message(_("{interval} milliseconds").format(interval=value))

	def _setAppFilter(self, value):
		profile = self._targetProfile()
		profile["appFilter"] = value
		self.store.save()
		self.engine.setAppFilter(value)

	@script(description=_("Locks the active profile to the program that is currently in the foreground"))
	def script_captureApplication(self, gesture):
		executable = sendinput.getForegroundExecutable()
		if not executable:
			ui.message(_("The foreground program could not be identified"))
			return
		self._setAppFilter(executable)
		ui.message(_("Restricted to {program}").format(program=executable))

	@script(description=_("Removes the program restriction from the active profile"))
	def script_clearApplication(self, gesture):
		self._setAppFilter("")
		ui.message(_("The program restriction has been removed"))

	@script(description=_("Saves the current mouse position in the active profile, so its clicks land there"))
	def script_saveMousePosition(self, gesture):
		position = sendinput.getMousePosition()
		if position is None:
			ui.message(_("The mouse position could not be read"))
			return
		profile = self._targetProfile()
		profile["mouseX"], profile["mouseY"] = position
		profile["mouseTarget"] = "position"
		self.store.save()
		ui.message(_("Mouse position {x}, {y} saved in the profile {name}").format(
			x=position[0], y=position[1], name=profile["name"]
		))

	@script(description=_("Shows the Key Presser warning"))
	def script_showNotice(self, gesture):
		wx.CallAfter(showNotice)


if globalVars.appArgs.secure:
	GlobalPlugin = globalPluginHandler.GlobalPlugin
