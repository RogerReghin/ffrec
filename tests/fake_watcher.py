import gi
gi.require_version("Gio","2.0")
from gi.repository import Gio, GLib
XML="""<node><interface name="org.kde.StatusNotifierWatcher"><method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method><method name="RegisterStatusNotifierHost"><arg type="s" direction="in"/></method>
<property name="IsStatusNotifierHostRegistered" type="b" access="read"/><property name="ProtocolVersion" type="i" access="read"/><property name="RegisteredStatusNotifierItems" type="as" access="read"/>
<signal name="StatusNotifierItemRegistered"><arg type="s"/></signal></interface></node>"""
log=open("/tmp/claude-0/s/804663872585/scratchpad/watcher.log","a")
def call(c,s,p,i,m,params,inv):
    log.write(f"{m} {params.unpack()}\n"); log.flush(); inv.return_value(None)
def prop(c,s,p,i,n):
    return {"IsStatusNotifierHostRegistered":GLib.Variant("b",True),"ProtocolVersion":GLib.Variant("i",0),"RegisteredStatusNotifierItems":GLib.Variant("as",[])}[n]
def acq(c,n):
    c.register_object("/StatusNotifierWatcher",Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0],call,prop,None)
Gio.bus_own_name(Gio.BusType.SESSION,"org.kde.StatusNotifierWatcher",Gio.BusNameOwnerFlags.NONE,acq,None,None)
GLib.MainLoop().run()
