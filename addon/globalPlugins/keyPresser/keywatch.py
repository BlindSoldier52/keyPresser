import ctypes
import threading
from ctypes import wintypes

from logHandler import log

from . import keymap
from . import sendinput

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_QUIT = 0x0012
PM_NOREMOVE = 0x0000
LLKHF_EXTENDED = 0x01
VK_ESCAPE = 0x1B
HOOK_START_TIMEOUT = 2.0
HOOK_STOP_TIMEOUT = 1.0

LRESULT = ctypes.c_ssize_t
ULONG_PTR = wintypes.WPARAM


class KBDLLHOOKSTRUCT(ctypes.Structure):
	_fields_ = (
		("vkCode", wintypes.DWORD),
		("scanCode", wintypes.DWORD),
		("flags", wintypes.DWORD),
		("time", wintypes.DWORD),
		("dwExtraInfo", ULONG_PTR),
	)


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
user32.GetMessageW.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = (
	ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT
)
user32.PeekMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short
kernel32.GetCurrentThreadId.argtypes = ()
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

MODIFIER_VKS = frozenset(keymap.GENERIC_MODIFIERS)


class KeyboardHook:

	def __init__(self, handler):
		self._handler = handler
		self._thread = None
		self._threadId = 0
		self._ready = threading.Event()
		self._procedure = HOOKPROC(self._callback)
		self.installed = False

	def start(self):
		if self._thread is not None:
			return self.installed
		self._ready.clear()
		self._thread = threading.Thread(target=self._loop, daemon=True)
		self._thread.name = "keyPresserKeyboard"
		self._thread.start()
		self._ready.wait(HOOK_START_TIMEOUT)
		return self.installed

	def stop(self):
		thread = self._thread
		if thread is None:
			return
		self._thread = None
		if self._threadId:
			user32.PostThreadMessageW(self._threadId, WM_QUIT, 0, 0)
		if thread is not threading.current_thread() and thread.is_alive():
			thread.join(HOOK_STOP_TIMEOUT)

	def _loop(self):
		message = wintypes.MSG()
		user32.PeekMessageW(ctypes.byref(message), None, 0, 0, PM_NOREMOVE)
		self._threadId = kernel32.GetCurrentThreadId()
		hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._procedure, kernel32.GetModuleHandleW(None), 0)
		self.installed = bool(hook)
		self._ready.set()
		if not hook:
			log.error("Key Presser could not watch the keyboard, Windows error %d" % ctypes.get_last_error())
			self._threadId = 0
			return
		try:
			while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
				pass
		finally:
			user32.UnhookWindowsHookEx(hook)
			self.installed = False
			self._threadId = 0

	def _callback(self, code, wParam, lParam):
		swallow = False
		if code >= 0:
			try:
				data = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
				if data.dwExtraInfo != sendinput.SIGNATURE:
					down = wParam in (WM_KEYDOWN, WM_SYSKEYDOWN)
					extended = bool(data.flags & LLKHF_EXTENDED)
					swallow = bool(self._handler(data.vkCode, extended, down, data.time))
			except Exception:
				log.exception("Key Presser could not handle a key")
		if swallow:
			return 1
		return user32.CallNextHookEx(None, code, wParam, lParam)


def heldKeys():
	return {vk for vk in range(1, 255) if user32.GetAsyncKeyState(vk) & 0x8000}


class KeyPressWatcher:

	def __init__(self, onPress, nvdaModifiers):
		self._onPress = onPress
		self._nvdaModifiers = frozenset(nvdaModifiers)
		self._nvdaModifierVks = frozenset(vk for vk, extended in self._nvdaModifiers)
		self._held = set()
		self._nvdaHeld = set()
		self._hook = KeyboardHook(self._handle)

	def start(self):
		self._held = heldKeys()
		self._nvdaHeld = self._held & self._nvdaModifierVks
		return self._hook.start()

	def stop(self):
		self._hook.stop()

	def _handle(self, vk, extended, down, timestamp):
		if not down:
			self._held.discard(vk)
			self._nvdaHeld.discard(vk)
			return False
		if vk in self._held:
			return False
		self._held.add(vk)
		if (vk, extended) in self._nvdaModifiers:
			self._nvdaHeld.add(vk)
			return False
		if self._nvdaHeld or vk in MODIFIER_VKS:
			return False
		self._onPress()
		return False


class KeyRecorder:

	def __init__(self, onStep, onFinish, recordPauses):
		self._onStep = onStep
		self._onFinish = onFinish
		self._recordPauses = recordPauses
		self._pressed = set()
		self._swallowed = set()
		self._modifiers = {}
		self._lastTime = None
		self._finished = False
		self._hook = KeyboardHook(self._handle)

	def start(self):
		return self._hook.start()

	def stop(self):
		self._finished = True
		self._hook.stop()

	def _handle(self, vk, extended, down, timestamp):
		if down:
			return self._handleDown(vk, timestamp)
		self._pressed.discard(vk)
		if vk in self._modifiers:
			used, pressedAt = self._modifiers.pop(vk)
			if not used and not self._finished:
				self._emit(keymap.GENERIC_MODIFIERS[vk], pressedAt)
		if vk in self._swallowed:
			self._swallowed.discard(vk)
			return True
		return False

	def _handleDown(self, vk, timestamp):
		self._swallowed.add(vk)
		if self._finished or vk in self._pressed:
			return True
		self._pressed.add(vk)
		if vk == VK_ESCAPE and not self._modifiers:
			self._finished = True
			self._onFinish()
			return True
		if vk in keymap.GENERIC_MODIFIERS:
			self._modifiers[vk] = (False, timestamp)
			return True
		names = [keymap.GENERIC_MODIFIERS[key] for key in self._modifiers]
		for key, (used, pressedAt) in list(self._modifiers.items()):
			self._modifiers[key] = (True, pressedAt)
		self._emit(keymap.buildStep(names, keymap.keyName(vk)), timestamp)
		return True

	def _emit(self, step, timestamp):
		if self._recordPauses and self._lastTime is not None:
			gap = (timestamp - self._lastTime) & 0xFFFFFFFF
			if 0 < gap < 0x80000000:
				self._onStep("wait:%d" % gap)
		self._lastTime = timestamp
		self._onStep(step)
