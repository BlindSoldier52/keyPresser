import copy
import datetime
import random
import threading
import time

import config
import queueHandler
import tones
import ui
from logHandler import log

from . import keymap
from . import sendinput
from .keywatch import KeyPressWatcher

SPEECH_KEYS = ("speakTypedCharacters", "speakTypedWords", "speakCommandKeys")

SPIN_MARGIN = 0.002
APP_CHECK_CACHE = 0.2
THREAD_JOIN_TIMEOUT = 0.5
PAUSE_POLL = 0.05
HOLD_POLL = 0.1
APP_WAIT_POLL = 0.25
PROCESS_CHECK_INTERVAL = 1.0
SCHEDULE_COUNTDOWN = 5
VK_INSERT = 0x2D
VK_CAPITAL = 0x14
NVDA_MODIFIER_CANDIDATES = ((VK_INSERT, False), (VK_INSERT, True), (VK_CAPITAL, False))


def waitUntil(event, deadline):
	while True:
		remaining = deadline - time.perf_counter()
		if remaining <= 0:
			return event.is_set()
		if remaining > SPIN_MARGIN:
			if event.wait(remaining - SPIN_MARGIN):
				return True
			continue
		if event.is_set():
			return True
		time.sleep(0)


def waitFor(event, seconds):
	if seconds <= 0:
		return event.is_set()
	return waitUntil(event, time.perf_counter() + seconds)


def parseClock(text):
	message = "The start time must be written as hours and minutes, for example 14:30."
	parts = text.strip().split(":")
	if len(parts) != 2:
		raise ValueError(message)
	try:
		hour, minute = int(parts[0]), int(parts[1])
	except ValueError:
		raise ValueError(message)
	if not (0 <= hour < 24 and 0 <= minute < 60):
		raise ValueError(message)
	return hour, minute


def nextClockTime(text):
	hour, minute = parseClock(text)
	now = datetime.datetime.now()
	target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
	if target <= now:
		target += datetime.timedelta(days=1)
	return time.mktime(target.timetuple())


def targetNames(profile):
	names = []
	for candidate in profile["appFilter"].split(";"):
		candidate = candidate.strip().lower()
		if not candidate:
			continue
		if not candidate.endswith(".exe"):
			candidate += ".exe"
		names.append(candidate)
	return names


def nvdaModifierKeys():
	try:
		import keyboardHandler
		keys = {key for key in NVDA_MODIFIER_CANDIDATES if keyboardHandler.isNVDAModifierKey(*key)}
	except Exception:
		log.exception("Key Presser could not read the NVDA modifier keys")
		keys = set(NVDA_MODIFIER_CANDIDATES)
	return keys


def navigatorCenter():
	import api
	try:
		obj = api.getNavigatorObject()
		location = obj.location if obj else None
	except Exception:
		location = None
	if not location:
		raise ValueError("The navigator object has no position on the screen.")
	left, top, width, height = location
	return left + width // 2, top + height // 2


class Run:

	def __init__(self, profile):
		self.profile = profile
		self.stop = threading.Event()
		self.interrupt = threading.Event()
		self.held = False
		self.pausedAt = 0.0
		self.deadline = None
		self.startAt = None
		self.started = False
		self.waitingForApp = False
		self.clickPoint = None

	def halt(self):
		self.stop.set()
		self.interrupt.set()


class PressEngine:

	def __init__(self):
		self._thread = None
		self._run = None
		self._running = False
		self._savedSpeech = None
		self._count = 0
		self._lastReason = ""
		self._nvdaModifiers = set()

	@property
	def _profile(self):
		return self._run.profile if self._run else None

	@property
	def running(self):
		return self._running

	@property
	def count(self):
		return self._count

	@property
	def profileName(self):
		return self._profile["name"] if self._profile else ""

	@property
	def profileId(self):
		return self._profile.get("id", "") if self._profile else ""

	@property
	def mode(self):
		return self._profile["mode"] if self._profile else ""

	@property
	def holdKey(self):
		return self._profile["holdKey"] if self._profile else ""

	@property
	def paused(self):
		return self._running and self._run.waitingForApp

	@property
	def held(self):
		return self._running and self._run.held

	@property
	def startsIn(self):
		if not self._running or self._run.started:
			return None
		if self._run.startAt is None:
			return None
		return max(0.0, self._run.startAt - time.time())

	@property
	def interval(self):
		return self._profile["intervalMs"] if self._profile else 0

	@property
	def remainingActions(self):
		if not self._profile or self._profile["mode"] == "hold" or self._profile["repetitions"] <= 0:
			return None
		return max(0, self._profile["repetitions"] - self._count)

	@property
	def remainingSeconds(self):
		if not self._profile or self._profile["maxRuntimeSec"] <= 0:
			return None
		run = self._run
		if run.deadline is None:
			return float(self._profile["maxRuntimeSec"])
		now = run.pausedAt if run.held else time.perf_counter()
		return max(0.0, run.deadline - now)

	def collectPlan(self, profile):
		plan = []
		for sequence in profile["sequences"]:
			if not sequence.get("enabled", True):
				continue
			steps = keymap.parseSpec(sequence["steps"])
			plan.append((steps, max(1, sequence.get("repeat", 1)), max(1, sequence.get("every", 1))))
		if not plan:
			raise ValueError("No sequence is ticked to run.")
		return plan

	def _prepare(self, profile):
		if profile["mode"] == "keys":
			return self.collectPlan(profile)
		if profile["mode"] == "hold":
			return keymap.parseChord(profile["holdKey"])
		return None

	def validate(self, profile):
		self._prepare(profile)
		if profile["startMode"] == "time":
			parseClock(profile["startTime"])
		return True

	def _startTime(self, profile):
		if profile["startMode"] == "time":
			return nextClockTime(profile["startTime"])
		if profile["startMode"] == "minutes":
			return time.time() + profile["startMinutes"] * 60
		return None

	def _clickPoint(self, profile):
		if profile["mode"] != "mouse":
			return None
		if profile["mouseTarget"] == "position":
			return profile["mouseX"], profile["mouseY"]
		if profile["mouseTarget"] == "navigator":
			return navigatorCenter()
		return None

	def start(self, profile):
		if self._running:
			return False
		prepared = self._prepare(profile)
		startAt = self._startTime(profile)
		clickPoint = self._clickPoint(profile)
		if profile["userKeyAction"] != "none":
			self._nvdaModifiers = nvdaModifierKeys()
		if self._run is not None:
			self._run.halt()
		self._joinThread()
		run = Run(copy.deepcopy(profile))
		run.startAt = startAt
		run.clickPoint = clickPoint
		self._run = run
		self._count = 0
		self._lastReason = ""
		self._running = True
		self._muteSpeech(run.profile)
		sendinput.beginHighResolutionTimers()
		if run.profile["beep"]:
			tones.beep(660, 60)
		if startAt is None:
			self._message("Key presser activated, profile %s." % run.profile["name"], force=True)
		else:
			self._message("Key presser activated, profile %s, it will start at %s." % (
				run.profile["name"], time.strftime("%H:%M", time.localtime(startAt))
			), force=True)
		self._thread = threading.Thread(target=self._work, args=(run, prepared), daemon=True)
		self._thread.name = "keyPresser"
		self._thread.start()
		return True

	def stop(self, announce=True, cause=None):
		if not self._running:
			return False
		self._running = False
		self._run.halt()
		self._joinThread()
		self._finalize()
		if announce:
			if self._profile and self._profile["beep"]:
				tones.beep(330, 90)
			if cause:
				self._message("Key presser stopped %s, %d actions sent." % (cause, self._count), force=True)
			else:
				self._message("Key presser stopped after %d actions." % self._count, force=True)
		return True

	def togglePause(self):
		if not self._running:
			return None
		if self._run.held:
			self._resume(self._run)
			return False
		self._pause(self._run)
		return True

	def _pause(self, run, cause=None):
		run.pausedAt = time.perf_counter()
		run.held = True
		run.interrupt.set()
		if run.profile["beep"]:
			tones.beep(280, 60)
		if cause:
			self._message("Paused %s, %d actions sent." % (cause, self._count), force=True)
		else:
			self._message("Paused, %d actions sent." % self._count, force=True)

	def _resume(self, run):
		if run.deadline is not None:
			run.deadline += time.perf_counter() - run.pausedAt
		if not run.stop.is_set():
			run.interrupt.clear()
		run.held = False
		if run.profile["beep"]:
			tones.beep(720, 60)
		self._message("Resumed.", force=True)

	def setInterval(self, milliseconds):
		if self._profile is not None:
			self._profile["intervalMs"] = milliseconds

	def setAppFilter(self, value):
		if self._profile is not None:
			self._profile["appFilter"] = value

	def toggle(self, profile):
		if self._running:
			self.stop()
			return False
		self.start(profile)
		return True

	def terminate(self):
		self._running = False
		if self._run is not None:
			self._run.halt()
		self._joinThread()
		self._finalize()

	def _joinThread(self):
		thread = self._thread
		if thread is None or thread is threading.current_thread():
			return
		self._thread = None
		if thread.is_alive():
			thread.join(THREAD_JOIN_TIMEOUT)

	def _finalize(self):
		sendinput.endHighResolutionTimers()
		self._restoreSpeech()

	def _muteSpeech(self, profile):
		if not profile["muteTypedCharacters"]:
			return
		try:
			self._savedSpeech = {key: config.conf["keyboard"][key] for key in SPEECH_KEYS}
			self._silenceSpeech()
		except Exception:
			log.exception("Key Presser could not silence the typed character announcements")
			self._savedSpeech = None
			return
		self._watchConfigSave(True)

	def _silenceSpeech(self):
		for key in SPEECH_KEYS:
			config.conf["keyboard"][key] = False

	def _writeSavedSpeech(self):
		for key, value in self._savedSpeech.items():
			config.conf["keyboard"][key] = value

	def _watchConfigSave(self, enable):
		for name, handler in (("pre_configSave", self._beforeConfigSave), ("post_configSave", self._afterConfigSave)):
			point = getattr(config, name, None)
			if point is None:
				continue
			try:
				if enable:
					point.register(handler)
				else:
					point.unregister(handler)
			except Exception:
				log.exception("Key Presser could not watch the configuration saves")

	def _beforeConfigSave(self):
		if not self._savedSpeech:
			return
		try:
			self._writeSavedSpeech()
		except Exception:
			log.exception("Key Presser could not restore the typed character announcements before saving")

	def _afterConfigSave(self):
		if not self._savedSpeech:
			return
		try:
			self._silenceSpeech()
		except Exception:
			log.exception("Key Presser could not silence the typed character announcements after saving")

	def _restoreSpeech(self):
		if not self._savedSpeech:
			return
		self._watchConfigSave(False)
		try:
			self._writeSavedSpeech()
		except Exception:
			log.exception("Key Presser could not restore the typed character announcements")
		self._savedSpeech = None

	def _message(self, text, force=False):
		if not force and self._profile and not self._profile["speak"]:
			return
		queueHandler.queueFunction(queueHandler.eventQueue, ui.message, text)

	def _appAllowed(self, names):
		if not names:
			return True
		current = sendinput.getForegroundExecutable(APP_CHECK_CACHE).lower()
		return bool(current) and current in names

	def _waitForClock(self, target, stop):
		while True:
			remaining = target - time.time()
			if remaining <= 0:
				return not stop.is_set()
			if stop.wait(min(remaining, 1.0)):
				return False

	def _waitStart(self, profile, run):
		stop = run.stop
		if run.startAt is not None:
			lead = SCHEDULE_COUNTDOWN if profile["countdown"] else 0
			if not self._waitForClock(run.startAt - lead, stop):
				return False
			delay = max(0.0, run.startAt - time.time())
		else:
			delay = profile["startDelayMs"] / 1000.0
		if delay <= 0:
			return not stop.is_set()
		if profile["countdown"] and delay >= 1:
			remaining = int(delay)
			fraction = delay - remaining
			while remaining > 0:
				self._message("%d" % remaining)
				if profile["beep"]:
					tones.beep(880, 40)
				if stop.wait(1.0):
					return False
				remaining -= 1
			if fraction > 0 and waitFor(stop, fraction):
				return False
		elif stop.wait(delay):
			return False
		return not stop.is_set()

	def _performOnce(self, run, plan):
		profile = run.profile
		interrupt = run.interrupt
		hold = profile["holdMs"] / 1000.0
		sleep = lambda seconds: waitFor(interrupt, seconds)
		if profile["mode"] == "mouse":
			if run.clickPoint is not None:
				sendinput.moveMouse(*run.clickPoint)
			sendinput.sendMouse(profile["mouseButton"], hold, sleep)
			return
		useScancode = profile["sendMethod"] == "scancode"
		steps = []
		for sequenceSteps, repeat, every in plan:
			if self._count % every == 0:
				for _ in range(repeat):
					steps.extend(sequenceSteps)
		stepDelay = max(profile["stepDelayMs"] / 1000.0, hold)
		lastIndex = len(steps) - 1
		for index, step in enumerate(steps):
			if interrupt.is_set():
				return
			self._sendStep(step, profile, hold, useScancode, interrupt)
			if index < lastIndex and stepDelay > 0:
				waitFor(interrupt, stepDelay)

	def _sendStep(self, step, profile, hold, useScancode, interrupt):
		kind, payload = step
		if kind == "random":
			self._sendStep(random.choice(payload), profile, hold, useScancode, interrupt)
			return
		if kind == "wait":
			waitFor(interrupt, payload / 1000.0)
			return
		sleep = lambda seconds: waitFor(interrupt, seconds)
		if kind == "text":
			sendinput.sendText(payload, profile["typingDelayMs"] / 1000.0, interrupt.is_set, sleep)
			return
		sendinput.sendChord(payload, hold, useScancode, sleep)

	def _holdDown(self, run, chord):
		useScancode = run.profile["sendMethod"] == "scancode"

		def keepHolding(seconds):
			while not run.interrupt.is_set():
				if run.deadline is not None and time.perf_counter() >= run.deadline:
					return
				if not self._appAllowed(targetNames(run.profile)):
					return
				if run.interrupt.wait(HOLD_POLL):
					return

		sendinput.sendChord(chord, 0.0, useScancode, keepHolding)

	def _blockedReason(self, code):
		if code == sendinput.ERROR_ACCESS_DENIED:
			return ("stopped, the target program refuses input from NVDA, "
				"it probably runs as administrator while NVDA does not")
		return "stopped, Windows refused the input"

	def _nextInterval(self, profile):
		interval = profile["intervalMs"] / 1000.0
		jitter = profile["jitterMs"] / 1000.0
		if jitter > 0:
			interval += random.uniform(-jitter, jitter)
		return max(0.0, interval)

	def _watchKeys(self, run):
		if run.profile["userKeyAction"] not in ("pause", "stop"):
			return None
		notify = lambda: queueHandler.queueFunction(queueHandler.eventQueue, self._userKeyPressed, run)
		watcher = KeyPressWatcher(notify, self._nvdaModifiers)
		if watcher.start():
			return watcher
		watcher.stop()
		self._message("The keyboard could not be watched, so your own key presses will not stop the presser.", force=True)
		return None

	def _userKeyPressed(self, run):
		if run is not self._run or not self._running:
			return
		if run.profile["userKeyAction"] == "stop":
			self.stop(cause="because you pressed a key")
		elif not run.held:
			self._pause(run, "because you pressed a key")

	def _work(self, run, prepared):
		reason = None
		watcher = None
		try:
			if not self._waitStart(run.profile, run):
				return
			run.started = True
			if run.profile["beep"]:
				tones.beep(1000, 60)
			self._message("Running.")
			if run.profile["maxRuntimeSec"] > 0:
				run.deadline = time.perf_counter() + run.profile["maxRuntimeSec"]
				if run.held:
					run.pausedAt = time.perf_counter()
			watcher = self._watchKeys(run)
			reason = self._loop(run, prepared)
		except sendinput.InputBlockedError as error:
			log.error("Key Presser could not send input, Windows error %d" % error.code)
			reason = self._blockedReason(error.code)
		except Exception:
			log.exception("Key Presser stopped because of an error")
			reason = "stopped because of an error"
		finally:
			if watcher is not None:
				watcher.stop()
		if reason is None:
			return
		queueHandler.queueFunction(queueHandler.eventQueue, self._completed, reason, run)

	def _waitForProgram(self, run, names, lastCheck):
		profile = run.profile
		if not run.waitingForApp:
			run.waitingForApp = True
			lastCheck = None
			if profile["beep"]:
				tones.beep(280, 60)
			self._message("Paused, waiting for the target application.")
		if profile["stopWhenClosed"] and names:
			now = time.perf_counter()
			if lastCheck is None or now - lastCheck >= PROCESS_CHECK_INTERVAL:
				lastCheck = now
				running = sendinput.getRunningExecutables()
				if running is not None and not any(name in running for name in names):
					return "stopped, the target program is no longer running", lastCheck
		run.interrupt.wait(APP_WAIT_POLL)
		return None, lastCheck

	def _loop(self, run, prepared):
		profile = run.profile
		stop = run.stop
		interrupt = run.interrupt
		nextTime = time.perf_counter()
		lastCheck = None
		while not stop.is_set():
			if run.held:
				if stop.wait(PAUSE_POLL):
					break
				nextTime = time.perf_counter()
				continue
			if run.deadline is not None and time.perf_counter() >= run.deadline:
				return "stopped, the time limit was reached"
			names = targetNames(profile)
			if not self._appAllowed(names):
				reason, lastCheck = self._waitForProgram(run, names, lastCheck)
				if reason:
					return reason
				nextTime = time.perf_counter()
				continue
			if run.waitingForApp:
				run.waitingForApp = False
				if profile["beep"]:
					tones.beep(720, 60)
				self._message("Resumed.")
			if profile["mode"] == "hold":
				self._holdDown(run, prepared)
				continue
			self._performOnce(run, prepared)
			if stop.is_set():
				break
			if interrupt.is_set():
				continue
			self._count += 1
			announceEvery = profile["announceProgress"]
			if announceEvery > 0 and self._count % announceEvery == 0:
				self._message("%d" % self._count)
			if profile["repetitions"] > 0 and self._count >= profile["repetitions"]:
				return "stopped, all repetitions were completed"
			now = time.perf_counter()
			nextTime = max(nextTime + self._nextInterval(profile), now + profile["holdMs"] / 1000.0)
			if nextTime <= now:
				nextTime = now
				time.sleep(0)
				continue
			waitUntil(interrupt, nextTime)
		return None

	def _completed(self, reason, run):
		if run is not self._run or not self._running:
			return
		self._running = False
		run.halt()
		self._lastReason = reason
		self._finalize()
		if self._profile and self._profile["beep"]:
			tones.beep(440, 90)
		self._message("Key presser %s, %d actions sent." % (reason, self._count), force=True)
