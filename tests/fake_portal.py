# A stand-in for xdg-desktop-portal's ScreenCast, to test ScreenPortal's D-Bus conversation.
import os, sys, gi
gi.require_version("Gio","2.0")
from gi.repository import Gio, GLib
XML = """<node>
<interface name="org.freedesktop.portal.ScreenCast">
 <method name="CreateSession"><arg type="a{sv}" name="o" direction="in"/><arg type="o" name="h" direction="out"/></method>
 <method name="SelectSources"><arg type="o" name="s" direction="in"/><arg type="a{sv}" name="o" direction="in"/><arg type="o" name="h" direction="out"/></method>
 <method name="Start"><arg type="o" name="s" direction="in"/><arg type="s" name="p" direction="in"/><arg type="a{sv}" name="o" direction="in"/><arg type="o" name="h" direction="out"/></method>
 <method name="OpenPipeWireRemote"><arg type="o" name="s" direction="in"/><arg type="a{sv}" name="o" direction="in"/><arg type="h" name="fd" direction="out"/></method>
 <property name="version" type="u" access="read"/><property name="AvailableCursorModes" type="u" access="read"/>
</interface></node>"""
SESS = XML2 = """<node><interface name="org.freedesktop.portal.Session"><method name="Close"/></interface></node>"""
mode = os.environ.get("FAKE_MODE","ok")
log = open(os.environ["FAKE_LOG"],"a")
conn = None
def respond(sender, token, code, results):
    path = "/org/freedesktop/portal/desktop/request/%s/%s" % (sender[1:].replace(".","_"), token)
    def emit():
        conn.emit_signal(None, path, "org.freedesktop.portal.Request", "Response", GLib.Variant("(ua{sv})", (code, results)))
        return False
    GLib.timeout_add(150, emit)
    return path
def on_call(c, sender, path, iface, method, params, inv):
    global conn
    args = params.unpack()
    log.write("%s %s\n" % (method, repr(args)[:300])); log.flush()
    if method in ("CreateSession","SelectSources","Start"):
        opts = args[-1]; token = opts["handle_token"]
        if method == "CreateSession":
            sp = "/org/freedesktop/portal/desktop/session/x/%s" % opts["session_handle_token"]
            conn.register_object(sp, Gio.DBusNodeInfo.new_for_xml(SESS).interfaces[0], on_session, None, None)
            res = {"session_handle": GLib.Variant("s", sp)}
            code = 0
        elif method == "SelectSources":
            res, code = {}, 0
        else:
            if mode == "cancel": res, code = {}, 1
            else: res, code = {"streams": GLib.Variant("a(ua{sv})", [(77, {"size": GLib.Variant("(ii)", (1920, 1080))})]), "restore_token": GLib.Variant("s","tok-abc")}, 0
        rp = respond(sender, token, code, res)
        inv.return_value(GLib.Variant("(o)", (rp,)))
    elif method == "OpenPipeWireRemote":
        ms = int(os.environ.get("FAKE_CLOSE_MS","0"))
        if ms:
            sp = args[0]
            def closed():
                conn.emit_signal(None, sp, "org.freedesktop.portal.Session", "Closed", GLib.Variant("(a{sv})", ({},)))
                return False
            GLib.timeout_add(ms, closed)
        r, w = os.pipe()
        fl = Gio.UnixFDList.new(); idx = fl.append(r)
        inv.return_value_with_unix_fd_list(GLib.Variant("(h)", (idx,)), fl)
def get_prop(c, sender, path, iface, name):
    return GLib.Variant("u", {"version": 5, "AvailableCursorModes": 3}[name])
def on_session(c, sender, path, iface, method, params, inv):
    log.write("Session.Close %s\n" % path); log.flush(); inv.return_value(None)
def bus_acquired(c, name):
    global conn
    conn = c
    c.register_object("/org/freedesktop/portal/desktop", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], on_call, get_prop, None)
Gio.bus_own_name(Gio.BusType.SESSION, "org.freedesktop.portal.Desktop", Gio.BusNameOwnerFlags.NONE, bus_acquired, None, None)
GLib.MainLoop().run()
