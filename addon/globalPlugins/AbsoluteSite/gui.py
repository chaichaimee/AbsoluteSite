# gui.py

import wx
import addonHandler
import ui
import api
from logHandler import log
import gui as nvdaGui
import os
import re
import subprocess
import winreg
import urllib.parse
import threading
import time
import ctypes
from .siteManager import SiteManager, SORT_MODES

addonHandler.initTranslation()

# One letter per Alt shortcut, shared by every dialog and context menu label in this file
SHORTCUT_KEYS = {
	"pin": "P",
	"add": "A",
	"edit": "E",
	"delete": "D",
	"addCategory": "C",
	"editCategory": "T",
	"showPin": "N",
	"openAll": "O",
}

CATEGORY_BROWSER_CHOICES = ["Default", "Brave", "Chrome", "Edge", "Firefox"]

MAXIMIZE_WATCH_EXE_NAMES = {"chrome.exe", "firefox.exe", "brave.exe", "msedge.exe"}

FALLBACK_BROWSER_PATHS = {
	"Chrome": [
		os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
		os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
		os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")
	],
	"Firefox": [
		os.path.expandvars(r"%ProgramFiles%\Mozilla Firefox\firefox.exe"),
		os.path.expandvars(r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe"),
		os.path.expandvars(r"%LOCALAPPDATA%\Mozilla Firefox\firefox.exe")
	],
	"Edge": [
		os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
		os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
		os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe")
	],
	"Brave": [
		os.path.expandvars(r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe"),
		os.path.expandvars(r"%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe"),
		os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe")
	],
	"Opera": [
		os.path.expandvars(r"%ProgramFiles%\Opera\launcher.exe"),
		os.path.expandvars(r"%ProgramFiles(x86)%\Opera\launcher.exe"),
		os.path.expandvars(r"%LOCALAPPDATA%\Programs\Opera\launcher.exe")
	],
	"Vivaldi": [
		os.path.expandvars(r"%ProgramFiles%\Vivaldi\Application\vivaldi.exe"),
		os.path.expandvars(r"%ProgramFiles(x86)%\Vivaldi\Application\vivaldi.exe"),
		os.path.expandvars(r"%LOCALAPPDATA%\Vivaldi\Application\vivaldi.exe")
	]
}

def get_installed_browsers():
	browsers = []
	found_paths = set()

	reg_keys = {
		"Chrome": r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
		"Firefox": r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe",
		"Edge": r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe",
		"Brave": r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\brave.exe",
		"Opera": r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\opera.exe",
		"Vivaldi": r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\vivaldi.exe",
	}

	alt_reg_keys = {
		"Opera": r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\launcher.exe"
	}

	def query_registry(key_path):
		for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
			try:
				with winreg.OpenKey(hive, key_path) as key:
					value, _ = winreg.QueryValueEx(key, "")
					if value and os.path.isfile(value):
						return value
			except FileNotFoundError:
				continue
		return None

	for browser_name, key in reg_keys.items():
		path = query_registry(key)
		if path and path not in found_paths:
			browsers.append((browser_name, path))
			found_paths.add(path)

	for browser_name, key in alt_reg_keys.items():
		if any(b[0] == browser_name for b in browsers):
			continue
		path = query_registry(key)
		if path and path not in found_paths:
			browsers.append((browser_name, path))
			found_paths.add(path)

	for browser_name, paths in FALLBACK_BROWSER_PATHS.items():
		if any(b[0] == browser_name for b in browsers):
			continue
		for path in paths:
			if os.path.isfile(path) and path not in found_paths:
				browsers.append((browser_name, path))
				found_paths.add(path)
				break

	desired_order = ["Chrome", "Firefox", "Edge", "Brave", "Opera", "Vivaldi"]
	browser_dict = dict(browsers)
	ordered = []
	for name in desired_order:
		if name in browser_dict:
			ordered.append((name, browser_dict[name]))
	return ordered

def get_default_browser():
	"""Return (browser_name, executable_path) of the system default browser."""
	try:
		with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
							r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice") as key:
			progid, _ = winreg.QueryValueEx(key, "Progid")
		if progid:
			with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{progid}\\shell\\open\\command") as cmd_key:
				command, _ = winreg.QueryValueEx(cmd_key, "")
			path = command.strip().split('"')[1] if '"' in command else command.split()[0]
			name = os.path.splitext(os.path.basename(path))[0]
			name_mapping = {
				"chrome": "Chrome",
				"firefox": "Firefox",
				"msedge": "Edge",
				"brave": "Brave",
				"opera": "Opera",
				"vivaldi": "Vivaldi",
			}
			for key_name, display in name_mapping.items():
				if key_name in name.lower():
					name = display
					break
			return name, path
	except Exception:
		pass
	browsers = get_installed_browsers()
	if browsers:
		return browsers[0]
	return "Browser", "start"

def open_with_browser(url, browser_exe):
	parsed = urllib.parse.urlparse(url)
	if parsed.scheme not in ('http', 'https', 'file'):
		ui.message(_("Unsafe URL scheme blocked."))
		return
	try:
		subprocess.Popen([browser_exe, url])
	except Exception as e:
		wx.MessageBox(_("Failed to open URL with browser: {}").format(str(e)), _("Error"), wx.OK | wx.ICON_ERROR)
		return
	expectedExeName = os.path.basename(browser_exe)
	if expectedExeName.lower() in MAXIMIZE_WATCH_EXE_NAMES:
		threading.Thread(target=_maximizeLaunchedBrowserWindow, args=(expectedExeName,), daemon=True).start()


SW_MAXIMIZE = 3


def _getProcessExeName(pid):
	PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
	processHandle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
	if not processHandle:
		return None
	try:
		nameBuffer = ctypes.create_unicode_buffer(260)
		bufferSize = ctypes.c_ulong(260)
		if ctypes.windll.kernel32.QueryFullProcessImageNameW(processHandle, 0, nameBuffer, ctypes.byref(bufferSize)):
			return os.path.basename(nameBuffer.value)
		return None
	finally:
		ctypes.windll.kernel32.CloseHandle(processHandle)


def _maximizeLaunchedBrowserWindow(expectedExeName):
	targetHwnd = None
	findDeadline = time.time() + 8
	while time.time() < findDeadline:
		foregroundHwnd = ctypes.windll.user32.GetForegroundWindow()
		if foregroundHwnd:
			try:
				foregroundPid = ctypes.c_ulong()
				ctypes.windll.user32.GetWindowThreadProcessId(foregroundHwnd, ctypes.byref(foregroundPid))
				foregroundExeName = _getProcessExeName(foregroundPid.value)
			except Exception:
				foregroundExeName = None
			if foregroundExeName and foregroundExeName.lower() == expectedExeName.lower():
				targetHwnd = foregroundHwnd
				break
		time.sleep(0.2)

	if not targetHwnd:
		return

	ctypes.windll.user32.ShowWindow(targetHwnd, SW_MAXIMIZE)

	verifyDeadline = time.time() + 3
	while time.time() < verifyDeadline:
		if ctypes.windll.user32.IsZoomed(targetHwnd):
			wx.CallAfter(ui.message, _("Maximized"))
			return
		time.sleep(0.15)


def open_with_default_browser(url):
	os.startfile(url)
	defaultName, defaultPath = get_default_browser()
	expectedExeName = os.path.basename(defaultPath)
	if expectedExeName.lower() in MAXIMIZE_WATCH_EXE_NAMES:
		threading.Thread(target=_maximizeLaunchedBrowserWindow, args=(expectedExeName,), daemon=True).start()


def bringWindowToFront(window):
	if window.IsIconized():
		window.Iconize(False)
	window.Show()
	window.Raise()
	hwnd = window.GetHandle()
	user32 = ctypes.windll.user32
	foregroundThread = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
	ownThread = ctypes.windll.kernel32.GetCurrentThreadId()
	attached = bool(foregroundThread and foregroundThread != ownThread and user32.AttachThreadInput(ownThread, foregroundThread, True))
	try:
		user32.SetForegroundWindow(hwnd)
	finally:
		if attached:
			user32.AttachThreadInput(ownThread, foregroundThread, False)


class MainDialog(wx.Dialog):
	def __init__(self, parent, manager, mostVisitedManager, selected_category=None):
		super().__init__(parent, title=_("Absolute Site"), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER | wx.MAXIMIZE_BOX)
		self.manager = manager
		self.mostVisitedManager = mostVisitedManager
		self.selected_category = selected_category

		self.autoCloseTimer = wx.Timer(self)
		self.Bind(wx.EVT_TIMER, self.onAutoCloseTimer, self.autoCloseTimer)
		self.Bind(wx.EVT_ACTIVATE, self.onActivate)

		self._initUI()
		self._bindEvents()
		self._populateCategories()
		if self.selected_category and self.selected_category in self.manager.get_all_categories():
			self.categoryCombo.SetStringSelection(self.selected_category)
		elif self.categoryCombo.GetCount() > 0:
			self.categoryCombo.SetSelection(0)
		self._updateOpenWithCombo()
		self._updateSiteList()
		wx.CallAfter(self.resetAutoCloseTimer)
		wx.CallAfter(self.siteList.SetFocus)

	def resetAutoCloseTimer(self):
		if self.autoCloseTimer:
			self.autoCloseTimer.Stop()
			self.autoCloseTimer.Start(15000, wx.TIMER_ONE_SHOT)

	def onActivate(self, evt):
		if evt.GetActive():
			self.resetAutoCloseTimer()
		evt.Skip()

	def onAutoCloseTimer(self, evt):
		self.Close()

	def _initUI(self):
		mainSizer = wx.BoxSizer(wx.VERTICAL)

		catSizer = wx.BoxSizer(wx.HORIZONTAL)
		catSizer.Add(wx.StaticText(self, label=_("Category Browser:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
		self.openWithCombo = wx.ComboBox(self, choices=CATEGORY_BROWSER_CHOICES, style=wx.CB_READONLY)
		catSizer.Add(self.openWithCombo, 0, wx.RIGHT, 15)
		catSizer.Add(wx.StaticText(self, label=_("Category:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
		self.categoryCombo = wx.ComboBox(self, choices=[], style=wx.CB_READONLY)
		catSizer.Add(self.categoryCombo, 1, wx.EXPAND)
		mainSizer.Add(catSizer, 0, wx.EXPAND | wx.ALL, 5)

		self.siteList = wx.ListCtrl(self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN)
		self.siteList.InsertColumn(0, _("Name"), width=250)
		self.siteList.InsertColumn(1, _("URL"), width=400)
		mainSizer.Add(self.siteList, 1, wx.EXPAND | wx.ALL, 5)

		self.urlSizer = wx.BoxSizer(wx.HORIZONTAL)
		self.urlLabel = wx.StaticText(self, label=_("Site &URL:"))
		self.urlField = wx.TextCtrl(self)
		self.urlSizer.Add(self.urlLabel, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
		self.urlSizer.Add(self.urlField, 1, wx.EXPAND)
		mainSizer.Add(self.urlSizer, 0, wx.EXPAND | wx.ALL, 5)

		self.showPathsCheck = wx.CheckBox(self, label=_("S&how paths"))
		showPathsOnOpen = self.manager.get_show_paths()
		self.showPathsCheck.SetValue(showPathsOnOpen)
		self.urlLabel.Show(showPathsOnOpen)
		self.urlField.Show(showPathsOnOpen)
		self.showPinCheck = wx.CheckBox(self, label=_("Show Pi&n"))
		self.showPinCheck.SetValue(self.manager.get_show_pin())
		sortLabel = wx.StaticText(self, label=_("&Sort order:"))
		sortChoices = [_("Custom order"), _("Ascending, a-z"), _("Descending z-a")]
		self.sortCombo = wx.ComboBox(self, choices=sortChoices, style=wx.CB_READONLY)
		self.sortCombo.SetSelection(SORT_MODES.index(self.manager.get_sort_mode()))
		checkSizer = wx.BoxSizer(wx.HORIZONTAL)
		checkSizer.Add(self.showPathsCheck, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 15)
		checkSizer.Add(self.showPinCheck, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 15)
		checkSizer.Add(sortLabel, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
		checkSizer.Add(self.sortCombo, 0, wx.ALIGN_CENTER_VERTICAL)
		mainSizer.Add(checkSizer, 0, wx.ALL, 5)

		btnSizer = wx.BoxSizer(wx.HORIZONTAL)
		self.addSiteBtn = wx.Button(self, label=_("&Add Site"))
		self.editBtn = wx.Button(self, label=_("&Edit Site"))
		self.deleteBtn = wx.Button(self, label=_("&Delete Site"))
		self.addCategoryBtn = wx.Button(self, label=_("Add &Category"))
		self.editCategoryBtn = wx.Button(self, label=_("Edit Ca&tegory"))
		self.exitBtn = wx.Button(self, wx.ID_CLOSE, label=_("E&xit"))

		btnSizer.Add(self.addSiteBtn, 0, wx.RIGHT, 5)
		btnSizer.Add(self.editBtn, 0, wx.RIGHT, 5)
		btnSizer.Add(self.deleteBtn, 0, wx.RIGHT, 5)
		btnSizer.Add(self.addCategoryBtn, 0, wx.RIGHT, 5)
		btnSizer.Add(self.editCategoryBtn, 0, wx.RIGHT, 5)
		btnSizer.Add(self.exitBtn, 0)

		mainSizer.Add(btnSizer, 0, wx.ALIGN_CENTER | wx.ALL, 10)

		self.SetSizer(mainSizer)
		self.SetMinSize((700, 500))
		self.Fit()

	def _bindEvents(self):
		self.categoryCombo.Bind(wx.EVT_COMBOBOX, self.onCategoryChange)
		self.categoryCombo.Bind(wx.EVT_CONTEXT_MENU, self.onCategoryContextMenu)
		self.categoryCombo.Bind(wx.EVT_KEY_DOWN, self.onCategoryKeyDown)
		self.openWithCombo.Bind(wx.EVT_COMBOBOX, self.onOpenWithComboChange)
		self.siteList.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.onOpenUrl)
		self.siteList.Bind(wx.EVT_LIST_ITEM_SELECTED, self.onSiteSelected)
		self.urlField.Bind(wx.EVT_CONTEXT_MENU, self.onUrlFieldContextMenu)
		self.urlField.Bind(wx.EVT_KEY_DOWN, self.onUrlFieldKeyDown)
		self.urlField.Bind(wx.EVT_CHAR, self.onUrlFieldChar)
		self.siteList.Bind(wx.EVT_CONTEXT_MENU, self.onContextMenu)
		self.siteList.Bind(wx.EVT_KEY_DOWN, self.onKeyDown)
		self.showPathsCheck.Bind(wx.EVT_CHECKBOX, self.onShowPathsChanged)
		self.showPinCheck.Bind(wx.EVT_CHECKBOX, self.onShowPinChanged)
		self.sortCombo.Bind(wx.EVT_COMBOBOX, self.onSortChanged)
		self.addSiteBtn.Bind(wx.EVT_BUTTON, self.onAddSite)
		self.editBtn.Bind(wx.EVT_BUTTON, self.onEdit)
		self.deleteBtn.Bind(wx.EVT_BUTTON, self.onDelete)
		self.addCategoryBtn.Bind(wx.EVT_BUTTON, self.onAddCategory)
		self.editCategoryBtn.Bind(wx.EVT_BUTTON, self.onEditCategory)
		self.exitBtn.Bind(wx.EVT_BUTTON, lambda e: self.Close())
		self.Bind(wx.EVT_CHAR_HOOK, self.onCharHook)

	def _populateCategories(self):
		cats = self.manager.get_all_categories()
		self.categoryCombo.Clear()
		self.categoryCombo.AppendItems(cats)

	def _updateSiteList(self):
		self.siteList.DeleteAllItems()
		category = self.categoryCombo.GetStringSelection()
		if not category:
			return
		sites = self.manager.get_ordered_sites(category)
		show_pin = self.showPinCheck.GetValue()
		for i, (name, url) in enumerate(sites):
			shown_name = name
			if show_pin and self.manager.is_pinned(category, url):
				shown_name = f"{name}, {_('pin')}"
			self.siteList.InsertItem(i, shown_name)
			self.siteList.SetItemData(i, i)
		self.current_sites = sites
		if self.siteList.GetItemCount() > 0:
			self.siteList.Select(0)
			self.siteList.Focus(0)
		self._updateUrlField()
		self._updateButtons()

	def _updateUrlField(self):
		site = self._get_selected_site()
		self.urlField.SetValue(site[1] if site else "")

	def onSiteSelected(self, evt):
		self._updateUrlField()
		evt.Skip()

	def onUrlFieldKeyDown(self, evt):
		self.resetAutoCloseTimer()
		key = evt.GetKeyCode()
		if key in (wx.WXK_BACK, wx.WXK_DELETE, wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
			return
		if evt.ShiftDown() and key == wx.WXK_INSERT:
			return
		if evt.ControlDown() and key in (ord("V"), ord("X"), ord("Z"), ord("Y")):
			return
		evt.Skip()

	def onUrlFieldChar(self, evt):
		code = evt.GetKeyCode()
		if code in (wx.WXK_TAB, wx.WXK_ESCAPE):
			evt.Skip()
			return
		if evt.ControlDown() and code in (1, 3):
			evt.Skip()
			return
		if code >= 32 or code in (8, 13, 22, 24, 25, 26):
			return
		evt.Skip()

	def onUrlFieldContextMenu(self, evt):
		url = self.urlField.GetValue()
		if not url:
			return
		menu = wx.Menu()
		copyItem = menu.Append(wx.ID_ANY, _("Copy &URL"))
		self.Bind(wx.EVT_MENU, lambda e: self._copyUrl(url), copyItem)
		self.urlField.PopupMenu(menu)
		menu.Destroy()

	def _copyUrl(self, url):
		self.resetAutoCloseTimer()
		if api.copyToClip(url):
			ui.message(_("URL copied"))

	def _updateButtons(self):
		has_selection = self.siteList.GetFirstSelected() != -1
		self.editBtn.Enable(has_selection)
		self.deleteBtn.Enable(has_selection)
		category_selected = bool(self.categoryCombo.GetStringSelection())
		self.addSiteBtn.Enable(category_selected)

	def onShowPathsChanged(self, evt):
		self.resetAutoCloseTimer()
		showPaths = self.showPathsCheck.GetValue()
		self.manager.set_show_paths(showPaths)
		self.urlLabel.Show(showPaths)
		self.urlField.Show(showPaths)
		self.Layout()
		self.Fit()
		self._updateUrlField()
		log.debug(f"AbsoluteSite: show paths {showPaths}, url field shown {self.urlField.IsShown()}")

	def onShowPinChanged(self, evt):
		self.resetAutoCloseTimer()
		self.manager.set_show_pin(self.showPinCheck.GetValue())
		site = self._get_selected_site()
		self._updateSiteList()
		if site:
			self._select_site_by_url(site[1])

	def onSortChanged(self, evt):
		self.resetAutoCloseTimer()
		idx = self.sortCombo.GetSelection()
		if idx == wx.NOT_FOUND:
			return
		self.manager.set_sort_mode(SORT_MODES[idx])
		site = self._get_selected_site()
		self._updateSiteList()
		if site:
			self._select_site_by_url(site[1])

	def _canMoveSite(self, category, url):
		return self.manager.get_sort_mode() == "CUSTOM" or self.manager.is_pinned(category, url)

	def _updateOpenWithCombo(self):
		category = self.categoryCombo.GetStringSelection()
		if not category:
			self.openWithCombo.SetSelection(0)
			return
		preferredBrowser = self.manager.get_category_browser(category)
		if preferredBrowser not in CATEGORY_BROWSER_CHOICES:
			preferredBrowser = "Default"
		self.openWithCombo.SetStringSelection(preferredBrowser)

	def onOpenWithComboChange(self, evt):
		self.resetAutoCloseTimer()
		category = self.categoryCombo.GetStringSelection()
		if not category:
			return
		self.manager.set_category_browser(category, self.openWithCombo.GetStringSelection())

	def _resolve_category_browser(self, category):
		preferredBrowser = self.manager.get_category_browser(category)
		if not preferredBrowser or preferredBrowser == "Default":
			return None
		installedBrowsers = dict(get_installed_browsers())
		if preferredBrowser in installedBrowsers:
			return installedBrowsers[preferredBrowser]
		ui.message(_("{browser} not found. Opening with default browser instead.").format(browser=preferredBrowser))
		return None

	def onCategoryChange(self, evt):
		self.resetAutoCloseTimer()
		current_category = self.categoryCombo.GetStringSelection()
		self.manager.set_last_category(current_category)
		self._updateOpenWithCombo()
		self._updateSiteList()
		self._updateButtons()

	def onCategoryContextMenu(self, evt):
		self.resetAutoCloseTimer()
		menu = wx.Menu()
		addItem = menu.Append(wx.ID_ANY, _("Add Category (Alt+C)"))
		editItem = menu.Append(wx.ID_ANY, _("Edit Category (Alt+T)"))
		deleteItem = menu.Append(wx.ID_ANY, _("Delete Category"))
		self.Bind(wx.EVT_MENU, self.onAddCategory, addItem)
		self.Bind(wx.EVT_MENU, self.onEditCategory, editItem)
		self.Bind(wx.EVT_MENU, self.onDeleteCategory, deleteItem)
		self.categoryCombo.PopupMenu(menu)
		menu.Destroy()

	def onCategoryKeyDown(self, evt):
		self.resetAutoCloseTimer()
		if evt.GetKeyCode() == wx.WXK_DELETE:
			self.onDeleteCategory(None)
		else:
			evt.Skip()

	def onEditCategory(self, evt):
		self.resetAutoCloseTimer()
		current_cat = self.categoryCombo.GetStringSelection()
		if not current_cat:
			wx.MessageBox(_("No category selected."), _("Error"), wx.OK | wx.ICON_ERROR)
			return
		self.autoCloseTimer.Stop()
		dlg = wx.TextEntryDialog(self, _("Enter new name for category '{}':").format(current_cat), _("Edit Category"))
		if dlg.ShowModal() == wx.ID_OK:
			new_cat = dlg.GetValue().strip()
			if not new_cat:
				wx.MessageBox(_("Category name cannot be empty."), _("Error"), wx.OK | wx.ICON_ERROR)
				dlg.Destroy()
				self.resetAutoCloseTimer()
				return
			if new_cat == current_cat:
				dlg.Destroy()
				self.resetAutoCloseTimer()
				return
			if self.manager.rename_category(current_cat, new_cat):
				self._populateCategories()
				self.categoryCombo.SetStringSelection(new_cat)
				self._updateOpenWithCombo()
				self._updateSiteList()
			else:
				wx.MessageBox(_("Category '{}' already exists or invalid.").format(new_cat), _("Error"), wx.OK | wx.ICON_ERROR)
		dlg.Destroy()
		self.resetAutoCloseTimer()

	def onDeleteCategory(self, evt):
		self.resetAutoCloseTimer()
		current_cat = self.categoryCombo.GetStringSelection()
		if not current_cat:
			wx.MessageBox(_("No category selected."), _("Error"), wx.OK | wx.ICON_ERROR)
			return
		self.autoCloseTimer.Stop()
		if wx.MessageBox(_("Are you sure you want to delete category '{}' and all its sites?").format(current_cat),
						 _("Confirm Delete"), wx.YES_NO | wx.ICON_QUESTION) == wx.YES:
			if self.manager.delete_category(current_cat):
				self._populateCategories()
				if self.categoryCombo.GetCount() > 0:
					self.categoryCombo.SetSelection(0)
				else:
					self.categoryCombo.Clear()
				self._updateOpenWithCombo()
				self._updateSiteList()
			else:
				wx.MessageBox(_("Failed to delete category."), _("Error"), wx.OK | wx.ICON_ERROR)
		self.resetAutoCloseTimer()

	def onContextMenu(self, evt):
		idx = self.siteList.GetFirstSelected()
		if idx == -1:
			return
		category = self.categoryCombo.GetStringSelection()
		site = self._get_selected_site()
		if not site:
			return
		name, url = site

		menu = wx.Menu()

		if self.manager.is_pinned(category, url):
			pinLabel = _("Unpin (Alt+P)")
		else:
			pinLabel = _("Pin (Alt+P)")
		pinItem = menu.Append(wx.ID_ANY, pinLabel)

		if self._canMoveSite(category, url):
			upItem = menu.Append(wx.ID_ANY, _("Move Up (Shift+Up Arrow)"))
			downItem = menu.Append(wx.ID_ANY, _("Move Down (Shift+Down Arrow)"))
			self.Bind(wx.EVT_MENU, lambda e: self.onMoveUp(category, url), upItem)
			self.Bind(wx.EVT_MENU, lambda e: self.onMoveDown(category, url), downItem)

		editItem = menu.Append(wx.ID_ANY, _("Edit (Alt+E)"))
		deleteItem = menu.Append(wx.ID_ANY, _("Delete (Alt+D)"))

		menu.AppendSeparator()

		openWithMenu = wx.Menu()
		browsers = get_installed_browsers()
		for browser_name, exe_path in browsers:
			item = openWithMenu.Append(wx.ID_ANY, browser_name)
			self.Bind(wx.EVT_MENU, lambda evt, path=exe_path: self.onOpenWith(url, path), item)
		if not browsers:
			noBrowserItem = openWithMenu.Append(wx.ID_ANY, _("No browsers found"))
			noBrowserItem.Enable(False)
		openWithItem = menu.AppendSubMenu(openWithMenu, _("&Open with"))

		moveMenu = wx.Menu()
		categories = self.manager.get_all_categories()
		for cat in categories:
			if cat != category:
				item = moveMenu.Append(wx.ID_ANY, cat)
				self.Bind(wx.EVT_MENU, lambda evt, c=cat: self.onMoveToCategory(c), item)
		moveItem = menu.AppendSubMenu(moveMenu, _("&Move to category"))

		self.Bind(wx.EVT_MENU, lambda e: self.onTogglePin(category, url), pinItem)
		self.Bind(wx.EVT_MENU, self.onEdit, editItem)
		self.Bind(wx.EVT_MENU, self.onDelete, deleteItem)

		self.siteList.PopupMenu(menu)
		menu.Destroy()

	def onOpenWith(self, url, browser_exe):
		self.resetAutoCloseTimer()
		self.mostVisitedManager.add_visit(url)
		open_with_browser(url, browser_exe)

	def onKeyDown(self, evt):
		self.resetAutoCloseTimer()
		key = evt.GetKeyCode()
		if key == wx.WXK_DELETE:
			self.onDelete(None)
		elif evt.GetModifiers() == wx.MOD_SHIFT and key in (wx.WXK_UP, wx.WXK_DOWN):
			site = self._get_selected_site()
			if site:
				category = self.categoryCombo.GetStringSelection()
				if key == wx.WXK_UP:
					self.onMoveUp(category, site[1])
				else:
					self.onMoveDown(category, site[1])
		else:
			evt.Skip()

	def _toggleShowPin(self):
		self.showPinCheck.SetValue(not self.showPinCheck.GetValue())
		self.onShowPinChanged(None)
		ui.message(_("Show Pin checked") if self.showPinCheck.GetValue() else _("Show Pin not checked"))

	def _pinSelected(self):
		site = self._get_selected_site()
		if not site:
			return
		self.onTogglePin(self.categoryCombo.GetStringSelection(), site[1])

	def onCharHook(self, evt):
		self.resetAutoCloseTimer()
		keyCode = evt.GetKeyCode()
		if keyCode == wx.WXK_ESCAPE:
			self.Close()
			return
		if evt.GetModifiers() != wx.MOD_ALT or not 32 <= keyCode <= 126:
			evt.Skip()
			return
		handlers = {
			SHORTCUT_KEYS["showPin"]: self._toggleShowPin,
			SHORTCUT_KEYS["add"]: lambda: self.onAddSite(None),
			SHORTCUT_KEYS["edit"]: lambda: self.onEdit(None),
			SHORTCUT_KEYS["delete"]: lambda: self.onDelete(None),
			SHORTCUT_KEYS["addCategory"]: lambda: self.onAddCategory(None),
			SHORTCUT_KEYS["editCategory"]: lambda: self.onEditCategory(None),
		}
		if wx.Window.FindFocus() is self.siteList:
			handlers[SHORTCUT_KEYS["pin"]] = self._pinSelected
		handler = handlers.get(chr(keyCode))
		if handler is None:
			evt.Skip()
			return
		handler()

	def _get_selected_site(self):
		idx = self.siteList.GetFirstSelected()
		if idx == -1:
			return None
		category = self.categoryCombo.GetStringSelection()
		if hasattr(self, 'current_sites') and idx < len(self.current_sites):
			return self.current_sites[idx]
		return None

	def onOpenUrl(self, evt):
		site = self._get_selected_site()
		if site:
			_, url = site
			parsed = urllib.parse.urlparse(url)
			if parsed.scheme not in ('http', 'https', 'file'):
				wx.MessageBox(_("Unsafe URL scheme blocked."), _("Error"), wx.OK | wx.ICON_ERROR)
				return
			current_category = self.categoryCombo.GetStringSelection()
			try:
				self.mostVisitedManager.add_visit(url)
				browserExe = self._resolve_category_browser(current_category)
				if browserExe:
					open_with_browser(url, browserExe)
				else:
					open_with_default_browser(url)
			except Exception as e:
				wx.MessageBox(_("Failed to open URL: {}").format(str(e)), _("Error"), wx.OK | wx.ICON_ERROR)
			self.manager.set_last_category(current_category)
			self.Close()

	def onAddSite(self, evt):
		self.resetAutoCloseTimer()
		category = self.categoryCombo.GetStringSelection()
		if not category:
			wx.MessageBox(_("Please select a category first."), _("Error"), wx.OK | wx.ICON_ERROR)
			return
		self.autoCloseTimer.Stop()
		dlg = AddSiteDialog(self, self.manager, category=category, url=None, display_name=None, edit_mode=False)
		if dlg.ShowModal() == wx.ID_OK:
			self._updateSiteList()
		dlg.Destroy()
		self.resetAutoCloseTimer()

	def onEdit(self, evt):
		self.resetAutoCloseTimer()
		site = self._get_selected_site()
		if not site:
			return
		name, url = site
		category = self.categoryCombo.GetStringSelection()
		self.autoCloseTimer.Stop()
		dlg = AddSiteDialog(self, self.manager, category=category, display_name=name, url=url, edit_mode=True)
		if dlg.ShowModal() == wx.ID_OK:
			self._updateSiteList()
		dlg.Destroy()
		self.resetAutoCloseTimer()

	def onDelete(self, evt):
		self.resetAutoCloseTimer()
		site = self._get_selected_site()
		if not site:
			return
		name, url = site
		category = self.categoryCombo.GetStringSelection()
		self.autoCloseTimer.Stop()
		if wx.MessageBox(_("Are you sure you want to delete '{}'?").format(name),
						 _("Confirm Delete"), wx.YES_NO | wx.ICON_QUESTION) == wx.YES:
			self.manager.remove_site(category, name, url)
			self._updateSiteList()
		self.resetAutoCloseTimer()

	def onAddCategory(self, evt):
		self.resetAutoCloseTimer()
		self.autoCloseTimer.Stop()
		dlg = wx.TextEntryDialog(self, _("Enter new category name:"), _("Add Category"))
		if dlg.ShowModal() == wx.ID_OK:
			new_cat = dlg.GetValue().strip()
			if new_cat:
				if self.manager.add_category(new_cat):
					self._populateCategories()
					self.categoryCombo.SetStringSelection(new_cat)
					self._updateOpenWithCombo()
					self._updateSiteList()
				else:
					wx.MessageBox(_("Category already exists or invalid."), _("Error"), wx.OK | wx.ICON_ERROR)
		dlg.Destroy()
		self.resetAutoCloseTimer()

	def onTogglePin(self, category, url):
		self.resetAutoCloseTimer()
		if self.manager.is_pinned(category, url):
			self.manager.unpin_site(category, url)
		else:
			self.manager.pin_site(category, url)
		self._updateSiteList()
		self._select_site_by_url(url)

	def onMoveUp(self, category, url):
		self.resetAutoCloseTimer()
		if not self._canMoveSite(category, url):
			ui.message(_("Moving is available only in Custom order."))
			return
		if self.manager.move_up(category, url):
			self._updateSiteList()
			self._select_site_by_url(url)
		else:
			ui.message(_("Cannot move up."))

	def onMoveDown(self, category, url):
		self.resetAutoCloseTimer()
		if not self._canMoveSite(category, url):
			ui.message(_("Moving is available only in Custom order."))
			return
		if self.manager.move_down(category, url):
			self._updateSiteList()
			self._select_site_by_url(url)
		else:
			ui.message(_("Cannot move down."))

	def onMoveToCategory(self, new_category):
		self.resetAutoCloseTimer()
		site = self._get_selected_site()
		if not site:
			return
		name, url = site
		old_category = self.categoryCombo.GetStringSelection()
		if old_category == new_category:
			return
		if self.manager.move_site_to_category(old_category, url, new_category):
			self._updateSiteList()
			self.categoryCombo.SetStringSelection(new_category)
			self._updateOpenWithCombo()
			self._updateSiteList()
			self._select_site_by_url(url)
		else:
			wx.MessageBox(_("Failed to move site. It may already exist in the target category."), _("Error"), wx.OK | wx.ICON_ERROR)

	def _select_site_by_url(self, url):
		for i in range(self.siteList.GetItemCount()):
			if hasattr(self, 'current_sites') and i < len(self.current_sites):
				if self.current_sites[i][1] == url:
					self.siteList.Select(i)
					self.siteList.Focus(i)
					return


class AddSiteDialog(wx.Dialog):
	def __init__(self, parent, manager, url=None, category=None, display_name=None, edit_mode=False):
		title = _("Edit Site") if edit_mode else _("Add New Site")
		super().__init__(parent, title=title, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
		self.manager = manager
		self.url = url
		self.edit_mode = edit_mode
		self.old_category = category
		self.old_display_name = display_name
		self.old_url = url
		self._initUI()
		self._bindEvents()
		self._populateCategories()
		if category and category in self.manager.get_all_categories():
			self.categoryCombo.SetStringSelection(category)
		elif self.categoryCombo.GetCount() > 0:
			self.categoryCombo.SetSelection(0)
		if display_name:
			self.nameCtrl.SetValue(display_name)
		elif url:
			self.nameCtrl.SetValue(self._generate_display_name(url))
		if url:
			self.urlCtrl.SetValue(url)
		wx.CallAfter(self.nameCtrl.SetFocus)

	def _initUI(self):
		mainSizer = wx.BoxSizer(wx.VERTICAL)

		catSizer = wx.BoxSizer(wx.HORIZONTAL)
		catSizer.Add(wx.StaticText(self, label=_("Category:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
		self.categoryCombo = wx.ComboBox(self, choices=[], style=wx.CB_READONLY)
		catSizer.Add(self.categoryCombo, 1, wx.EXPAND)
		self.addCategoryBtn = wx.Button(self, label=_("&Add Category"))
		catSizer.Add(self.addCategoryBtn, 0, wx.LEFT, 5)
		mainSizer.Add(catSizer, 0, wx.EXPAND | wx.ALL, 5)

		nameSizer = wx.BoxSizer(wx.HORIZONTAL)
		nameSizer.Add(wx.StaticText(self, label=_("Display name:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
		self.nameCtrl = wx.TextCtrl(self)
		nameSizer.Add(self.nameCtrl, 1, wx.EXPAND)
		mainSizer.Add(nameSizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)

		urlSizer = wx.BoxSizer(wx.HORIZONTAL)
		urlSizer.Add(wx.StaticText(self, label=_("Site URL:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
		self.urlCtrl = wx.TextCtrl(self)
		urlSizer.Add(self.urlCtrl, 1, wx.EXPAND)
		mainSizer.Add(urlSizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 5)

		btnSizer = wx.BoxSizer(wx.HORIZONTAL)
		self.saveBtn = wx.Button(self, wx.ID_OK, label=_("&Save"))
		self.cancelBtn = wx.Button(self, wx.ID_CANCEL, label=_("&Cancel"))
		btnSizer.Add(self.saveBtn, 0, wx.RIGHT, 5)
		btnSizer.Add(self.cancelBtn, 0)
		mainSizer.Add(btnSizer, 0, wx.ALIGN_CENTER | wx.ALL, 10)

		self.SetSizer(mainSizer)
		self.SetMinSize((500, -1))
		self.Fit()

	def _bindEvents(self):
		self.addCategoryBtn.Bind(wx.EVT_BUTTON, self.onAddCategory)
		self.saveBtn.Bind(wx.EVT_BUTTON, self.onSave)
		self.Bind(wx.EVT_CHAR_HOOK, self.onCharHook)

	def _populateCategories(self):
		cats = self.manager.get_all_categories()
		self.categoryCombo.Clear()
		self.categoryCombo.AppendItems(cats)

	def _generate_display_name(self, url):
		try:
			if "://" in url:
				url = url.split("://", 1)[1]
			domain = url.split("/")[0]
			if domain.startswith("www."):
				domain = domain[4:]
			domain = domain.split(":")[0]
			parts = domain.split('.')
			if parts:
				return parts[0].capitalize()
			return domain.capitalize()
		except Exception:
			if len(url) > 30:
				return url[:27] + "..."
			return url

	def onAddCategory(self, evt):
		dlg = wx.TextEntryDialog(self, _("Enter new category name:"), _("Add Category"))
		if dlg.ShowModal() == wx.ID_OK:
			new_cat = dlg.GetValue().strip()
			if new_cat:
				if self.manager.add_category(new_cat):
					self._populateCategories()
					self.categoryCombo.SetStringSelection(new_cat)
				else:
					wx.MessageBox(_("Category already exists."), _("Error"), wx.OK | wx.ICON_ERROR)
		dlg.Destroy()

	def onSave(self, evt):
		category = self.categoryCombo.GetStringSelection()
		if not category:
			wx.MessageBox(_("Please select or add a category."), _("Error"), wx.OK | wx.ICON_ERROR)
			return
		url = self.urlCtrl.GetValue().strip()
		if not url:
			wx.MessageBox(_("URL cannot be empty."), _("Error"), wx.OK | wx.ICON_ERROR)
			return
		display_name = self.nameCtrl.GetValue().strip()
		if not display_name:
			wx.MessageBox(_("Display name cannot be empty."), _("Error"), wx.OK | wx.ICON_ERROR)
			return

		success = False
		if self.edit_mode:
			success = self.manager.update_site(
				self.old_category, self.old_display_name, self.old_url,
				category, display_name, url
			)
			if not success:
				wx.MessageBox(_("A site with this URL already exists in the target category."), _("Error"), wx.OK | wx.ICON_ERROR)
		else:
			success = self.manager.add_site(category, display_name, url)
			if not success:
				wx.MessageBox(_("A site with this URL already exists in this category."), _("Error"), wx.OK | wx.ICON_ERROR)

		if success:
			self.EndModal(wx.ID_OK)

	def onCharHook(self, evt):
		if evt.GetKeyCode() == wx.WXK_ESCAPE:
			self.EndModal(wx.ID_CANCEL)
		else:
			evt.Skip()


class MostVisitedDialog(wx.Dialog):
	_openInstance = None

	@classmethod
	def raiseOpenInstance(cls):
		dialog = cls._openInstance
		if not dialog:
			cls._openInstance = None
			return False
		bringWindowToFront(dialog)
		dialog.siteList.SetFocus()
		return True

	def __init__(self, parent, mostVisitedManager, siteManager):
		super().__init__(parent, title=_("Most Visited"), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
		MostVisitedDialog._openInstance = self
		self.mostVisitedManager = mostVisitedManager
		self.siteManager = siteManager
		self._initUI()
		self._bindEvents()
		self._populateList()
		wx.CallAfter(self.siteList.SetFocus)

	def _initUI(self):
		mainSizer = wx.BoxSizer(wx.VERTICAL)
		self.siteList = wx.ListCtrl(self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN)
		self.siteList.InsertColumn(0, _("Name"), width=550)
		mainSizer.Add(self.siteList, 1, wx.EXPAND | wx.ALL, 5)

		btnSizer = wx.BoxSizer(wx.HORIZONTAL)
		self.showPinCheck = wx.CheckBox(self, label=_("Show Pi&n"))
		self.showPinCheck.SetValue(self.siteManager.get_show_pin())
		self.exitBtn = wx.Button(self, wx.ID_CLOSE, label=_("E&xit"))
		btnSizer.Add(self.showPinCheck, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 15)
		btnSizer.AddStretchSpacer()
		btnSizer.Add(self.exitBtn, 0)
		mainSizer.Add(btnSizer, 0, wx.ALIGN_CENTER | wx.ALL, 5)

		self.SetSizer(mainSizer)
		self.SetMinSize((600, 400))
		self.Fit()

	def _bindEvents(self):
		self.siteList.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.onOpen)
		self.siteList.Bind(wx.EVT_CONTEXT_MENU, self.onContextMenu)
		self.siteList.Bind(wx.EVT_KEY_DOWN, self.onKeyDown)
		self.showPinCheck.Bind(wx.EVT_CHECKBOX, self.onShowPinChanged)
		self.exitBtn.Bind(wx.EVT_BUTTON, lambda e: self.Close())
		self.Bind(wx.EVT_CHAR_HOOK, self.onCharHook)
		self.Bind(wx.EVT_CLOSE, self.onClose)

	def onClose(self, evt):
		if MostVisitedDialog._openInstance is self:
			MostVisitedDialog._openInstance = None
		self.Destroy()

	def onShowPinChanged(self, evt):
		self.siteManager.set_show_pin(self.showPinCheck.GetValue())
		site = self._get_selected()
		self._populateList()
		if site:
			self._select_by_url(site['url'])

	def _populateList(self):
		self.siteList.DeleteAllItems()
		sites = self.mostVisitedManager.get_ordered_most_visited(self.siteManager)
		self.current_sites = sites
		showPin = self.showPinCheck.GetValue()
		for i, site in enumerate(sites):
			label = site['display_name']
			if showPin and self.mostVisitedManager.is_pinned(site['url']):
				label = f"{label}, {_('pin')}"
			self.siteList.InsertItem(i, label)
			self.siteList.SetItemData(i, i)
		if self.siteList.GetItemCount() > 0:
			self.siteList.Select(0)
			self.siteList.Focus(0)

	def _get_selected(self):
		idx = self.siteList.GetFirstSelected()
		if idx == -1 or not hasattr(self, 'current_sites') or idx >= len(self.current_sites):
			return None
		return self.current_sites[idx]

	def onOpen(self, evt):
		site = self._get_selected()
		if not site:
			return
		url = site['url']
		parsed = urllib.parse.urlparse(url)
		if parsed.scheme not in ('http', 'https', 'file'):
			wx.MessageBox(_("Unsafe URL scheme blocked."), _("Error"), wx.OK | wx.ICON_ERROR)
			return
		self.mostVisitedManager.add_visit(url)
		try:
			open_with_default_browser(url)
		except Exception as e:
			wx.MessageBox(_("Failed to open URL: {}").format(str(e)), _("Error"), wx.OK | wx.ICON_ERROR)

	def onOpenAll(self):
		pinnedUrls = [site['url'] for site in self.current_sites if self.mostVisitedManager.is_pinned(site['url'])]
		safeUrls = [url for url in pinnedUrls if urllib.parse.urlparse(url).scheme in ('http', 'https', 'file')]
		if not safeUrls:
			ui.message(_("No pinned sites"))
			return
		for index, url in enumerate(safeUrls):
			self.mostVisitedManager.add_visit(url)
			try:
				if index == 0:
					open_with_default_browser(url)
				else:
					os.startfile(url)
			except Exception as e:
				log.error(f"Open all failed for {url}: {e}")

	def onContextMenu(self, evt):
		site = self._get_selected()
		if not site:
			return
		url = site['url']
		isPinned = self.mostVisitedManager.is_pinned(url)
		menu = wx.Menu()
		pinItem = menu.Append(wx.ID_ANY, _("Unpin (Alt+P)") if isPinned else _("Pin (Alt+P)"))
		self.Bind(wx.EVT_MENU, lambda e: self.onTogglePin(url), pinItem)
		upItem = menu.Append(wx.ID_ANY, _("Move Up (Shift+Up Arrow)"))
		downItem = menu.Append(wx.ID_ANY, _("Move Down (Shift+Down Arrow)"))
		self.Bind(wx.EVT_MENU, lambda e: self.onMoveUp(url), upItem)
		self.Bind(wx.EVT_MENU, lambda e: self.onMoveDown(url), downItem)
		openAllItem = menu.Append(wx.ID_ANY, _("Open all (Alt+O)"))
		self.Bind(wx.EVT_MENU, lambda e: self.onOpenAll(), openAllItem)
		menu.AppendSeparator()
		removeItem = menu.Append(wx.ID_ANY, _("Remove from history (Alt+D)"))
		clearItem = menu.Append(wx.ID_ANY, _("&Clear"))
		self.Bind(wx.EVT_MENU, lambda e: self.onRemove(url), removeItem)
		self.Bind(wx.EVT_MENU, lambda e: self.onClear(), clearItem)
		self.siteList.PopupMenu(menu)
		menu.Destroy()

	def onTogglePin(self, url):
		if self.mostVisitedManager.is_pinned(url):
			self.mostVisitedManager.unpin(url)
		else:
			selectedIndex = self.siteList.GetFirstSelected()
			self.mostVisitedManager.pin(url, max(selectedIndex, 0), self.siteManager)
		self._populateList()
		self._select_by_url(url)

	def onMoveUp(self, url):
		if self.mostVisitedManager.move_up(url, self.siteManager):
			self._populateList()
			self._select_by_url(url)

	def onMoveDown(self, url):
		if self.mostVisitedManager.move_down(url, self.siteManager):
			self._populateList()
			self._select_by_url(url)

	def onClear(self):
		self.mostVisitedManager.clear_unpinned()
		self._populateList()

	def onRemove(self, url):
		self.mostVisitedManager.remove_url(url)
		self._populateList()

	def _select_by_url(self, url):
		for i, site in enumerate(self.current_sites):
			if site['url'] == url:
				self.siteList.Select(i)
				self.siteList.Focus(i)
				return

	def onKeyDown(self, evt):
		key = evt.GetKeyCode()
		if key == wx.WXK_DELETE:
			site = self._get_selected()
			if site:
				self.onRemove(site['url'])
		elif evt.GetModifiers() == wx.MOD_SHIFT and key in (wx.WXK_UP, wx.WXK_DOWN):
			site = self._get_selected()
			if site:
				if key == wx.WXK_UP:
					self.onMoveUp(site['url'])
				else:
					self.onMoveDown(site['url'])
		else:
			evt.Skip()

	def _toggleShowPin(self):
		self.showPinCheck.SetValue(not self.showPinCheck.GetValue())
		self.onShowPinChanged(None)
		ui.message(_("Show Pin checked") if self.showPinCheck.GetValue() else _("Show Pin not checked"))

	def onCharHook(self, evt):
		keyCode = evt.GetKeyCode()
		if keyCode == wx.WXK_ESCAPE:
			self.Close()
			return
		if evt.GetModifiers() != wx.MOD_ALT:
			evt.Skip()
			return
		if keyCode == ord(SHORTCUT_KEYS["showPin"]):
			self._toggleShowPin()
			return
		if keyCode == ord(SHORTCUT_KEYS["openAll"]) and wx.Window.FindFocus() is self.siteList:
			self.onOpenAll()
			return
		site = self._get_selected()
		if site and wx.Window.FindFocus() is self.siteList:
			if keyCode == ord(SHORTCUT_KEYS["pin"]):
				self.onTogglePin(site['url'])
				return
			if keyCode == ord(SHORTCUT_KEYS["delete"]):
				self.onRemove(site['url'])
				return
		evt.Skip()


class SearchDialog(wx.Dialog):
	def __init__(self, parent, mostVisitedManager):
		super().__init__(parent, title=_("Web Search"), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
		self.mostVisitedManager = mostVisitedManager
		self._initUI()
		self._bindEvents()
		wx.CallAfter(self.searchCtrl.SetFocus)

	def _initUI(self):
		mainSizer = wx.BoxSizer(wx.VERTICAL)

		# Search box
		searchSizer = wx.BoxSizer(wx.HORIZONTAL)
		searchSizer.Add(wx.StaticText(self, label=_("Search query:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
		self.searchCtrl = wx.TextCtrl(self, style=wx.TE_PROCESS_ENTER)
		searchSizer.Add(self.searchCtrl, 1, wx.EXPAND)
		mainSizer.Add(searchSizer, 0, wx.EXPAND | wx.ALL, 10)

		# Choose a browser
		browserSizer = wx.BoxSizer(wx.HORIZONTAL)
		browserSizer.Add(wx.StaticText(self, label=_("Browser:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
		self.browserCombo = wx.ComboBox(self, choices=[], style=wx.CB_READONLY)
		browserSizer.Add(self.browserCombo, 1, wx.EXPAND)
		mainSizer.Add(browserSizer, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

		# button
		btnSizer = wx.BoxSizer(wx.HORIZONTAL)
		self.searchBtn = wx.Button(self, wx.ID_OK, label=_("&Search"))
		self.cancelBtn = wx.Button(self, wx.ID_CANCEL, label=_("&Cancel"))
		btnSizer.AddStretchSpacer()
		btnSizer.Add(self.searchBtn, 0, wx.RIGHT, 5)
		btnSizer.Add(self.cancelBtn, 0)
		mainSizer.Add(btnSizer, 0, wx.ALIGN_CENTER | wx.ALL, 10)

		self.SetSizer(mainSizer)
		self.SetMinSize((500, -1))
		self.Fit()

		self._populateBrowsers()

	def _populateBrowsers(self):
		browsers = get_installed_browsers()
		default_name, default_path = get_default_browser()
		choices = []
		self.browser_paths = {}
		default_label = f"{default_name} ({_('default')})"
		choices.append(default_label)
		self.browser_paths[default_label] = default_path
		for name, path in browsers:
			if name == default_name:
				continue
			choices.append(name)
			self.browser_paths[name] = path
		self.browserCombo.SetItems(choices)
		if choices:
			self.browserCombo.SetSelection(0)

	def _bindEvents(self):
		self.searchCtrl.Bind(wx.EVT_TEXT_ENTER, self.onSearch)
		self.searchBtn.Bind(wx.EVT_BUTTON, self.onSearch)
		self.cancelBtn.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CANCEL))
		self.Bind(wx.EVT_CHAR_HOOK, self.onCharHook)

	def onSearch(self, evt):
		query = self.searchCtrl.GetValue().strip()
		if not query:
			wx.MessageBox(_("Please enter a search query."), _("Error"), wx.OK | wx.ICON_ERROR)
			return

		browser_choice = self.browserCombo.GetStringSelection()
		browser_path = self.browser_paths.get(browser_choice, "start")

		search_url = f"https://www.google.com/search?q={urllib.parse.quote(query)}"
		self.mostVisitedManager.add_visit(search_url)
		open_with_browser(search_url, browser_path)
		self.EndModal(wx.ID_OK)

	def onCharHook(self, evt):
		if evt.GetKeyCode() == wx.WXK_ESCAPE:
			self.EndModal(wx.ID_CANCEL)
		else:
			evt.Skip()





# mostVisitedManager.py
