"""The Other Sources tab: the network cameras and video files that can be used as a camera, and the files that can be the background audio.
They are kept by ffrec.py (INPUTS_FILE), the same for every preset; a preset only has the name of the ones it uses."""
from http import HTTPStatus

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem
from pages_video import EnginePage
from qtbase import (NameDelegate, QAbstractItemView, QEvent, QFileDialog, QInputDialog, QKeySequence, QMenu, QMessageBox,
                    QShortcut, QTimer, Qt, file_kinds, os, tr, widget_set)

VIDEOS = "Videos (*.mp4 *.mkv *.webm *.mov *.avi *.m4v *.ts *.mts *.m2ts *.mpg *.mpeg *.wmv *.flv *.ogv *.gif)"


NAME, TYPE, ADDRESS, STATUS, USED = range(5)             # the columns


class SourcesPage(EnginePage):
    """The list lst_sources: add, change, test, delete. The Video tab and the Audio tab have the lists where a source is chosen."""
    KINDS = {"network": "Network camera", "video": "Video file", "audio": "Audio file"}
    src_editing = src_typed = None       # the source (its address) that is being changed, and what was typed
    src_column = ADDRESS                 # what is changed: its name or its address

    def __init__(self, core, cfg, preset, ui_path, host=None, parent=None):
        self.host = host
        super().__init__(core, cfg, preset, ui_path, parent)

    def _fill(self):
        self.connect_sources()
        super()._fill()

    def refresh(self):
        super().refresh()
        self.refresh_sources()

    def enable(self, name, on):
        wd = self.get(name)
        if wd is not None:
            wd.setEnabled(bool(on))

    def log(self, text):
        if self.host is not None:
            self.host.log(text)

    def video(self):
        """The Video tab, which has the lists of cameras (None while the window is made)."""
        return getattr(self.host, "video", None)

    def rescan(self):
        if self.video() is not None:
            self.video().rescan()                # (the other tabs follow: see cross_refresh)
        self.refresh()

    def connect_sources(self):
        lst = self.need("lst_sources", QTreeWidget)
        if lst is None:
            return
        lst.setItemDelegate(NameDelegate(lst))
        lst.setEditTriggers(QAbstractItemView.NoEditTriggers)      # changing is started by us
        lst.setSelectionMode(QAbstractItemView.SingleSelection)
        lst.setTextElideMode(Qt.ElideMiddle)
        lst.header().setSectionsMovable(False)
        lst.header().setStretchLastSection(True)
        lst.header().setSectionResizeMode(lst.header().ResizeMode.Interactive)
        lst.header().setMinimumSectionSize(40)
        self.columns = self.saved_columns()      # their widths, once someone has changed one: until then they follow the window
        self.arranging = False
        lst.header().sectionResized.connect(self.column_dragged)
        self.keep_columns = QTimer(self.widget)
        self.keep_columns.setSingleShot(True)
        self.keep_columns.timeout.connect(lambda: self.host.keep_look(source_columns=self.columns) if self.host is not None else None)
        self.view = lst.viewport()
        self.look_again, self.fit_columns = QTimer(self.widget), QTimer(self.widget)      # (they end with the page)
        for timer, fn in ((self.look_again, self.refresh_sources), (self.fit_columns, self.arrange)):
            timer.setSingleShot(True)
            timer.timeout.connect(fn)
        lst.installEventFilter(self)             # it is shown
        self.view.installEventFilter(self)  # it gets another size
        lst.setContextMenuPolicy(Qt.CustomContextMenu)
        lst.customContextMenuRequested.connect(self.source_menu)
        lst.itemSelectionChanged.connect(self.source_buttons)
        lst.itemDoubleClicked.connect(lambda _it, column: self.edit_cell(column))
        lst.itemChanged.connect(self.source_typed)
        lst.itemDelegate().closeEditor.connect(lambda *_a: QTimer.singleShot(0, self.source_edited))
        self.src_timer = QTimer(self.widget)     # while a source is tested
        self.src_timer.setSingleShot(True)
        self.src_timer.timeout.connect(self.refresh_sources)
        for key, fn in (("F2", lambda: self.edit_cell(lst.currentColumn())), ("Delete", self.on_src_delete)):
            sc = QShortcut(QKeySequence(key), lst)
            sc.setContext(Qt.WidgetShortcut)
            sc.activated.connect(fn)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Show and obj is self.sources():
            self.look_again.start(0)             # (files are looked at when the list is seen)
        if ev.type() in (QEvent.Show, QEvent.Resize) and obj in (self.sources(), self.view):
            self.fit_columns.start(0)
        return False

    # ---- the widths of the columns
    def saved_columns(self):
        look = self.host._look().get("source_columns") if self.host is not None else None
        ok = isinstance(look, list) and len(look) == USED and all(isinstance(x, int) and 20 <= x <= 5000 for x in look)
        return look if ok else None

    def column_dragged(self, column, _old, _new):
        if not self.arranging and column < USED:
            head = self.sources().header()
            self.columns = [head.sectionSize(c) for c in range(USED)]        # (the last one takes what is left)
            self.keep_columns.start(300)

    def arrange(self):
        """The widths that were chosen; without any, names and addresses share what the short columns leave."""
        lst = self.sources()
        if lst is None:
            return
        head, self.arranging = lst.header(), True
        widths = self.columns
        if widths is None:
            need = {c: max(lst.sizeHintForColumn(c), head.sectionSizeHint(c)) + 12 for c in (TYPE, STATUS, USED)}
            need[USED] = max(need[USED], head.defaultSectionSize())          # (Qt does not make the last one narrower)
            rest = max(240, lst.viewport().width() - sum(need.values()))
            widths = [rest * 45 // 100, need[TYPE], rest - rest * 45 // 100, need[STATUS]]
        for column, width in enumerate(widths):
            if head.sectionSize(column) != width:
                head.resizeSection(column, width)
        self.arranging = False

    # ---- windows (replaced by the tests)
    def ask_text(self, title, text):
        value, ok = QInputDialog.getText(self.widget, tr(title), tr(text))
        return value if ok else ""

    def ask_file(self, title, start):
        return QFileDialog.getOpenFileName(self.widget, tr(title), start, file_kinds(VIDEOS + ";;All files (*)"))[0]

    def ask_audio(self, title, start):
        kinds = " ".join(f"*.{x} *.{x.upper()}" for x in self.core.AUDIO_ONLY)
        return QFileDialog.getOpenFileName(self.widget, tr(title), start, tr("Audio files ({})", kinds), options=QFileDialog.HideNameFilterDetails)[0]

    def notify(self, title, text):
        QMessageBox.warning(self.widget, tr(title), tr(text))

    def confirm(self, title, text):
        return QMessageBox.question(self.widget, tr(title), tr(text), QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    # ---- the list
    def sources(self):
        lst = self.get("lst_sources")
        return lst if isinstance(lst, QTreeWidget) else None

    def locked(self):
        """Nothing changes here while a recording or a test runs."""
        return bool(getattr(self.host, "busy", False))

    def kind_of(self, url):
        return self.KINDS["network" if self.core.is_network(url) else "audio" if self.core.is_audio_file(url) else "video"]

    def selected_source(self):
        """The address or path of the selected row."""
        lst = self.sources()
        it = lst.currentItem() if lst is not None else None
        return it.data(0, Qt.UserRole) if it is not None else None

    def refresh_sources(self, select=None):
        lst = self.sources()
        if lst is None or self.src_editing is not None:       # (not under the field that is typed in)
            return
        core, rows, state = self.core, [], {}
        for x in sorted(core.load_custom_inputs(), key=lambda x: core.natural_key(x["label"])):
            url = x["url"]
            used = core.follow_source(self.cfg, {x["label"], "url:" + url}, None, change=False)
            if 1 in used and not self.cfg.get("cam1_on", True):
                used.remove(1)
            use = [tr("Background audio" if n == "bg" else f"Camera {n}") for n in used]
            if self.cfg.get("layout") == core.LAYOUT_BG and core.is_background(self.cfg, url):
                use.append(tr("Background image"))
            status = core.source_status(url) if core.is_network(url) or lst.isVisible() else ""
            state[url] = status
            rows.append((url, tr(x["label"]), tr(self.kind_of(url)), core.hide_password(url),
                         tr(status), ", ".join(use)))
        if "Testing…" in state.values():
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
                if state[url].endswith(" error"):
                    it.setForeground(STATUS, QColor("#f87171" if self.widget.palette().window().color().lightness() < 128 else "#b91c1c"))
                    code = state[url].split()[0]
                    if code.isdigit() and int(code) in HTTPStatus._value2member_map_:
                        it.setToolTip(STATUS, tr("The camera or its server answered: {}", f"{code} {HTTPStatus(int(code)).phrase}"))
                lst.addTopLevelItem(it)
            lst.blockSignals(False)
            self.arrange()
        for i in range(lst.topLevelItemCount()):
            if select and lst.topLevelItem(i).data(0, Qt.UserRole) == select:
                lst.setCurrentItem(lst.topLevelItem(i))
        self.source_buttons()

    def source_buttons(self):
        free, one = not self.locked(), self.selected_source() is not None
        for name, on in (("btn_addnet", free), ("btn_addfile", free), ("btn_addaudio", free), ("btn_src_rename", free and one),
                         ("btn_src_edit", free and one), ("btn_src_test", free and one),
                         ("btn_src_delete", free and one)):
            self.enable(name, on)

    def source_menu(self, pos):
        lst = self.sources()
        if lst.itemAt(pos) is None or self.locked():
            return
        lst.setCurrentItem(lst.itemAt(pos))
        menu = QMenu(self.widget)
        menu.addAction(tr("Rename")).triggered.connect(lambda *_a: self.on_src_rename())
        menu.addAction(tr("Edit")).triggered.connect(lambda *_a: self.on_src_edit())
        menu.addAction(tr("Test connection")).triggered.connect(lambda *_a: self.on_src_test())
        menu.addAction(tr("Delete")).triggered.connect(lambda *_a: self.on_src_delete())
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
        if old is not None and self.core.is_audio_file(url) != self.core.is_audio_file(old):
            return "An audio file has no picture, so it cannot take the place of a camera or video, or the other way round. Add it as a new source."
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
        self.log(f"Added: {label}. Choose it as " + ("the background audio on the Audio tab." if self.core.is_audio_file(url) else "a camera on Video > Sources."
                                                       if self.core.is_network(url) else "a camera on Video > Sources, or as the background on Video > Layout."))

    def on_addnet(self):
        text = "" if self.locked() else self.ask_text("Add network camera", "Address (rtsp://user:pass@host/stream, "
                                                                            "http://…, srt://…):")
        if (text or "").strip():
            self.add_source("Add network camera", text)

    def on_addfile(self):
        path = "" if self.locked() else self.ask_file("Add video file", self.last_folder("Video file"))
        if path:
            self.add_source("Add video file", path)

    def on_addaudio(self):
        path = "" if self.locked() else self.ask_audio("Add audio file", self.last_folder("Audio file"))
        if path:
            self.add_source("Add audio file", path)

    def last_folder(self, kind):
        """Where a file is looked for: beside the last one of its kind."""
        files = [x["url"] for x in self.core.load_custom_inputs() if self.kind_of(x["url"]) == kind]
        return os.path.dirname(files[-1]) if files else self.core.default_videos_dir()

    # ---- test
    def on_src_test(self):
        url = self.selected_source()
        if url is not None and not self.locked() and self.src_editing is None:
            self.test_source(url)

    def test_source(self, url):
        """Connect to a network camera, or read a video file, and show in the list how that went."""
        self.core.source_status(url, test=True)
        self.refresh_sources(select=url)
        if self.video() is not None and not self.video().answer.isActive():
            self.video().answer.start(300)       # (its resolution may be new in the lists of the cameras)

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
        if was is None or name in (was, tr(was)):
            return ""
        if name in (*(self.video().cam_labels if self.video() is not None else ()), self.core.BG_CLIP) or any(x["label"] == name for x in self.core.load_custom_inputs()):
            return "There is already a source, camera or screen with this name."
        self.replace_source(url, url, name)
        return ""

    def on_src_edit(self):
        self.refresh_sources()                   # (another window of ffrec may have changed the list)
        url = self.selected_source()
        if url is None or self.locked() or self.src_editing is not None:
            return
        if not self.core.is_network(url):
            ask = self.ask_audio if self.core.is_audio_file(url) else self.ask_file
            path = self.core.clean_source(ask("Edit local file", url))
            if path and path != url and not self.locked():
                wrong = self.wrong_source(path, url)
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
                     + (".\nThere, the background audio is switched off." if core.is_audio_file(url) else
                        ".\nThere, Camera 1 changes to the first camera of the list, and cameras 2 to 4 and the background audio are switched off."))
        if self.confirm("Delete source", text):
            self.replace_source(url, None)

    def replace_source(self, old, new, name=None):
        """A new address or a new name, or None to delete it: every preset that uses the source follows."""
        core, eng = self.core, self.engine()
        if self.host is not None:
            self.host.save_current()             # what is on screen, before the presets are changed
        was, now = core.change_source(old, new, name)
        names, store = {was, "url:" + old}, core.load_store()
        behind = new is not None and core.is_background(self.cfg, old)
        for settings in (*store["presets"].values(), self.cfg):
            if new is not None and core.is_background(settings, old):
                settings["bg_image"] = "" if core.is_network(new) or core.is_audio_file(new) else new      # the background goes with its file; deleted from the list, it stays
        for settings in store["presets"].values():
            core.follow_source(settings, names, now)
        core.save_store(store)
        used = core.follow_source(self.cfg, names, now)
        for page, keys in ((self.video(), ("cam2_on", "cam3_on", "cam4_on")), (getattr(self.host, "audio", None), ("bg_on",))):
            for key in keys if page is not None else ():
                if key in page.bound:
                    widget_set(page.bound[key], self.get_setting(key))
        if "bg" in used and getattr(self.host, "audio", None) is not None:
            self.host.audio.fill_background()    # (before the tabs are asked for what they show)
        self.log(f"Deleted: {was}." if new is None else f"Changed: {now}." if new != old else f"Renamed: {was} is now {now}.")
        if behind and self.video() is not None:
            self.video().fill_bg_picture()       # (also before)
        self.rescan()
        if (used or behind) and eng is not None:
            eng._refresh_ctl_list()
            if new != old:
                eng._restart_preview()           # (also when only the password changed)
