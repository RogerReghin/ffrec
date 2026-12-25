"""The Other Sources page of the Video tab: the network cameras and video files that can be used as a camera. They are
kept by ffrec.py (INPUTS_FILE), the same for every preset; a preset only has the name of the ones it uses."""
from http import HTTPStatus

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem
from qtbase import (NameDelegate, QAbstractItemView, QFileDialog, QInputDialog, QKeySequence, QMenu, QMessageBox,
                    QShortcut, QTabWidget, QTimer, Qt, os, widget_set)

VIDEOS = "Videos (*.mp4 *.mkv *.webm *.mov *.avi *.m4v *.ts *.mts *.m2ts *.mpg *.mpeg *.wmv *.flv *.ogv *.gif)"


NAME, TYPE, ADDRESS, STATUS, USED = range(5)             # the columns


class SourceList:
    """The part of VideoPage that manages the list lst_sources: add, change, test, delete."""
    src_editing = src_typed = None       # the source (its address) that is being changed, and what was typed
    src_column = ADDRESS                 # what is changed: its name or its address

    def connect_sources(self):
        lst = self.sources()
        if lst is None:
            return
        lst.setItemDelegate(NameDelegate(lst))
        lst.setEditTriggers(QAbstractItemView.NoEditTriggers)      # changing is started by us
        lst.setSelectionMode(QAbstractItemView.SingleSelection)
        lst.setTextElideMode(Qt.ElideMiddle)
        lst.header().setSectionsMovable(False)
        lst.header().setStretchLastSection(False)
        for column in range(lst.columnCount()):
            wide = column in (NAME, ADDRESS)
            lst.header().setSectionResizeMode(column, lst.header().ResizeMode.Stretch if wide else lst.header().ResizeMode.ResizeToContents)
        lst.setContextMenuPolicy(Qt.CustomContextMenu)
        lst.customContextMenuRequested.connect(self.source_menu)
        lst.itemSelectionChanged.connect(self.source_buttons)
        lst.itemDoubleClicked.connect(lambda _it, column: self.edit_cell(column))
        lst.itemChanged.connect(self.source_typed)
        lst.itemDelegate().closeEditor.connect(lambda *_a: QTimer.singleShot(0, self.source_edited))
        self.src_timer = QTimer(self.widget)     # while a source is tested
        self.src_timer.setSingleShot(True)
        self.src_timer.timeout.connect(self.refresh_sources)
        tabs = self.get("video_tabs")
        if isinstance(tabs, QTabWidget):
            tabs.currentChanged.connect(lambda *_a: self.refresh_sources())       # (files are looked at when the list is seen)
        for key, fn in (("F2", lambda: self.edit_cell(lst.currentColumn())), ("Delete", self.on_src_delete)):
            sc = QShortcut(QKeySequence(key), lst)
            sc.setContext(Qt.WidgetShortcut)
            sc.activated.connect(fn)

    # ---- windows (replaced by the tests)
    def ask_text(self, title, text):
        value, ok = QInputDialog.getText(self.widget, title, text)
        return value if ok else ""

    def ask_file(self, title, start):
        return QFileDialog.getOpenFileName(self.widget, title, start, VIDEOS + ";;All files (*)")[0]

    def notify(self, title, text):
        QMessageBox.warning(self.widget, title, text)

    def confirm(self, title, text):
        return QMessageBox.question(self.widget, title, text, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    # ---- the list
    def sources(self):
        lst = self.get("lst_sources")
        return lst if isinstance(lst, QTreeWidget) else None

    def locked(self):
        """Nothing changes here while a recording or a test runs."""
        return bool(getattr(self.host, "busy", False))

    def selected_source(self):
        """The address or path of the selected row."""
        lst = self.sources()
        it = lst.currentItem() if lst is not None else None
        return it.data(0, Qt.UserRole) if it is not None else None

    def refresh_sources(self, select=None):
        lst = self.sources()
        if lst is None or self.src_editing is not None:       # (not under the field that is typed in)
            return
        core, rows = self.core, []
        for x in sorted(core.load_custom_inputs(), key=lambda x: core.natural_key(x["label"])):
            url = x["url"]
            used = core.follow_source(self.cfg, {x["label"], "url:" + url}, None, change=False)
            if 1 in used and not self.cfg.get("cam1_on", True):
                used.remove(1)
            status = core.source_status(url) if core.is_network(url) or lst.isVisible() else ""
            rows.append((url, x["label"], "Network camera" if core.is_network(url) else "Video file", core.hide_password(url),
                         status, ", ".join(f"Camera {n}" for n in used)))
        if any(row[1 + STATUS] == "Testing…" for row in rows):
            self.src_timer.start(300)
        now = [(it.data(0, Qt.UserRole), *(it.text(c) for c in range(lst.columnCount())))
               for it in (lst.topLevelItem(i) for i in range(lst.topLevelItemCount()))]
        if rows != now:
            select = select or self.selected_source()
            lst.blockSignals(True)
            lst.clear()
            for url, *texts in rows:
                it = QTreeWidgetItem(texts)
                it.setData(0, Qt.UserRole, url)
                for column in (NAME, ADDRESS, STATUS):
                    it.setToolTip(column, texts[column])
                if texts[STATUS].endswith(" error"):
                    it.setForeground(STATUS, QColor("#f87171" if self.widget.palette().window().color().lightness() < 128 else "#b91c1c"))
                    code = texts[STATUS].split()[0]
                    if code.isdigit() and int(code) in HTTPStatus._value2member_map_:
                        it.setToolTip(STATUS, f"The camera or its server answered: {code} {HTTPStatus(int(code)).phrase}")
                lst.addTopLevelItem(it)
            lst.blockSignals(False)
        for i in range(lst.topLevelItemCount()):
            if select and lst.topLevelItem(i).data(0, Qt.UserRole) == select:
                lst.setCurrentItem(lst.topLevelItem(i))
        self.source_buttons()

    def source_buttons(self):
        free, one = not self.locked(), self.selected_source() is not None
        for name, on in (("btn_addnet", free), ("btn_addfile", free), ("btn_src_rename", free and one),
                         ("btn_src_edit", free and one), ("btn_src_test", free and one),
                         ("btn_src_delete", free and one)):
            self.enable(name, on)

    def source_menu(self, pos):
        lst = self.sources()
        if lst.itemAt(pos) is None or self.locked():
            return
        lst.setCurrentItem(lst.itemAt(pos))
        menu = QMenu(self.widget)
        menu.addAction("Rename").triggered.connect(lambda *_a: self.on_src_rename())
        menu.addAction("Edit").triggered.connect(lambda *_a: self.on_src_edit())
        menu.addAction("Test connection").triggered.connect(lambda *_a: self.on_src_test())
        menu.addAction("Delete").triggered.connect(lambda *_a: self.on_src_delete())
        menu.exec(lst.viewport().mapToGlobal(pos))

    def on_manage_src(self):
        tabs, page = self.get("video_tabs"), self.get("page_other")
        for i in range(tabs.count() if isinstance(tabs, QTabWidget) and page is not None else 0):
            if tabs.widget(i) is page or tabs.widget(i).isAncestorOf(page):
                tabs.setCurrentIndex(i)

    # ---- add
    def wrong_source(self, url, old=None):
        """Why `url` cannot be a source, or ""."""
        if not url:
            return "The address or path cannot be empty."
        if url != old and any(x["url"] == url for x in self.core.load_custom_inputs()):
            return "This source is already in the list."
        if not self.core.is_network(url) and not os.path.isfile(url):
            return (f"There is no file {url}.\n\nThe address of a network camera starts with rtsp://, http://, srt:// "
                    "or similar.")
        return ""

    def add_source(self, title, text):
        url = self.core.clean_source(text)
        wrong = self.wrong_source(url)
        if wrong:
            self.notify(title, wrong)
            return
        label = self.core.add_source(url)
        self.rescan()
        self.test_source(url)
        self.log(f"Added: {label}. Choose it as a camera on Video > Sources.")

    def on_addnet(self):
        text = "" if self.locked() else self.ask_text("Add network camera", "Address (rtsp://user:pass@host/stream, "
                                                                            "http://…, srt://…):")
        if (text or "").strip():
            self.add_source("Add network camera", text)

    def on_addfile(self):
        files = [x["url"] for x in self.core.load_custom_inputs() if not self.core.is_network(x["url"])]
        folder = os.path.dirname(files[-1]) if files else self.core.default_videos_dir()
        path = "" if self.locked() else self.ask_file("Add local file", folder)
        if path:
            self.add_source("Add local file", path)

    # ---- test
    def on_src_test(self):
        url = self.selected_source()
        if url is not None and not self.locked() and self.src_editing is None:
            self.test_source(url)

    def test_source(self, url):
        """Connect to a network camera, or read a video file, and show in the list how that went."""
        self.core.source_status(url, test=True)
        self.refresh_sources(select=url)
        if not self.answer.isActive():
            self.answer.start(300)               # (its resolution may be new in the lists of the cameras)

    # ---- change: a name or an address in the list itself, a file in the window that chooses files
    def edit_cell(self, column):
        """Double click or F2: what the cell shows is changed. A status is found out again."""
        {NAME: self.on_src_rename, STATUS: self.on_src_test}.get(column, self.on_src_edit)()

    def open_field(self, column, text):
        lst = self.sources()
        it = lst.currentItem()
        lst.blockSignals(True)
        it.setText(column, text)
        it.setFlags(it.flags() | Qt.ItemIsEditable)
        lst.blockSignals(False)
        self.src_editing, self.src_typed, self.src_column = it.data(0, Qt.UserRole), None, column
        lst.editItem(it, column)

    def on_src_rename(self):
        self.refresh_sources()
        if self.selected_source() is not None and not self.locked() and self.src_editing is None:
            self.open_field(NAME, self.sources().currentItem().text(NAME))

    def rename_source(self, url, text):
        """Returns why it cannot have this name, or "". Without a name it gets the automatic one again."""
        name = " ".join(text.split())[:60].strip()
        was = next((x["label"] for x in self.core.load_custom_inputs() if x["url"] == url), None)
        if was is None or name == was:
            return ""
        if name in self.cam_labels or any(x["label"] == name for x in self.core.load_custom_inputs()):
            return "There is already a camera or screen with this name."
        self.replace_source(url, url, name)
        return ""

    def on_src_edit(self):
        self.refresh_sources()                   # (another window of ffrec may have changed the list)
        url = self.selected_source()
        if url is None or self.locked() or self.src_editing is not None:
            return
        if not self.core.is_network(url):
            path = self.core.clean_source(self.ask_file("Edit local file", url))
            if path and path != url and not self.locked():
                wrong = self.wrong_source(path)
                if wrong:
                    self.notify("Edit source", wrong)
                    return
                self.replace_source(url, path)
                self.test_source(path)
            return
        self.open_field(ADDRESS, url)            # all of it, also the password

    def source_typed(self, item, column):
        if self.src_editing is not None and column == self.src_column:
            self.src_typed = item.text(column)

    def source_edited(self):
        old, typed, self.src_editing, self.src_typed = self.src_editing, self.src_typed, None, None
        if old is None:
            return
        if self.src_column == NAME:
            wrong = "" if typed is None or self.locked() else self.rename_source(old, typed)
            if wrong:
                self.notify("Rename source", wrong)
            self.refresh_sources(select=old)
            if wrong:
                self.on_src_rename()
            return
        new = old if typed is None else self.core.clean_source(typed)      # (None: Esc)
        wrong = "" if new == old or self.locked() else self.wrong_source(new, old)
        if wrong:
            self.notify("Edit source", wrong)
        elif new != old and not self.locked():
            self.replace_source(old, new)
            self.test_source(new)
        self.refresh_sources(select=old if wrong or self.locked() else new)
        if wrong:
            self.on_src_edit()

    # ---- delete
    def on_src_delete(self):
        self.refresh_sources()
        url = self.selected_source()
        if url is None or self.locked() or self.src_editing is not None:
            return
        core = self.core
        names = {x["label"] for x in core.load_custom_inputs() if x["url"] == url} | {"url:" + url}
        if self.host is not None:
            self.host.save_current()
        presets = core.load_store()["presets"]
        users = [p for p in core.sorted_presets({"presets": presets}) if core.follow_source(presets[p], names, None, change=False)]
        text = f"Take this source off the list?\n\n{self.sources().currentItem().text(NAME)}\n{core.hide_password(url)}"
        if not core.is_network(url):
            text += "\n\nThe file itself is not deleted."
        if users:
            text += ("\n\nIt is used by: " + ", ".join(core.shorten(p, 40) for p in users[:8]) + (" and more" if users[8:] else "")
                     + ".\nThere, Camera 1 changes to the first camera of the list, and cameras 2 to 4 are switched off.")
        if self.confirm("Delete source", text):
            self.replace_source(url, None)

    def replace_source(self, old, new, name=None):
        """A new address or a new name, or None to delete it: every preset that uses the source follows."""
        core, eng = self.core, self.engine()
        if self.host is not None:
            self.host.save_current()             # what is on screen, before the presets are changed
        was, now = core.change_source(old, new, name)
        names, store = {was, "url:" + old}, core.load_store()
        for settings in store["presets"].values():
            core.follow_source(settings, names, now)
        core.save_store(store)
        used = core.follow_source(self.cfg, names, now)
        for n in (2, 3, 4):
            if f"cam{n}_on" in self.bound:
                widget_set(self.bound[f"cam{n}_on"], self.get_setting(f"cam{n}_on"))
        self.log(f"Deleted: {was}." if new is None else f"Changed: {now}." if new != old else f"Renamed: {was} is now {now}.")
        self.rescan()
        if used and eng is not None:
            eng._refresh_ctl_list()
            if new != old:
                eng._restart_preview()           # (also when only the password changed)
