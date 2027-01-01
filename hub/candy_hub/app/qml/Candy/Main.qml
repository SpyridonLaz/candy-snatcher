import QtQuick
import QtCore

Window {
    id: window
    width: 1280; height: 820
    minimumWidth: 820; minimumHeight: 560
    title: "Candy Snatcher"
    color: Theme.back

    property string place: "library"   // library, downloads or settings
    property int collection: 0         // 0: all videos
    property string site: ""           // all videos of one site
    property int before: Window.Windowed

    readonly property bool full: visibility === Window.FullScreen
    function setFull(wanted) {
        if (wanted === full) return
        if (wanted) { before = visibility; showFullScreen() }
        else if (before === Window.Maximized) showMaximized()
        else showNormal()
    }
    function go(where, which, group) {
        site = group || ""
        collection = which || 0
        place = where
        if (where === "library") library.focusGrid()
    }

    onVisibleChanged: {
        hub.watch(visible)
        if (!visible) player.hide()
    }

    Settings {
        id: kept
        location: hub.settingsFile
        property alias width: window.width
        property alias height: window.height
        property alias tile: library.tile
        property alias sort: library.sort
        property alias folded: sidebar.folded
        property alias volume: player.volume
        property alias repeat: player.repeat
    }

    Sidebar {
        id: sidebar
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: 252
        enabled: !player.visible     // clicks go through to what lies behind
        place: window.place
        collection: window.collection
        site: window.site
        onChosen: (where, which, group) => window.go(where, which, group)
    }
    Item {
        enabled: !player.visible
        anchors { left: sidebar.right; right: parent.right; top: parent.top; bottom: parent.bottom }
        Library {
            id: library
            anchors.fill: parent
            visible: window.place === "library"
            collection: window.collection
            site: window.site
            quiet: player.visible
            onOpened: (itemId) => player.show(itemId)
            onNeedsFolder: window.go("settings")
        }
        Downloads { anchors.fill: parent; visible: window.place === "downloads"; onSettingsWanted: { window.go("settings"); settings.showPrograms() } }
        Preferences { id: settings; anchors.fill: parent; visible: window.place === "settings" }
    }
    Player {
        id: player
        anchors.fill: parent
        full: window.full
        onFullWanted: (wanted) => window.setFull(wanted)
        onClosed: (itemId) => { window.setFull(false); library.reveal(itemId) }
    }
    Toast { id: toast }

    Connections {
        target: hub
        function onSaid(text, bad) { toast.say(text, bad) }
        function onLibraryChanged() {
            videos.refresh(library.atTop && !player.visible)
            queued.refresh(true); failed.refresh(true); unsupported.refresh(true); skipped.refresh(true)
        }
    }
    Shortcut { sequences: [StandardKey.Find]; enabled: !player.visible; onActivated: { window.go("library", window.collection, window.site); library.focusSearch() } }
    Shortcut { sequence: "Ctrl+1"; enabled: !player.visible; onActivated: window.go("library") }
    Shortcut { sequence: "Ctrl+2"; enabled: !player.visible; onActivated: window.go("downloads") }
    Shortcut { sequence: "Ctrl+3"; enabled: !player.visible; onActivated: window.go("settings") }
    Component.onCompleted: { queued.show("", 0, "newest"); failed.show("", 0, "newest"); unsupported.show("", 0, "newest"); skipped.show("", 0, "newest") }
}
