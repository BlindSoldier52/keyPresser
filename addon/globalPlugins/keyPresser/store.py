import copy
import json
import os
import re
import uuid

import globalVars
from logHandler import log

from . import keymap

CONFIG_FOLDER = "keyPresser"
CONFIG_FILE = "settings.json"

DEFAULT_SEQUENCE = {
	"name": "Sequence 1",
	"enabled": True,
	"steps": "space",
	"repeat": 1,
	"every": 1,
}

SEQUENCE_LIMITS = {
	"repeat": (1, 1000),
	"every": (1, 100000),
}

DEFAULT_PROFILE = {
	"name": "Default",
	"mode": "keys",
	"mouseButton": "left",
	"intervalMs": 1000,
	"jitterMs": 0,
	"holdMs": 30,
	"stepDelayMs": 60,
	"typingDelayMs": 20,
	"repetitions": 0,
	"startDelayMs": 3000,
	"countdown": True,
	"maxRuntimeSec": 0,
	"sendMethod": "scancode",
	"appFilter": "",
	"beep": True,
	"speak": True,
	"muteTypedCharacters": True,
	"announceProgress": 0,
	"holdKey": "w",
	"mouseTarget": "cursor",
	"mouseX": 0,
	"mouseY": 0,
	"startMode": "delay",
	"startTime": "",
	"startMinutes": 0,
	"stopWhenClosed": False,
	"userKeyAction": "none",
}

INTEGER_FIELDS = (
	"intervalMs", "jitterMs", "holdMs", "stepDelayMs", "typingDelayMs", "repetitions",
	"startDelayMs", "maxRuntimeSec", "announceProgress", "mouseX", "mouseY", "startMinutes",
)
BOOLEAN_FIELDS = ("countdown", "beep", "speak", "muteTypedCharacters", "stopWhenClosed")
TEXT_FIELDS = (
	"name", "mode", "mouseButton", "sendMethod", "appFilter", "holdKey", "mouseTarget",
	"startMode", "startTime", "userKeyAction",
)

MODE_VALUES = ("keys", "hold", "mouse")
MOUSE_TARGET_VALUES = ("cursor", "position", "navigator")
START_MODE_VALUES = ("delay", "time", "minutes")
USER_KEY_ACTION_VALUES = ("none", "pause", "stop")
CHOICE_FIELDS = {
	"mouseTarget": MOUSE_TARGET_VALUES,
	"startMode": START_MODE_VALUES,
	"userKeyAction": USER_KEY_ACTION_VALUES,
}
PROFILE_ID_PATTERN = re.compile(r"^[0-9a-f]{8,32}$")
MOUSE_BUTTON_VALUES = ("left", "right", "middle", "x1", "x2", "wheelup", "wheeldown")
SEND_METHOD_VALUES = ("scancode", "virtual")

LIMITS = {
	"intervalMs": (1, 3600000),
	"jitterMs": (0, 600000),
	"holdMs": (0, 60000),
	"stepDelayMs": (0, 600000),
	"typingDelayMs": (0, 60000),
	"repetitions": (0, 1000000),
	"startDelayMs": (0, 600000),
	"maxRuntimeSec": (0, 86400),
	"announceProgress": (0, 1000000),
	"mouseX": (-100000, 100000),
	"mouseY": (-100000, 100000),
	"startMinutes": (0, 1440),
}


def newProfileId():
	return uuid.uuid4().hex[:16]


def limitInteger(value, low, high, default):
	try:
		value = int(value)
	except (TypeError, ValueError):
		return default
	return max(low, min(high, value))


def newProfile(name):
	profile = copy.deepcopy(DEFAULT_PROFILE)
	profile["name"] = name
	profile["id"] = newProfileId()
	profile["sequences"] = [copy.deepcopy(DEFAULT_SEQUENCE)]
	return profile


def newSequence(name, steps=None):
	sequence = copy.deepcopy(DEFAULT_SEQUENCE)
	sequence["name"] = name
	if steps is not None:
		sequence["steps"] = steps
	return sequence


def sanitizeSequences(raw, legacySteps):
	sequences = []
	items = raw.get("sequences")
	if isinstance(items, list):
		for item in items:
			if not isinstance(item, dict):
				continue
			steps = item.get("steps")
			if not isinstance(steps, str) or not steps.strip():
				continue
			name = item.get("name")
			if not isinstance(name, str) or not name.strip():
				name = "Sequence %d" % (len(sequences) + 1)
			sequence = {
				"name": name,
				"enabled": bool(item.get("enabled", True)),
				"steps": steps,
			}
			for field, (low, high) in SEQUENCE_LIMITS.items():
				sequence[field] = limitInteger(item.get(field), low, high, DEFAULT_SEQUENCE[field])
			sequences.append(sequence)
	if not sequences:
		sequences.append(newSequence("Sequence 1", legacySteps or DEFAULT_SEQUENCE["steps"]))
	return sequences


def sanitizeProfile(raw):
	profile = copy.deepcopy(DEFAULT_PROFILE)
	if not isinstance(raw, dict):
		raw = {}
	for field in TEXT_FIELDS:
		value = raw.get(field)
		if isinstance(value, str):
			profile[field] = value
	for field in BOOLEAN_FIELDS:
		value = raw.get(field)
		if isinstance(value, bool):
			profile[field] = value
	for field in INTEGER_FIELDS:
		value = raw.get(field)
		try:
			value = int(value)
		except (TypeError, ValueError):
			continue
		low, high = LIMITS[field]
		profile[field] = max(low, min(high, value))
	legacySteps = raw.get("keys")
	if not isinstance(legacySteps, str):
		legacySteps = ""
	if profile["mode"] == "text":
		profile["mode"] = "keys"
		legacy = raw.get("text")
		if isinstance(legacy, str) and legacy:
			legacySteps = keymap.buildTextStep(legacy)
	if profile["mode"] not in MODE_VALUES:
		profile["mode"] = MODE_VALUES[0]
	profile["sequences"] = sanitizeSequences(raw, legacySteps)
	if profile["sendMethod"] not in SEND_METHOD_VALUES:
		profile["sendMethod"] = SEND_METHOD_VALUES[0]
	if profile["mouseButton"] not in MOUSE_BUTTON_VALUES:
		profile["mouseButton"] = MOUSE_BUTTON_VALUES[0]
	for field, values in CHOICE_FIELDS.items():
		if profile[field] not in values:
			profile[field] = values[0]
	if not profile["holdKey"].strip():
		profile["holdKey"] = DEFAULT_PROFILE["holdKey"]
	profileId = raw.get("id")
	if isinstance(profileId, str) and PROFILE_ID_PATTERN.match(profileId):
		profile["id"] = profileId
	else:
		profile["id"] = newProfileId()
	if not profile["name"].strip():
		profile["name"] = "Default"
	return profile


class SettingsStore:

	def __init__(self):
		self.folder = os.path.join(globalVars.appArgs.configPath, CONFIG_FOLDER)
		self.path = os.path.join(self.folder, CONFIG_FILE)
		self.warningAccepted = False
		self.activeProfileIndex = 0
		self.profiles = [newProfile("Default")]
		self.listeners = []
		if not self.load():
			self.save()

	def load(self):
		try:
			with open(self.path, "r", encoding="utf-8") as source:
				data = json.load(source)
		except FileNotFoundError:
			return False
		except (OSError, ValueError):
			log.error("Key Presser could not read %s, using the defaults" % self.path, exc_info=True)
			return True
		if not isinstance(data, dict):
			return True
		self.warningAccepted = bool(data.get("warningAccepted", False))
		profiles = data.get("profiles")
		complete = True
		if isinstance(profiles, list) and profiles:
			complete = all(isinstance(item, dict) and isinstance(item.get("id"), str) for item in profiles)
			self.profiles = [sanitizeProfile(item) for item in profiles]
		if self.makeIdsUnique():
			complete = False
		self.setActiveByName(data.get("activeProfile", ""))
		return complete

	def makeIdsUnique(self):
		return assignUniqueIds(self.profiles)

	def save(self):
		data = {
			"warningAccepted": self.warningAccepted,
			"activeProfile": self.activeProfile["name"],
			"profiles": self.profiles,
		}
		temporary = self.path + ".tmp"
		try:
			os.makedirs(self.folder, exist_ok=True)
			with open(temporary, "w", encoding="utf-8") as target:
				json.dump(data, target, indent="\t")
			os.replace(temporary, self.path)
		except OSError:
			log.error("Key Presser could not save %s" % self.path, exc_info=True)
		for listener in list(self.listeners):
			try:
				listener()
			except Exception:
				log.exception("Key Presser could not apply the saved settings")

	@property
	def activeProfile(self):
		if not self.profiles:
			self.profiles = [newProfile("Default")]
		if not 0 <= self.activeProfileIndex < len(self.profiles):
			self.activeProfileIndex = 0
		return self.profiles[self.activeProfileIndex]

	@property
	def profileNames(self):
		return [profile["name"] for profile in self.profiles]

	def setActiveByName(self, name):
		for index, profile in enumerate(self.profiles):
			if profile["name"] == name:
				self.activeProfileIndex = index
				return True
		return False

	def findProfile(self, profileId):
		for index, profile in enumerate(self.profiles):
			if profile.get("id") == profileId:
				return index, profile
		return -1, None

	def selectNextProfile(self):
		if len(self.profiles) < 2:
			return self.activeProfile
		self.activeProfileIndex = (self.activeProfileIndex + 1) % len(self.profiles)
		self.save()
		return self.activeProfile

	def uniqueName(self, wanted):
		return makeUniqueName(wanted, self.profileNames)


def assignUniqueIds(profiles, taken=()):
	seen = set(taken)
	changed = False
	for profile in profiles:
		if profile.get("id") in seen or not profile.get("id"):
			profile["id"] = newProfileId()
			changed = True
		seen.add(profile["id"])
	return changed


def makeUniqueName(wanted, names):
	existing = set(names)
	if wanted not in existing:
		return wanted
	counter = 2
	while "%s %d" % (wanted, counter) in existing:
		counter += 1
	return "%s %d" % (wanted, counter)


EXPORT_FORMAT = "keyPresserProfiles"
EXPORT_VERSION = 1


def exportProfiles(path, profiles):
	data = {
		"format": EXPORT_FORMAT,
		"version": EXPORT_VERSION,
		"profiles": [copy.deepcopy(profile) for profile in profiles],
	}
	with open(path, "w", encoding="utf-8") as target:
		json.dump(data, target, indent="\t", ensure_ascii=False)


def importProfiles(path):
	with open(path, "r", encoding="utf-8-sig") as source:
		data = json.load(source)
	items = None
	if isinstance(data, dict):
		if isinstance(data.get("profiles"), list):
			items = data["profiles"]
		elif isinstance(data.get("profile"), dict):
			items = [data["profile"]]
		elif "sequences" in data or "mode" in data:
			items = [data]
	elif isinstance(data, list):
		items = data
	profiles = [sanitizeProfile(item) for item in items or () if isinstance(item, dict)]
	if not profiles:
		raise ValueError("The file does not contain any Key Presser profile.")
	return profiles


_store = None


def getStore():
	global _store
	if _store is None:
		_store = SettingsStore()
	return _store
